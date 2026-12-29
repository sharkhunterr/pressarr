"""A daily's file is filed under the day its release names, not merely the issue it was grabbed for."""

from datetime import date

import pytest
from sqlalchemy import select

from app.models.issue import Issue
from app.models.issue_file import IssueFile
from app.models.magazine import Magazine
from app.models.quality_profile import QualityProfile
from app.models.root_folder import RootFolder
from app.services.import_service import process_downloaded_file


async def _magazine(session, tmp_path, frequency, days):
    folder = RootFolder(path=str(tmp_path / "library"))
    profile = QualityProfile(name="any", cutoff="unknown")
    session.add_all([folder, profile])
    await session.flush()
    magazine = Magazine(
        title="The Daily Paper", title_slug="the-daily-paper", frequency=frequency,
        root_folder_id=folder.id, quality_profile_id=profile.id,
    )
    session.add(magazine)
    await session.flush()
    issues = {}
    for day, status in days.items():
        issue = Issue(
            magazine_id=magazine.id, year=2026, month=12, day=day,
            publication_date=date(2026, 12, day), status=status,
        )
        session.add(issue)
        await session.flush()
        issues[day] = issue.id
    await session.commit()
    return issues


async def _grab(session, config, tmp_path, issue_id, release, name="download.pdf"):
    src = tmp_path / name
    src.write_bytes(b"made up")
    session.expire_all()
    result = await process_downloaded_file(
        session, src, config, issue_id=issue_id, source_release_title=release,
    )
    await session.commit()
    return result


async def _filed(session):
    return [f.issue_id for f in (await session.execute(select(IssueFile))).scalars()]


@pytest.mark.asyncio
async def test_another_days_release_goes_to_that_days_issue(test_session, test_config, tmp_path):
    issues = await _magazine(test_session, tmp_path, "daily", {24: "wanted", 26: "snatched"})

    result = await _grab(test_session, test_config, tmp_path, issues[26],
                         "The Daily Paper Thursday December 24, 2026", "The Daily Paper - 2026-12-26.pdf")

    assert result["success"], result
    assert await _filed(test_session) == [issues[24]]
    assert (await test_session.get(Issue, issues[26])).status == "wanted"


@pytest.mark.asyncio
async def test_another_days_release_is_refused_when_that_day_is_not_waiting(test_session, test_config, tmp_path):
    issues = await _magazine(test_session, tmp_path, "daily", {26: "snatched"})

    result = await _grab(test_session, test_config, tmp_path, issues[26],
                         "The Daily Paper 14 November 2026")

    assert not result["success"]
    assert "2026-11-14" in result["message"]
    assert await _filed(test_session) == []
    assert (await test_session.get(Issue, issues[26])).status == "wanted"


@pytest.mark.asyncio
@pytest.mark.parametrize("release", ["The Daily Paper 26 December 2026", "The Daily Paper", None])
async def test_the_right_day_or_no_day_imports(test_session, test_config, tmp_path, release):
    issues = await _magazine(test_session, tmp_path, "daily", {26: "snatched"})

    result = await _grab(test_session, test_config, tmp_path, issues[26], release)

    assert result["success"], result
    assert await _filed(test_session) == [issues[26]]


@pytest.mark.asyncio
async def test_other_frequencies_are_left_alone(test_session, test_config, tmp_path):
    issues = await _magazine(test_session, tmp_path, "weekly", {26: "snatched"})

    result = await _grab(test_session, test_config, tmp_path, issues[26], "The Daily Paper 24 December 2026")

    assert result["success"], result
    assert await _filed(test_session) == [issues[26]]
