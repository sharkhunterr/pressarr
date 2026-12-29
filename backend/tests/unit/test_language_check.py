import fitz
import pytest
from sqlalchemy import select

from app.models.blocklist import Blocklist
from app.models.history import History
from app.models.issue import Issue
from app.models.issue_file import IssueFile
from app.models.magazine import Magazine
from app.models.quality_profile import QualityProfile
from app.models.root_folder import RootFolder
from app.services.import_service import import_file_for_issue, process_downloaded_file
from app.services.language_check import detect_language

ENGLISH = "The story of the river and the people that live with it is one that they have told for years."
GERMAN = "Der Fluss und die Menschen, die mit dem Wasser leben, sind nicht nur eine Geschichte von den Alpen."
RELEASE = "National Geographic - 12.2026"


def _pdf(path, sentence, pages=6):
    doc = fitz.open()
    for _ in range(pages):
        page = doc.new_page()
        if sentence:
            page.insert_textbox(page.rect + (20, 20, -20, -20), " ".join([sentence] * 12), fontsize=8)
    doc.save(str(path))
    doc.close()
    return path


def test_the_language_of_the_text_is_read(tmp_path):
    assert detect_language(_pdf(tmp_path / "en.pdf", ENGLISH)) == "en"
    assert detect_language(_pdf(tmp_path / "de.pdf", GERMAN)) == "de"


def test_a_scan_without_text_or_an_unreadable_file_is_not_judged(tmp_path):
    assert detect_language(_pdf(tmp_path / "scan.pdf", None)) is None
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a pdf")
    assert detect_language(broken) is None


async def _issue(session, tmp_path, language=None):
    library = tmp_path / "library"
    library.mkdir()
    folder = RootFolder(path=str(library))
    profile = QualityProfile(name="Any", cutoff="pdf")
    session.add_all([folder, profile])
    await session.flush()
    magazine = Magazine(
        title="National Geographic", title_slug="national-geographic",
        root_folder_id=folder.id, quality_profile_id=profile.id, language=language,
    )
    session.add(magazine)
    await session.flush()
    issue = Issue(magazine_id=magazine.id, year=2026, month=12, status="snatched", monitored=True)
    session.add(issue)
    await session.commit()
    return magazine, issue


@pytest.mark.asyncio
async def test_a_downloaded_issue_in_another_language_is_not_imported(
    test_session, test_config, tmp_path,
):
    test_config.wanted_search_edition_language = "en"
    test_config.ai_enrichment_enabled = False
    magazine, issue = await _issue(test_session, tmp_path)
    file = _pdf(tmp_path / f"{RELEASE}.pdf", GERMAN)

    result = await process_downloaded_file(
        test_session, file, test_config, magazine_id=magazine.id, issue_id=issue.id,
        source_type="usenet", source_release_title=RELEASE,
    )

    assert not result["success"]
    assert result["message"].startswith("Rejected:")
    assert file.exists()
    assert (await test_session.execute(select(IssueFile))).scalars().all() == []
    assert (await test_session.get(Issue, issue.id)).status == "wanted"
    assert (await test_session.execute(select(Blocklist.release_title))).scalars().all() == [RELEASE]
    events = (await test_session.execute(select(History.event_type))).scalars().all()
    assert "import_rejected" in events


@pytest.mark.asyncio
async def test_the_direct_import_refuses_it_too(test_session, test_config, tmp_path):
    test_config.wanted_search_edition_language = "en"
    _, issue = await _issue(test_session, tmp_path)

    result = await import_file_for_issue(
        test_session, _pdf(tmp_path / "x.pdf", GERMAN), issue.id, test_config,
    )

    assert result["message"].startswith("Rejected:")


@pytest.mark.asyncio
async def test_the_magazine_language_wins_over_the_global_one(test_session, test_config, tmp_path):
    test_config.wanted_search_edition_language = "en"
    _, issue = await _issue(test_session, tmp_path, language="de")

    result = await import_file_for_issue(
        test_session, _pdf(tmp_path / "x.pdf", GERMAN), issue.id, test_config,
    )

    assert result["success"], result


@pytest.mark.asyncio
async def test_a_refused_file_creates_no_issue(test_session, test_config, tmp_path):
    test_config.wanted_search_edition_language = "en"
    test_config.ai_enrichment_enabled = False
    magazine, issue = await _issue(test_session, tmp_path)

    result = await process_downloaded_file(
        test_session, _pdf(tmp_path / "National Geographic - 2027-03.pdf", GERMAN),
        test_config, magazine_id=magazine.id,
    )

    assert result["message"].startswith("Rejected:")
    assert (await test_session.execute(select(Issue.id))).scalars().all() == [issue.id]


@pytest.mark.asyncio
async def test_the_magazine_language_can_be_set_and_cleared(client, test_session, tmp_path):
    magazine, _ = await _issue(test_session, tmp_path)
    url = f"/api/v1/magazine/{magazine.id}"

    for language in ("de", ""):
        assert (await client.put(url, json={"language": language})).status_code == 200
        assert (await client.get(url)).json()["language"] == language


@pytest.mark.asyncio
async def test_without_a_preferred_language_nothing_is_refused(test_session, test_config, tmp_path):
    # The magazine's language may be a wrong guess of the metadata lookup.
    _, issue = await _issue(test_session, tmp_path, language="fr")

    result = await import_file_for_issue(
        test_session, _pdf(tmp_path / "x.pdf", GERMAN), issue.id, test_config,
    )

    assert result["success"], result
