from pathlib import Path

import pytest
from sqlalchemy import select

from app.models.issue import Issue
from app.models.issue_file import IssueFile
from app.models.magazine import Magazine
from app.models.quality_profile import QualityProfile
from app.models.root_folder import RootFolder
from app.services.import_service import apply_template, import_file, import_file_for_issue

TEMPLATE = "{magazine_title}/{magazine_title} - {number} ({year}-{month:02d}).{format}"


async def _import(src: Path, library: Path, **kw):
    args = dict(
        file_path=src,
        library_path=library,
        magazine_title="Traveller",
        naming_template=TEMPLATE,
        number=None,
        year=2026,
        month=None,
        import_mode="copy",
    )
    args.update(kw)
    return await import_file(**args)


@pytest.mark.asyncio
async def test_two_files_with_the_same_name_are_both_kept(tmp_path):
    first = tmp_path / "a.pdf"
    second = tmp_path / "b.pdf"
    first.write_bytes(b"indian ocean")
    second.write_bytes(b"lakes")
    library = tmp_path / "library"

    one = await _import(first, library)
    two = await _import(second, library)

    assert one != two
    assert one.read_bytes() == b"indian ocean"
    assert two.read_bytes() == b"lakes"


@pytest.mark.asyncio
async def test_reimporting_the_library_file_does_not_duplicate_it(tmp_path):
    src = tmp_path / "a.pdf"
    src.write_bytes(b"x")
    library = tmp_path / "library"
    dest = await _import(src, library)

    assert await _import(dest, library) == dest
    assert list(dest.parent.iterdir()) == [dest]


def test_month_without_issue_number_names_by_date():
    name = apply_template(TEMPLATE, "National Geographic", None, None, 2027, 1)
    assert name == "National Geographic/National Geographic - 2027-01.pdf"


def test_issue_number_is_kept_when_known():
    name = apply_template(TEMPLATE, "National Geographic", 7, None, 2027, 1)
    assert name.startswith("National Geographic/National Geographic - ")
    assert "7" in name and "(2027-01)" in name


@pytest.mark.asyncio
async def test_importing_for_an_issue_replaces_its_file(test_session, test_config, tmp_path):
    folder = RootFolder(path=str(tmp_path / "library"))
    profile = QualityProfile(name="any", cutoff="unknown")
    test_session.add_all([folder, profile])
    await test_session.flush()
    magazine = Magazine(
        title="Traveller", title_slug="traveller", frequency="monthly",
        root_folder_id=folder.id, quality_profile_id=profile.id,
    )
    test_session.add(magazine)
    await test_session.flush()
    issue = Issue(magazine_id=magazine.id, year=2027, month=1, status="wanted")
    test_session.add(issue)
    await test_session.commit()
    issue_id = issue.id

    for name, body in (("first.pdf", b"old"), ("second.pdf", b"new")):
        src = tmp_path / name
        src.write_bytes(body)
        test_session.expire_all()  # each real import runs in a fresh session
        result = await import_file_for_issue(test_session, src, issue_id, test_config)
        assert result["success"], result
        await test_session.commit()

    record = (await test_session.execute(select(IssueFile))).scalars().one()
    assert record.source_type == "manual"
    files = [p for p in (tmp_path / "library").rglob("*.pdf")]
    assert files == [Path(record.path)]
    assert not files[0].stem.endswith("(2)")  # the replaced file's name is free again
    assert files[0].read_bytes() == b"new"
