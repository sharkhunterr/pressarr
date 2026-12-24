"""SABnzbd download client via REST API."""

import logging
import re
from pathlib import PurePosixPath

import httpx

from app.download_clients.base import DownloadClientBase, DownloadStatus

_APIKEY_RE = re.compile(r"(apikey=)[^&\s\"']+", re.IGNORECASE)


def redact_apikey(text: str) -> str:
    """Blank the SABnzbd API key (a query parameter) in a URL or message."""
    return _APIKEY_RE.sub(r"\1***", text)


class _RedactApiKeyFilter(logging.Filter):
    """httpx logs every request URL at INFO, and SABnzbd takes its key in the URL."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact_apikey(record.getMessage())
        record.args = ()
        return True


logging.getLogger("httpx").addFilter(_RedactApiKeyFilter())


class SABnzbdClient(DownloadClientBase):
    """Client for the SABnzbd REST API."""

    # SABnzbd serves its API under its URL base: "/sabnzbd/api" with the
    # classic "/sabnzbd" base, "/api" when the base is empty (the default
    # of current installs, e.g. the linuxserver image). Try the classic
    # path first and fall back once on a 404 or a redirect, then keep whichever answered.
    API_PATHS = ("/sabnzbd/api", "/api")

    def __init__(
        self,
        host: str,
        port: int,
        api_key: str,
        use_ssl: bool = False,
    ):
        scheme = "https" if use_ssl else "http"
        self._origin = f"{scheme}://{host}:{port}"
        self.base_url = f"{self._origin}{self.API_PATHS[0]}"
        self._path_resolved = False
        self.api_key = api_key
        self._client = httpx.AsyncClient(timeout=30.0)

    # What SABnzbd answers on a path that is not its API. 404 on the classic
    # layout, but SABnzbd 4/5 with an empty URL base redirects an unknown
    # path (e.g. /sabnzbd/api) to "/" with a 302 (verified on 5.1.3). Both
    # mean "wrong path", never "found".
    _PATH_MISSING = frozenset({301, 302, 303, 307, 308, 404})

    async def _get_api(self, params: dict) -> httpx.Response:
        """GET the API, finding the right URL base on the first call."""
        resp = await self._client.get(self.base_url, params=params)
        if self._path_resolved:
            return resp
        if resp.status_code not in self._PATH_MISSING:
            self._path_resolved = True
            return resp
        for path in self.API_PATHS:
            candidate = f"{self._origin}{path}"
            if candidate == self.base_url:
                continue
            alt = await self._client.get(candidate, params=params)
            if alt.status_code not in self._PATH_MISSING:
                self.base_url = candidate
                self._path_resolved = True
                return alt
        # No path answered: hand back the first response so the caller's
        # raise_for_status() reports a real error instead of a silent success.
        return resp

    async def _call(self, mode: str, extra_params: dict | None = None) -> dict:
        """Make a SABnzbd API call."""
        params = {
            "apikey": self.api_key,
            "output": "json",
            "mode": mode,
        }
        if extra_params:
            params.update(extra_params)
        resp = await self._get_api(params)
        resp.raise_for_status()
        data = resp.json()
        if data.get("error"):
            raise RuntimeError(f"SABnzbd error: {data['error']}")
        return data

    async def add_torrent(self, url: str, category: str = "pressarr") -> str:
        """SABnzbd does not support torrents."""
        raise NotImplementedError("SABnzbd does not support torrent downloads")

    async def add_nzb(self, url: str, category: str = "pressarr") -> str:
        """Add an NZB by URL. Returns the NZO ID."""
        data = await self._call(
            "addurl", {"name": url, "cat": category}
        )
        nzo_ids = data.get("nzo_ids", [])
        if not nzo_ids:
            raise RuntimeError("Failed to add NZB to SABnzbd")
        return nzo_ids[0]

    async def get_status(self, download_id: str) -> DownloadStatus | None:
        """Get status of a specific download by NZO ID."""
        for slot in await self._get_queue_raw():
            if slot.get("nzo_id") == download_id:
                return self._parse_queue_slot(slot)

        for slot in await self._get_history_raw():
            if slot.get("nzo_id") == download_id:
                return self._parse_history_slot(slot)

        return None

    async def get_all(self, category: str = "pressarr") -> list[DownloadStatus]:
        """Get downloads filtered by category."""
        queue = await self._get_queue_raw()
        history = await self._get_history_raw()

        results: list[DownloadStatus] = []
        for slot in queue:
            if category and slot.get("cat", "") != category:
                continue
            results.append(self._parse_queue_slot(slot))
        for slot in history:
            if category and slot.get("category", "") != category:
                continue
            results.append(self._parse_history_slot(slot))
        return results

    async def remove(
        self, download_id: str, delete_data: bool = False
    ) -> bool:
        """Remove a download by NZO ID."""
        try:
            # Try removing from queue first
            await self._call(
                "queue",
                {"name": "delete", "value": download_id, "del_files": int(delete_data)},
            )
            return True
        except Exception:
            try:
                # Try removing from history
                await self._call(
                    "history",
                    {"name": "delete", "value": download_id, "del_files": int(delete_data)},
                )
                return True
            except Exception:
                return False

    async def test_connection(self) -> tuple[bool, str]:
        """Test connection: server version, then one call that needs the API key.

        SABnzbd's `version` mode is open, so on its own it passes with a wrong
        key and the first real grab then fails with 403. `queue` requires the
        key, so a wrong key fails the test instead of the first download.
        """
        try:
            data = await self._call("version")
            version = data.get("version", "unknown")
            await self._call("queue", {"limit": 1})
            return True, f"Connected to SABnzbd {version}"
        except Exception as e:
            return False, redact_apikey(str(e))

    async def _get_queue_raw(self) -> list[dict]:
        """Get active queue slots as raw dicts."""
        data = await self._call("queue")
        return data.get("queue", {}).get("slots", [])

    async def _get_history_raw(self) -> list[dict]:
        """Get history slots as raw dicts."""
        data = await self._call("history", {"limit": 50})
        return data.get("history", {}).get("slots", [])

    def _parse_queue_slot(self, data: dict) -> DownloadStatus:
        """Parse a SABnzbd queue slot into DownloadStatus."""
        status = data.get("status", "").lower()
        status_map = {
            "downloading": "downloading",
            "queued": "downloading",
            "paused": "paused",
            "grabbing": "downloading",
        }
        # Parse size (SABnzbd returns as string like "1.5 GB")
        mb = data.get("mb", 0)
        mb_left = data.get("mbleft", 0)
        try:
            total_mb = float(mb)
            left_mb = float(mb_left)
            progress = (total_mb - left_mb) / total_mb if total_mb > 0 else 0.0
            size = int(total_mb * 1024 * 1024)
        except (ValueError, TypeError):
            progress = 0.0
            size = 0

        # Parse speed
        try:
            speed = int(float(data.get("kbpersec", 0)) * 1024)
        except (ValueError, TypeError):
            speed = 0

        # Parse ETA (SABnzbd returns as string like "0:02:30")
        timeleft = data.get("timeleft", "0:00:00")
        eta = self._parse_timeleft(timeleft)

        return DownloadStatus(
            download_id=data.get("nzo_id", ""),
            name=data.get("filename", ""),
            status=status_map.get(status, "downloading"),
            progress=progress,
            size=size,
            speed=speed,
            eta=eta,
        )

    def _parse_history_slot(self, data: dict) -> DownloadStatus:
        """Parse a SABnzbd history slot into DownloadStatus."""
        sab_status = data.get("status", "").lower()
        if sab_status == "completed":
            status = "completed"
        elif sab_status == "failed":
            status = "failed"
        else:
            status = "completed"

        size = data.get("bytes", 0)

        # SABnzbd's "storage" is the job's own folder (…/complete/<job>),
        # while the import pipeline expects qBittorrent's shape:
        # save_path = the parent folder, name = the item inside it. Split
        # storage that way, so save_path / name points at the real folder
        # (and its real name, which SABnzbd may have suffixed, e.g. ".1").
        name = data.get("name", "")
        save_path = data.get("storage")
        if save_path:
            storage = PurePosixPath(save_path.rstrip("/"))
            save_path = str(storage.parent)
            name = storage.name or name

        return DownloadStatus(
            download_id=data.get("nzo_id", ""),
            name=name,
            status=status,
            progress=1.0 if status == "completed" else 0.0,
            size=size,
            speed=0,
            eta=0,
            save_path=save_path,
        )

    @staticmethod
    def _parse_timeleft(timeleft: str) -> int:
        """Parse SABnzbd time string 'H:MM:SS' to seconds."""
        try:
            parts = timeleft.split(":")
            if len(parts) == 3:
                return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
        except (ValueError, IndexError):
            pass
        return 0

    async def close(self):
        """Close the underlying HTTP client."""
        await self._client.aclose()
