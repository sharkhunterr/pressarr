"""Parallel indexer queries and one shared search per issue."""

import asyncio
from types import SimpleNamespace

import pytest

import app.indexers.prowlarr as prowlarr
import app.services.search_service as search_service
import app.services.wanted_search_service as wanted
from app.models.indexer_config import IndexerConfig


@pytest.mark.asyncio
async def test_queries_run_together_and_one_failure_keeps_the_rest(test_session, monkeypatch):
    test_session.add(IndexerConfig(name="Prowlarr", url="http://x", api_key="k"))
    await test_session.commit()
    running, most = 0, 0

    class Client:
        def __init__(self, **kwargs):
            pass

        async def search(self, query, **kwargs):
            nonlocal running, most
            running += 1
            most = max(most, running)
            await asyncio.sleep(0.01)
            running -= 1
            if query == "bad":
                raise RuntimeError("boom")
            return [SimpleNamespace(guid="same", title="A")]

    monkeypatch.setattr(prowlarr, "ProwlarrClient", Client)
    results, _, errors = await wanted._fetch_from_prowlarr(
        test_session, ["a", "bad", "b", "c", "d"],
    )
    assert most == wanted._PARALLEL_QUERIES
    assert [r._pressarr_matched_queries for r in results] == [["a", "b", "c", "d"]]
    assert "boom" in str(errors)


@pytest.mark.asyncio
async def test_a_second_search_of_an_issue_waits_for_the_first(monkeypatch):
    calls, release = [], asyncio.Event()

    async def run(issue_id, config, trigger):
        calls.append(issue_id)
        await release.wait()
        return SimpleNamespace(candidates=[])

    monkeypatch.setattr(search_service, "_run_issue_search", run)
    first = asyncio.create_task(search_service.search_issue(None, 7, None))
    second = asyncio.create_task(search_service.search_issue(None, 7, None))
    await asyncio.sleep(0)
    first.cancel()
    release.set()
    assert await second == []
    assert calls == [7]
    assert not search_service._issue_searches


@pytest.mark.asyncio
async def test_matches_are_listed_above_rejected_releases(monkeypatch):
    def candidate(title, final, python, dropped=None):
        return SimpleNamespace(
            indexer="i", source="s", quality="unknown", language="en", download_url="u",
            publish_date=None, seeders=None, guid=title, title=title, size=1, age=1,
            protocol="usenet",
            final_score=final, python_score=python, dropped_reason=dropped,
            is_blocklisted=False,
        )

    async def run(issue_id, config, trigger):
        return SimpleNamespace(candidates=[
            candidate("Kids", 0, 89, "different publication"), candidate("Issue", 76, 80),
        ])

    monkeypatch.setattr(search_service, "_run_issue_search", run)
    found = await search_service.search_issue(None, 8, None)
    assert [r.title for r in found] == ["Issue", "Kids"]
