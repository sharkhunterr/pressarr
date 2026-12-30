"""A wanted search that is due runs shortly after startup, not a full interval later."""

from datetime import UTC, datetime, timedelta

import pytest
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import database, scheduler
from app.models.history import History

INTERVAL = timedelta(hours=4)


async def _next_run_in(test_engine, test_session, monkeypatch, last_search_ago) -> timedelta:
    if last_search_ago is not None:
        when = datetime.now(UTC).replace(tzinfo=None) - last_search_ago
        test_session.add(History(event_type="searched", date=when, data='{"search_type": "scheduled"}'))
        await test_session.commit()
    jobs = AsyncIOScheduler()
    jobs.start(paused=True)
    jobs.add_job(print, "interval", seconds=INTERVAL.total_seconds(), id="wanted_search_sync")
    monkeypatch.setattr(scheduler, "scheduler", jobs)
    monkeypatch.setattr(
        database, "async_session_factory",
        async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False),
    )
    await scheduler.catch_up_wanted_search()
    wait = jobs.get_job("wanted_search_sync").next_run_time - datetime.now(UTC)
    jobs.shutdown(wait=False)
    return wait


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("last_search_ago", "expected"),
    [
        (None, timedelta(minutes=2)),
        (timedelta(hours=17), timedelta(minutes=2)),
        (timedelta(hours=1), timedelta(hours=3)),
    ],
)
async def test_first_run_follows_the_last_search(
    test_engine, test_session, monkeypatch, last_search_ago, expected
):
    wait = await _next_run_in(test_engine, test_session, monkeypatch, last_search_ago)

    assert abs(wait - expected) < timedelta(seconds=30)
