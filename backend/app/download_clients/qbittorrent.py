"""qBittorrent download client via REST API v2."""

import asyncio

import httpx

from app.download_clients.base import DownloadClientBase, DownloadStatus
from app.download_clients.infohash import info_hash


class QBittorrentClient(DownloadClientBase):
    """Client for the qBittorrent Web API v2."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str = "admin",
        password: str = "",
        use_ssl: bool = False,
    ):
        scheme = "https" if use_ssl else "http"
        self.base_url = f"{scheme}://{host}:{port}"
        self.username = username
        self.password = password
        self._client = httpx.AsyncClient(timeout=30.0)
        self._fetcher = httpx.AsyncClient(timeout=30.0)
        self._authenticated = False

    async def _login(self) -> None:
        """Authenticate via /api/v2/auth/login.

        qBittorrent returns ``200 Ok.`` on a successful credential
        check and ``200 Fails.`` on rejected creds. When the host
        has ``AuthSubnetWhitelist`` matching the caller's IP, qBit
        skips the auth check entirely and returns ``204 No
        Content`` with an empty body — that's the response shape
        for our LAN-shared instance. Treat any 2xx whose body is
        empty OR exactly ``Ok.`` as success; everything else is a
        real auth failure.
        """
        if self._authenticated:
            return
        resp = await self._client.post(
            f"{self.base_url}/api/v2/auth/login",
            data={"username": self.username, "password": self.password},
        )
        resp.raise_for_status()
        body = resp.text.strip().lower()
        if body and body != "ok.":
            raise RuntimeError(
                f"qBittorrent authentication failed: {body!r}"
            )
        self._authenticated = True

    async def add_torrent(self, url: str, category: str = "pressarr") -> str:
        """Add a torrent by URL and return its ID.

        ``/torrents/add`` returns no ID, so it is computed from the magnet or
        .torrent beforehand. Guessing "the newest torrent" files a download
        under the wrong issue when the torrent is already there.
        """
        await self._login()
        expected = await info_hash(url, self._fetcher, self.trusted_urls)

        params = {"hashes": expected} if expected else {"category": category}
        before = None
        if not expected:
            before = {t.get("hash") for t in await self._torrents(params)}

        resp = await self._client.post(
            f"{self.base_url}/api/v2/torrents/add",
            data={"urls": url, "category": category},
        )
        resp.raise_for_status()

        for _ in range(20):
            await asyncio.sleep(0.3)
            current = {t.get("hash") for t in await self._torrents(params)}
            if expected and expected in current:
                return expected
            if before is not None and len(current - before) == 1:
                return (current - before).pop()

        raise RuntimeError(
            "qBittorrent did not show the added torrent; check qBittorrent"
        )

    async def _torrents(self, params: dict) -> list[dict]:
        resp = await self._client.get(
            f"{self.base_url}/api/v2/torrents/info", params=params
        )
        resp.raise_for_status()
        return resp.json()

    async def add_nzb(self, url: str, category: str = "pressarr") -> str:
        """qBittorrent does not support NZBs."""
        raise NotImplementedError("qBittorrent does not support NZB downloads")

    async def get_status(self, download_id: str) -> DownloadStatus | None:
        """Get status of a specific torrent by hash."""
        await self._login()
        resp = await self._client.get(
            f"{self.base_url}/api/v2/torrents/info",
            params={"hashes": download_id},
        )
        resp.raise_for_status()
        torrents = resp.json()
        if not torrents:
            return None
        return self._parse_torrent(torrents[0])

    async def get_all(self, category: str = "pressarr") -> list[DownloadStatus]:
        """Get all torrents, optionally filtered by category."""
        await self._login()
        resp = await self._client.get(
            f"{self.base_url}/api/v2/torrents/info",
            params={"category": category},
        )
        resp.raise_for_status()
        return [self._parse_torrent(t) for t in resp.json()]

    async def remove(
        self, download_id: str, delete_data: bool = False
    ) -> bool:
        """Remove a torrent by hash."""
        await self._login()
        resp = await self._client.post(
            f"{self.base_url}/api/v2/torrents/delete",
            data={
                "hashes": download_id,
                "deleteFiles": "true" if delete_data else "false",
            },
        )
        return resp.status_code == 200

    async def test_connection(self) -> tuple[bool, str]:
        """Test connection by logging in and retrieving the app version."""
        try:
            await self._login()
            resp = await self._client.get(
                f"{self.base_url}/api/v2/app/version"
            )
            resp.raise_for_status()
            version = resp.text.strip()
            return True, f"Connected to qBittorrent {version}"
        except Exception as e:
            return False, str(e)

    def _parse_torrent(self, data: dict) -> DownloadStatus:
        """Parse a qBittorrent torrent info dict into DownloadStatus."""
        # qBittorrent's ``state`` field is camelCase (``stalledUP``,
        # ``forcedDL``…). Compare case-insensitively so we don't silently
        # default everything to "downloading" — that was masking
        # ``stalledUP`` (= seeding, 100 % done), which kept finished
        # grabs out of the import path.
        state = data.get("state", "").lower()
        status_map = {
            "downloading": "downloading",
            "stalleddl": "downloading",
            "metadl": "downloading",
            "forceddl": "downloading",
            "uploading": "completed",
            "stalledup": "completed",
            "forcedup": "completed",
            "pauseddl": "paused",
            "pausedup": "completed",
            "queueddl": "downloading",
            "queuedup": "completed",
            "error": "failed",
            "missingfiles": "failed",
        }
        return DownloadStatus(
            download_id=data.get("hash", ""),
            name=data.get("name", ""),
            status=status_map.get(state, "downloading"),
            progress=data.get("progress", 0.0),
            size=data.get("total_size", 0),
            speed=data.get("dlspeed", 0),
            eta=data.get("eta", 0) or 0,
            save_path=data.get("save_path"),
            content_path=data.get("content_path"),
        )

    async def close(self):
        """Close the underlying HTTP client."""
        await self._client.aclose()
        await self._fetcher.aclose()
