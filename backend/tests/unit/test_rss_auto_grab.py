"""With rss_follows_auto_grab set, the RSS sync obeys the auto-grab switch; without it, it grabs as before."""

from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.indexers.prowlarr import ProwlarrClient
from app.models.history import History
from app.models.indexer_config import IndexerConfig
from app.scheduler import tasks
from app.services import download_service
from tests.unit.test_rss_daily_match import _setup

RELEASE = "The Daily Paper 28 December 2026"


async def _sync(test_engine, test_session, monkeypatch) -> list[str]:
    """One RSS sync over a feed that holds the wanted issue; returns the releases grabbed."""
    await _setup(test_session, "daily", [28])
    test_session.add(IndexerConfig(url="http://indexer", api_key="key"))
    await test_session.commit()
    grabbed = []

    async def rss_feed(self, **kwargs):
        return [SimpleNamespace(title=RELEASE, download_url="http://indexer/1", protocol="usenet", guid="1")]

    async def grab_release(db, issue_id, url, title, *args, **kwargs):
        grabbed.append(title)

    monkeypatch.setattr(ProwlarrClient, "rss_feed", rss_feed)
    monkeypatch.setattr(download_service, "grab_release", grab_release)
    monkeypatch.setattr(
        tasks, "async_session_factory",
        async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False),
    )
    await tasks.rss_sync()
    return grabbed


@pytest.mark.asyncio
async def test_auto_grab_off_reports_the_match_and_downloads_nothing(
    test_engine, test_session, test_config, monkeypatch
):
    test_config.wanted_search_rss_follows_auto_grab = True
    test_config.wanted_search_auto_grab_enabled = False

    assert await _sync(test_engine, test_session, monkeypatch) == []

    events = (await test_session.execute(select(History).where(History.event_type == "searched"))).scalars().all()
    assert len(events) == 1
    assert "auto_grab_off" in str(events[0].data)


@pytest.mark.asyncio
async def test_auto_grab_on_downloads_the_match(test_engine, test_session, test_config, monkeypatch):
    test_config.wanted_search_rss_follows_auto_grab = True
    test_config.wanted_search_auto_grab_enabled = True

    assert await _sync(test_engine, test_session, monkeypatch) == [RELEASE]


@pytest.mark.asyncio
async def test_by_default_the_sync_grabs_with_auto_grab_off(test_engine, test_session, test_config, monkeypatch):
    test_config.wanted_search_auto_grab_enabled = False

    assert await _sync(test_engine, test_session, monkeypatch) == [RELEASE]
