"""Preferred edition language: ranking, sister titles and queries."""

from types import SimpleNamespace

import pytest

import app.services.wanted_search_service as wanted
from app.services.edition import ENGLISH, UK, USA, edition_of, sibling_publication
from app.services.wanted_search_service import ScoredCandidate, _winner_key

NATGEO = "National Geographic"


@pytest.mark.parametrize("name,rank", [
    ("National Geographic USA - January 2027", USA),
    ("National.Geographic.US.01.2027", USA),
    ("National Geographic UK - 01.2027", UK),
    ("National Geographic - January 2027", ENGLISH),
    ("National Geographic Interactive - January 2027", ENGLISH),
    ("National Geographic Italia - Dicembre 2026", None),
    ("National Geographic France - 01.2027", None),
    ("National Geographic en Espanol - Enero 2027", None),
])
def test_edition(name, rank):
    assert edition_of(name, NATGEO)[0] == rank


def test_country_word_in_the_magazine_title_is_not_an_edition():
    assert edition_of("India Today - 22 December 2026", "India Today")[0] == ENGLISH


def test_sister_publications():
    assert sibling_publication("National Geographic Kids USA 01.2027", NATGEO) == "Kids"
    assert sibling_publication("National Geographic Traveler USA", NATGEO) == "Traveler"
    assert sibling_publication("National Geographic Traveler USA",
                               "National Geographic Traveller") is None


def test_a_newspapers_magazine_is_another_publication():
    wsj = "The Wall Street Journal"
    supplement = "The.Wall.Street.Journal.Magazine.December.2026"
    assert sibling_publication(supplement, wsj, "daily") == "magazine"
    assert sibling_publication("Wall Street Journal - 23 December 2026", wsj, "daily") is None
    assert sibling_publication("Wired Magazine - December 2026", "Wired", "monthly") is None


def _cand(edition, protocol, score):
    return ScoredCandidate(
        guid=f"{edition}{protocol}{score}", title="t", indexer="i", source="s",
        size=1, age=1, protocol=protocol, seeders=None, quality="unknown",
        language="en", download_url="", publish_date=None, parsed_number=None,
        parsed_year=2027, parsed_month=1, parsed_day=None,
        edition_rank=edition, final_score=score,
    )


def test_winner_order():
    us_torrent = _cand(USA, "torrent", 80)
    us_usenet = _cand(USA, "usenet", 70)
    uk_usenet = _cand(UK, "usenet", 90)
    weak_usenet = _cand(USA, "usenet", 20)
    ordered = sorted(
        [uk_usenet, weak_usenet, us_torrent, us_usenet],
        key=lambda c: _winner_key(c, 55.0, prefer_usenet=True),
    )
    assert ordered == [us_usenet, us_torrent, weak_usenet, uk_usenet]
    by_score = sorted([us_usenet, us_torrent], key=lambda c: _winner_key(c, 55.0))
    assert by_score == [us_torrent, us_usenet]


def _queries(config, frequency, english_only):
    magazine = SimpleNamespace(title="National Geographic", search_terms=None, frequency=frequency)
    issue = SimpleNamespace(number=None, year=2026, month=12, day=1)
    return wanted._build_queries(
        magazine, issue, config.wanted_search_query_templates, english_only,
    )


def test_a_monthly_english_magazine_is_asked_by_month_only(test_config):
    assert _queries(test_config, "monthly", True) == [
        "National Geographic december 2026",
        "National Geographic 12.2026",
        "National Geographic 2026",
    ]


def test_a_daily_keeps_the_day_queries(test_config):
    queries = _queries(test_config, "daily", True)
    assert "National Geographic 01 12 2026" in queries
    assert not any("décembre" in q for q in queries)
