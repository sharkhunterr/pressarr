"""Work out which ID qBittorrent will give a torrent, from its download URL."""

import base64
import hashlib
import re
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

_MAX_TORRENT_BYTES = 10 * 1024 * 1024


def _from_magnet(url: str) -> str | None:
    v1 = v2 = None
    for xt in parse_qs(urlsplit(url).query).get("xt", []):
        if m := re.fullmatch(r"urn:btmh:1220([0-9a-fA-F]{64})", xt):
            v2 = m.group(1)[:40].lower()
        elif m := re.fullmatch(r"urn:btih:([0-9a-fA-F]{40})", xt):
            v1 = m.group(1).lower()
        elif m := re.fullmatch(r"urn:btih:([A-Za-z2-7]{32})", xt):
            v1 = base64.b32decode(m.group(1).upper()).hex()
    return v2 or v1


def _end_of(data: bytes, i: int) -> int:
    """Index just past the bencoded value starting at ``i``."""
    token = data[i : i + 1]
    if token == b"i":
        return data.index(b"e", i) + 1
    if token in (b"l", b"d"):
        i += 1
        while data[i : i + 1] != b"e":
            i = _end_of(data, i)
        return i + 1
    colon = data.index(b":", i)
    end = colon + 1 + int(data[i:colon])
    if end > len(data):
        raise ValueError("truncated string")
    return end


def _entries(data: bytes) -> dict[bytes, bytes]:
    """Keys of a bencoded dict, each with its still-encoded value."""
    if data[:1] != b"d":
        raise ValueError("not a dict")
    out: dict[bytes, bytes] = {}
    i = 1
    while data[i : i + 1] != b"e":
        key_end = _end_of(data, i)
        value_end = _end_of(data, key_end)
        out[data[data.index(b":", i) + 1 : key_end]] = data[key_end:value_end]
        i = value_end
    return out


def _from_torrent(data: bytes) -> str | None:
    try:
        info = _entries(data)[b"info"]
        # qBittorrent names v2 and hybrid torrents by their truncated SHA-256
        if _entries(info).get(b"meta version") == b"i2e":
            return hashlib.sha256(info).hexdigest()[:40]
        return hashlib.sha1(info).hexdigest()
    except (KeyError, ValueError, RecursionError):
        return None


def _origin(url: str) -> tuple[str, str, int]:
    parsed = httpx.URL(url)
    return parsed.scheme, parsed.host, parsed.port or (443 if parsed.scheme == "https" else 80)


async def info_hash(url: str, http: httpx.AsyncClient, trusted: tuple[str, ...] = ()) -> str | None:
    """Return the torrent ID behind a magnet or .torrent URL, or None.

    Grab URLs arrive through an API without a login, so only the ``trusted``
    (indexer) servers are ever contacted, redirects included.
    """
    try:
        allowed = {_origin(t) for t in trusted}
        for _ in range(5):
            if url.startswith("magnet:"):
                return _from_magnet(url)
            if not url.startswith(("http://", "https://")) or _origin(url) not in allowed:
                return None
            resp = await http.get(url, follow_redirects=False)
            if resp.is_redirect:
                url = urljoin(url, resp.headers.get("location", ""))
                continue
            if resp.status_code != 200 or len(resp.content) > _MAX_TORRENT_BYTES:
                return None
            return _from_torrent(resp.content)
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        return None
    return None
