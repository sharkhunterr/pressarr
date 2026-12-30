"""Daily and weekly files are named by their day, and a rename never overwrites."""
from datetime import date

import pytest

from app.models.issue import Issue
from app.models.issue_file import IssueFile
from app.models.magazine import Magazine
from app.models.quality_profile import QualityProfile
from app.models.root_folder import RootFolder
from app.services.import_service import apply_template
from app.services.issue_service import rename_issues

TEMPLATE = "{magazine_title}/{magazine_title} - {number} ({year}-{month:02d}).{format}"


@pytest.mark.parametrize("frequency", ["daily", "weekly"])
def test_the_day_is_part_of_a_daily_or_weekly_name(frequency):
    name = apply_template(TEMPLATE, "The Daily", None, None, 2026, 12, 7, frequency=frequency)
    assert name == "The Daily/The Daily - 2026-12-07.pdf"


def test_monthly_names_and_unknown_days_are_unchanged():
    assert apply_template(TEMPLATE, "Mag", None, None, 2027, 1, 1, frequency="monthly") == (
        "Mag/Mag - 2027-01.pdf"
    )
    assert apply_template(TEMPLATE, "Mag", None, None, 2027, 1, None, frequency="daily") == (
        "Mag/Mag - 2027-01.pdf"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("frequency", ["daily", "monthly"])
async def test_rename_keeps_every_file(test_session, tmp_path, frequency):
    folder = RootFolder(path=str(tmp_path))
    profile = QualityProfile(name="any", cutoff="unknown")
    test_session.add_all([folder, profile])
    await test_session.flush()
    magazine = Magazine(
        title="Mag", title_slug="mag", frequency=frequency,
        root_folder_id=folder.id, quality_profile_id=profile.id,
    )
    test_session.add(magazine)
    await test_session.flush()
    (tmp_path / "Mag").mkdir()
    # The month-only names the old template produced.
    for day, name in ((1, "Mag - 2026-12.pdf"), (2, "Mag - 2026-12 (2).pdf"),
                      (3, "Mag - 2026-12 (3).pdf")):
        path = tmp_path / "Mag" / name
        path.write_bytes(str(day).encode())
        issue = Issue(
            magazine_id=magazine.id, publication_date=date(2026, 12, day), year=2026,
            month=12, day=day, status="available",
        )
        test_session.add(issue)
        await test_session.flush()
        test_session.add(IssueFile(
            issue_id=issue.id, magazine_id=magazine.id, path=str(path),
            relative_path=f"Mag/{name}", size=1, format="pdf", quality="unknown", original_filename=name,
        ))
    await test_session.commit()
    magazine_id = magazine.id
    test_session.expire_all()

    magazine = await test_session.get(Magazine, magazine_id)
    await rename_issues(test_session, magazine, TEMPLATE, str(tmp_path), preview_only=False)

    files = sorted((tmp_path / "Mag").iterdir())
    test_session.expire_all()
    magazine = await test_session.get(Magazine, magazine_id)
    await rename_issues(test_session, magazine, TEMPLATE, str(tmp_path), preview_only=False)
    assert sorted((tmp_path / "Mag").iterdir()) == files  # a second run moves nothing
    assert sorted(f.read_bytes() for f in files) == [b"1", b"2", b"3"]
    if frequency == "daily":
        assert [f.name for f in files] == [f"Mag - 2026-12-0{d}.pdf" for d in (1, 2, 3)]
