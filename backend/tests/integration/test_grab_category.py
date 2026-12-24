"""A grab must use the category configured on the download client.

The monitor later asks the client for items in `client.category`; grabbing under a hard-coded
"pressarr" meant a client configured with any other category never saw its finished downloads.
"""

import pytest

from app.models.download_client import DownloadClient
from app.services import download_service


class _FakeClient:
    def __init__(self):
        self.calls = []

    async def add_nzb(self, url, category="pressarr"):
        self.calls.append(("nzb", category))
        return "nzo_1"

    async def add_torrent(self, url, category="pressarr"):
        self.calls.append(("torrent", category))
        return "hash_1"


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol,client_type,expected", [
    ("usenet", "sabnzbd", "nzb"),
    ("torrent", "qbittorrent", "torrent"),
])
async def test_grab_uses_the_clients_configured_category(test_session, monkeypatch, protocol, client_type, expected):
    test_session.add(DownloadClient(
        name="c", client_type=client_type, protocol=protocol, host="h", port=1,
        category="magazines", is_default=True, priority=1,
    ))
    await test_session.commit()
    fake = _FakeClient()
    monkeypatch.setattr(download_service, "_instantiate_client", lambda record: fake)

    await download_service.grab_release(
        test_session, download_url="http://x/y", title="T", protocol=protocol, guid="g", magazine_id=1,
    )
    assert fake.calls == [(expected, "magazines")]
