"""An RSS release of a daily is matched to the issue of its day, not to any issue of its month."""

from datetime import date

import pytest

from app.models.issue import Issue
from app.models.magazine import Magazine
from app.models.quality_profile import QualityProfile
from app.models.root_folder import RootFolder
from app.services.smart_matcher import smart_match_rss_item, wanted_date_key


async def _setup(session, frequency, days, tolerance=0):
    folder = RootFolder(path="/library")
    profile = QualityProfile(name="any", cutoff="unknown")
    session.add_all([folder, profile])
    await session.flush()
    magazine = Magazine(
        title="The Daily Paper", title_slug="the-daily-paper", frequency=frequency,
        root_folder_id=folder.id, quality_profile_id=profile.id, date_tolerance_days=tolerance,
    )
    session.add(magazine)
    await session.flush()
    wanted = {}
    for day in days:
        issue = Issue(
            magazine_id=magazine.id, year=2026, month=12, day=day,
            publication_date=date(2026, 12, day), status="wanted",
        )
        session.add(issue)
        await session.flush()
        wanted.setdefault(wanted_date_key(issue, frequency), issue)
    await session.commit()
    await session.refresh(magazine, ["rules", "patterns"])
    return magazine, wanted


async def _match(session, magazine, wanted, title):
    match = await smart_match_rss_item(
        session, title, [magazine], wanted_by_number={}, wanted_by_date=wanted,
    )
    return match.issue.publication_date.day if match else None


@pytest.mark.asyncio
async def test_a_daily_release_takes_the_issue_of_its_day(test_session, test_config):
    magazine, wanted = await _setup(test_session, "daily", [25, 26, 28])

    assert await _match(test_session, magazine, wanted, "The Daily Paper 28 December 2026") == 28
    assert await _match(test_session, magazine, wanted, "The Daily Paper 27 December 2026") is None
    assert await _match(test_session, magazine, wanted, "The Daily Paper December 2026") is None


@pytest.mark.asyncio
async def test_a_daily_keeps_its_date_tolerance(test_session, test_config):
    magazine, wanted = await _setup(test_session, "daily", [25], tolerance=1)

    assert await _match(test_session, magazine, wanted, "The Daily Paper 26 December 2026") == 25
    assert await _match(test_session, magazine, wanted, "The Daily Paper 27 December 2026") is None


@pytest.mark.asyncio
async def test_a_monthly_is_still_matched_by_month(test_session, test_config):
    magazine, wanted = await _setup(test_session, "monthly", [1])

    assert await _match(test_session, magazine, wanted, "The Daily Paper December 2026") == 1
