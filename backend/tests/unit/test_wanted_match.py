"""Date matching in the wanted search: monthly vs weekly, month ranges."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.models.issue import Issue
from app.models.magazine import Magazine
from app.models.quality_profile import QualityProfile
from app.models.root_folder import RootFolder
from app.parser.magazine_parser import parse_magazine_filename
from app.services.import_service import process_downloaded_file
from app.services.wanted_search_service import (
    ScoredCandidate,
    _build_queries,
    _candidate_matches_issue,
    _is_coarse_frequency,
    _release_months,
)


def _cand(title, year=None, month=None, day=None, number=None):
    return ScoredCandidate(
        matched_queries=[], guid="g", title=title, indexer="i", source="s",
        size=1, age=0, protocol="usenet", seeders=None, quality="", language="",
        download_url="", publish_date=None, parsed_number=number,
        parsed_year=year, parsed_month=month, parsed_day=day,
        parsed_months=_release_months(title),
    )


def _issue(year, month, day=None, number=None):
    return SimpleNamespace(year=year, month=month, day=day, number=number)


def test_release_months_names_and_ranges():
    assert _release_months("Traveller UK - January-February 2027") == (1, 2)
    assert _release_months("Traveller UK 07_08 2026") == (7, 8)
    assert _release_months("National Geographic Traveler - 1-2.2027") == (1, 2)
    assert _release_months("Traveller UK - December 2026") == (12,)
    assert _release_months("Some Pack 2026") == ()


def test_coarse_frequency():
    assert _is_coarse_frequency("monthly")
    assert _is_coarse_frequency("Monthly")
    assert not _is_coarse_frequency("weekly")
    assert not _is_coarse_frequency("daily")
    assert not _is_coarse_frequency(None)


def test_monthly_issue_with_day_matches_day_less_release():
    c = _cand("Traveller UK - December 2026", 2026, 12)
    issue = _issue(2026, 12, day=22)
    assert _candidate_matches_issue(c, issue, coarse=True)
    # unchanged strict behaviour for day-precise titles
    assert not _candidate_matches_issue(c, issue, coarse=False)


def test_bimonthly_range_matches_either_month():
    c = _cand("Traveller UK - January-February 2027", 2027, 1)
    assert _candidate_matches_issue(c, _issue(2027, 1, day=5), coarse=True)
    assert _candidate_matches_issue(c, _issue(2027, 2, day=5), coarse=True)
    assert not _candidate_matches_issue(c, _issue(2027, 3, day=5), coarse=True)


def test_wrong_year_or_month_still_rejected():
    c = _cand("Traveller UK - December 2025", 2025, 12)
    assert not _candidate_matches_issue(c, _issue(2026, 12, day=22), coarse=True)
    c = _cand("Traveller UK - November 2026", 2026, 11)
    assert not _candidate_matches_issue(c, _issue(2026, 12, day=22), coarse=True)


def test_weekly_stays_strict():
    c = _cand("People Magazine December 2026", 2026, 12)
    assert not _candidate_matches_issue(c, _issue(2026, 12, day=22), coarse=False)
    c = _cand("People Magazine 22 December 2026", 2026, 12, 22)
    assert _candidate_matches_issue(c, _issue(2026, 12, day=22), coarse=False)


def test_a_monthly_issue_is_not_asked_by_day(test_config):
    magazine = SimpleNamespace(title="National Geographic", search_terms=None, frequency="monthly")
    queries = _build_queries(
        magazine, _issue(2026, 12, day=1), test_config.wanted_search_query_templates,
    )
    assert "National Geographic 12.2026" in queries
    assert not any(" 01 " in q or "-01-" in q or "/01/" in q for q in queries)


@pytest.mark.parametrize("name", [
    "National Geographic UK - 01.2027.pdf",
    "National.Geographic.UK.01.2027",
])
def test_month_year_is_read(name):
    parsed = parse_magazine_filename(name)
    assert (parsed.year, parsed.month) == (2027, 1)


def test_full_date_still_wins_over_month_year():
    parsed = parse_magazine_filename("Le Monde 20.08.2026.pdf")
    assert (parsed.year, parsed.month, parsed.day) == (2026, 8, 20)


@pytest.mark.asyncio
async def test_month_year_file_fills_the_wanted_issue(test_session, test_config, tmp_path):
    folder = RootFolder(path=str(tmp_path / "library"))
    profile = QualityProfile(name="any", cutoff="unknown")
    test_session.add_all([folder, profile])
    await test_session.flush()
    magazine = Magazine(
        title="National Geographic", title_slug="national-geographic",
        frequency="monthly", root_folder_id=folder.id,
        quality_profile_id=profile.id,
    )
    test_session.add(magazine)
    await test_session.flush()
    issue = Issue(magazine_id=magazine.id, year=2027, month=1, day=1, status="wanted")
    test_session.add(issue)
    await test_session.flush()
    wanted_id = issue.id
    src = tmp_path / "National Geographic UK - 01.2027.pdf"
    src.write_bytes(b"%PDF-1.4")
    Path(folder.path).mkdir()

    result = await process_downloaded_file(
        test_session, src, test_config, magazine_id=magazine.id,
    )

    assert result["success"], result
    assert result["issue_id"] == wanted_id
