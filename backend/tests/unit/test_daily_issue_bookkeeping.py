"""A grabbed daily issue must survive its own import, and past days must be searchable."""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.download_clients.base import DownloadStatus
from app.models.issue import Issue
from app.models.issue_file import IssueFile
from app.models.magazine import Magazine
from app.models.quality_profile import QualityProfile
from app.models.root_folder import RootFolder
from app.services import activity_service, calendar_service, download_service, magazine_service
from app.services.import_service import import_file_for_issue, process_downloaded_file


async def _magazine(session, library: str = "/magazines", **kw) -> Magazine:
    folder = RootFolder(path=library)
    profile = QualityProfile(name="any", cutoff="unknown")
    session.add_all([folder, profile])
    await session.flush()
    magazine = Magazine(
        title="The Daily", title_slug="the-daily", frequency="daily", monitored=True,
        root_folder_id=folder.id, quality_profile_id=profile.id, **kw,
    )
    session.add(magazine)
    await session.flush()
    return magazine


def _forecast(magazine: Magazine, day: date) -> Issue:
    return Issue(
        magazine_id=magazine.id, publication_date=day, year=day.year, month=day.month,
        day=day.day, status="upcoming", monitored=True, is_forecast=True,
    )


async def _dates(session) -> dict[date, Issue]:
    rows = (await session.execute(select(Issue))).scalars().all()
    return {r.publication_date: r for r in rows}


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["filename", "issue_id"])
async def test_import_onto_a_forecast_keeps_the_issue(test_session, test_config, tmp_path, path):
    magazine = await _magazine(test_session, str(tmp_path / "library"))
    today = date.today()
    forecasts = [_forecast(magazine, today + timedelta(days=n)) for n in (0, 1)]
    test_session.add_all(forecasts)
    await test_session.commit()
    issue_id, magazine_id = forecasts[0].id, magazine.id
    src = tmp_path / f"The Daily - {today:%d %B %Y}.pdf"
    src.write_bytes(b"%PDF today")

    test_session.expire_all()
    if path == "filename":
        result = await process_downloaded_file(
            test_session, src, test_config, magazine_id=magazine_id,
        )
    else:
        result = await import_file_for_issue(test_session, src, issue_id, test_config)
    await test_session.commit()

    assert result["success"], result
    test_session.expire_all()
    issues = await _dates(test_session)
    assert issues[today].id == issue_id
    assert issues[today].status == "available" and not issues[today].is_forecast
    assert today + timedelta(days=1) in issues  # tomorrow is left alone
    record = (await test_session.execute(select(IssueFile))).scalars().one()
    assert record.issue_id == issue_id


@pytest.mark.asyncio
async def test_reconcile_never_deletes_the_issue_it_was_given(test_session):
    magazine = await _magazine(test_session)
    issue = _forecast(magazine, date.today())
    test_session.add(issue)
    await test_session.flush()

    assert await calendar_service.reconcile_forecast(test_session, issue) is False
    assert date.today() in await _dates(test_session)


@pytest.mark.asyncio
async def test_new_past_start_date_creates_wanted_issues(test_session):
    magazine = await _magazine(test_session)
    start = date.today() - timedelta(days=2)

    await magazine_service.update_magazine(
        test_session, magazine.id, {"monitoring_start_date": start},
    )

    issues = await _dates(test_session)
    for n in range(3):
        assert issues[start + timedelta(days=n)].status == "wanted"
    assert issues[date.today() + timedelta(days=1)].status == "upcoming"


@pytest.mark.asyncio
@pytest.mark.parametrize("client_type,dismissed", [("sabnzbd", True), ("qbittorrent", False)])
async def test_failed_download_is_dismissed_only_for_usenet(monkeypatch, client_type, dismissed):
    errors, dropped = [], []

    async def create(**kw):
        return 1

    async def mark_error(aid, message):
        errors.append(message)

    monkeypatch.setattr(activity_service, "create", create)
    monkeypatch.setattr(activity_service, "mark_error", mark_error)
    monkeypatch.setattr(download_service, "dismiss_download", dropped.append)
    item = DownloadStatus(
        download_id="abc", name="x", status="failed", progress=0.0, size=0, speed=0, eta=0,
    )

    await download_service._mirror_download_to_activity(
        item, {"name": "c", "client_type": client_type},
    )

    assert errors
    assert dropped == (["abc"] if dismissed else [])
