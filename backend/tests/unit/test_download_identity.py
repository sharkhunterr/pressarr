"""A finished torrent is found on disk and filed under the issue it was grabbed for."""

import hashlib

import httpx
import pytest

from app.download_clients.base import DownloadStatus
from app.download_clients.infohash import info_hash
from app.download_clients.qbittorrent import QBittorrentClient
from app.services.download_service import _resolve_save_path

INFO = b"d6:lengthi5e4:name5:a.pdf12:piece lengthi16384e6:pieces20:" + b"x" * 20 + b"e"
TORRENT = b"d8:announce3:url4:info" + INFO + b"e"
HASH = hashlib.sha1(INFO).hexdigest()


def _status(tmp_path, content_path, name="Wall Street Journal Thursday December 24, 2026"):
    return DownloadStatus(
        download_id=HASH, name=name, status="completed", progress=1.0, size=5,
        speed=0, eta=0, save_path=str(tmp_path), content_path=content_path,
    )


def test_file_named_differently_from_torrent(tmp_path):
    pdf = tmp_path / "wallstreetjournal_20261224.pdf"
    pdf.write_bytes(b"%PDF")
    assert _resolve_save_path(_status(tmp_path, str(pdf))) == pdf


def test_download_folder_is_never_imported_whole(tmp_path):
    assert _resolve_save_path(_status(tmp_path, str(tmp_path))) is None


@pytest.mark.asyncio
async def test_hash_from_redirect_to_torrent_file():
    def handler(request):
        if request.url.path == "/dl":
            return httpx.Response(302, headers={"location": "/file.torrent"})
        return httpx.Response(200, content=TORRENT)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await info_hash("http://prowlarr/dl", http, ("http://prowlarr",)) == HASH


@pytest.mark.asyncio
@pytest.mark.parametrize("url", ["http://router/reboot", "http://prowlarr/dl", "http://prowlarr:80@router/"])
async def test_only_indexers_are_contacted(url):
    seen = []

    def handler(request):
        seen.append(request.url.host)
        return httpx.Response(302, headers={"location": "http://router/reboot"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await info_hash(url, http, ("http://prowlarr",)) is None
    assert set(seen) <= {"prowlarr"}


@pytest.mark.asyncio
async def test_hash_unknown_for_a_web_page():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text="<html>"))
    ) as http:
        assert await info_hash("http://prowlarr/dl", http, ("http://prowlarr",)) is None


def _qbit(listed: list[str], after_add: list[str]) -> QBittorrentClient:
    current = list(listed)

    def handler(request):
        if request.url.path.endswith("/auth/login"):
            return httpx.Response(200, text="Ok.")
        if request.url.path.endswith("/torrents/add"):
            current.extend(after_add)
            return httpx.Response(200, text="Ok.")
        hashes = request.url.params.get("hashes")
        return httpx.Response(
            200, json=[{"hash": h} for h in current if not hashes or h == hashes]
        )

    client = QBittorrentClient(host="qbit", port=8080)
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client


@pytest.mark.asyncio
async def test_regrab_returns_its_own_hash_not_the_newest():
    client = _qbit([HASH, "b" * 40], after_add=[])
    assert await client.add_torrent(f"magnet:?xt=urn:btih:{HASH}") == HASH


@pytest.mark.asyncio
async def test_unidentifiable_torrent_is_not_guessed(monkeypatch):
    async def _no_wait(_):
        return None

    monkeypatch.setattr("asyncio.sleep", _no_wait)
    client = _qbit(["b" * 40], after_add=[])
    client._fetcher = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(500))
    )
    with pytest.raises(RuntimeError):
        await client.add_torrent("http://prowlarr/dl")
