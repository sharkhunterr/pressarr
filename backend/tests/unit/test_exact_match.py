"""An exact title and date must be recognised even without any quality tag."""

import json
from types import SimpleNamespace

import pytest

import app.services.wanted_search_service as wanted
from app.models.issue import Issue
from app.models.magazine import Magazine
from app.models.quality_profile import QualityProfile
from app.models.root_folder import RootFolder
from app.parser.magazine_parser import parse_magazine_filename
from app.services.title_match import exact_title_match

WSJ = "The Wall Street Journal"
EXACT = "Wall Street Journal Wednesday December 23, 2026"


def _exact(release, magazine=WSJ, search_terms=None):
    parsed = parse_magazine_filename(release)
    return exact_title_match(parsed.title, release, magazine, search_terms)


@pytest.mark.parametrize("release", [
    EXACT,
    "The Wall Street Journal - 23 December 2026",
    "Wall.Street.Journal.USA.December.23.2026",
])
def test_exact_titles(release):
    assert _exact(release)


@pytest.mark.parametrize("release, magazine", [
    ("The Wall Street Journal Magazine - December 2026", WSJ),
    ("Wall Street Journal Europe - 23 December 2026", WSJ),
    ("The Sunday Times - 20 December 2026", "The Times"),
    ("The Times - 20 December 2026", "The Sunday Times"),
])
def test_other_publications(release, magazine):
    assert not _exact(release, magazine)


def test_weekday_that_belongs_to_the_title_is_kept():
    assert _exact("The Sunday Times - 20 December 2026", "The Sunday Times")


def test_search_terms_count_as_a_title():
    assert _exact("WSJ - 23 December 2026", search_terms="WSJ")


async def _search(session, config, monkeypatch, tmp_path, releases, frequency="daily"):
    async def fetch(db, queries):
        return [
            SimpleNamespace(
                title=title, guid=f"{title}-{protocol}", indexer="x", language=None,
                size=60_000_000, age=1, protocol=protocol, seeders=seeders,
                download_url="magnet:?xt=urn:btih:0" if protocol == "torrent" else "http://x/nzb",
                publish_date=None,
            )
            for title, protocol, seeders in releases
        ], ["x"], []

    monkeypatch.setattr(wanted, "_fetch_from_prowlarr", fetch)
    folder = RootFolder(path=str(tmp_path / "library"))
    profile = QualityProfile(name="any", cutoff="unknown")
    session.add_all([folder, profile])
    await session.flush()
    magazine = Magazine(
        title=WSJ, title_slug="wsj", frequency=frequency,
        root_folder_id=folder.id, quality_profile_id=profile.id,
    )
    session.add(magazine)
    await session.flush()
    issue = Issue(magazine_id=magazine.id, year=2026, month=12, day=23, status="wanted")
    session.add(issue)
    await session.commit()
    return await wanted.run_wanted_search(
        session, issue.id, config, trigger="manual", enable_auto_grab=False,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol, seeders", [("usenet", None), ("torrent", 96)])
async def test_exact_release_reaches_the_threshold(
    test_session, test_config, monkeypatch, tmp_path, protocol, seeders,
):
    result = await _search(
        test_session, test_config, monkeypatch, tmp_path, [(EXACT, protocol, seeders)],
    )
    winner = result.candidates[0]
    assert winner.is_winner and winner.exact_match
    assert winner.final_score >= test_config.wanted_search_auto_grab_threshold
    assert result.auto_grab_eligible and not result.auto_grab_attempted


@pytest.mark.asyncio
async def test_near_misses_get_no_lift(test_session, test_config, monkeypatch, tmp_path):
    test_config.wanted_search_edition_language = "en"
    result = await _search(
        test_session, test_config, monkeypatch, tmp_path,
        [
            ("Wall Street Journal Tuesday December 22, 2026", "usenet", None),
            ("Wall Street Journal Europe December 23, 2026", "usenet", None),
            ("Wall Street Journal December 23, 2026", "torrent", 0),
            ("Wall Street Journal German December 23, 2026", "usenet", None),
        ],
    )
    assert [c.title for c in result.candidates if c.exact_match] == []


def _cand(**parsed):
    fields = dict(parsed_number=None, parsed_year=2026, parsed_month=12, parsed_day=23)
    fields.update(parsed)
    return wanted.ScoredCandidate(
        guid="g", title="t", indexer="i", source="s", size=1, age=1, protocol="usenet",
        seeders=None, quality="unknown", language="unknown", download_url="",
        publish_date=None, **fields,
    )


def test_exact_issue_needs_the_same_day_unless_monthly():
    issue = Issue(year=2026, month=12, day=23)
    assert wanted._is_exact_issue(_cand(), issue, coarse=False)
    assert not wanted._is_exact_issue(_cand(parsed_day=22), issue, coarse=False)
    assert not wanted._is_exact_issue(_cand(parsed_day=None), issue, coarse=False)
    assert wanted._is_exact_issue(_cand(parsed_day=None), issue, coarse=True)
    assert not wanted._is_exact_issue(_cand(parsed_year=2025), issue, coarse=True)


@pytest.mark.asyncio
async def test_history_keeps_the_winner_first(test_session, test_config, monkeypatch, tmp_path):
    from sqlalchemy import select

    from app.models.history import History

    wrong_days = [
        (f"Wall Street Journal December {day}, 2026", "usenet", None) for day in range(1, 23)
    ] * 2
    await _search(
        test_session, test_config, monkeypatch, tmp_path,
        [*wrong_days, (EXACT, "usenet", None)],
    )
    event = (await test_session.execute(select(History))).scalars().one()
    data = json.loads(event.data)
    assert data["candidates"][0]["is_winner"] and data["candidates"][0]["exact_match"]


def test_a_magazine_with_a_language_only_matches_that_language():
    magazine = Magazine(title="Wall Street Journal", frequency="daily", language="de")
    issue = Issue(year=2026, month=12, day=23)
    cand = dict(title="Wall Street Journal December 23, 2026", parsed_title="Wall Street Journal")

    def cand_in(language):
        c = _cand()
        c.title, c.parsed_title, c.language = cand["title"], cand["parsed_title"], language
        return c

    assert wanted._exact_match(cand_in("german"), magazine, issue, "de")
    assert wanted._exact_match(cand_in("unknown"), magazine, issue, "de")
    assert not wanted._exact_match(cand_in("english"), magazine, issue, "de")


def test_another_day_is_never_offered_to_the_model():
    issue = Issue(year=2026, month=12, day=23)
    assert wanted._contradicts_issue(_cand(parsed_day=22), issue)
    assert not wanted._contradicts_issue(_cand(parsed_day=None), issue)
    assert not wanted._contradicts_issue(_cand(parsed_day=1), issue, coarse=True)
