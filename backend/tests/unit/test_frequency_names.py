"""Frequency names from metadata sources are turned into the ones the calendar schedules."""

import pytest
import sqlalchemy as sa

from app.frequency import normalize_frequency
from app.main import _migrate_add_columns
from app.models.magazine import Magazine
from app.models.quality_profile import QualityProfile
from app.models.root_folder import RootFolder
from app.services.calendar_service import FREQUENCY_DELTAS


@pytest.mark.parametrize(
    ("raw", "name"),
    [
        ("Hebd.", "weekly"),
        ("Mensuel", "monthly"),
        ("Trimestriel : 4 n°", "quarterly"),
        ("semi-annual", "semiannual"),
        ("Daily", "daily"),
    ],
)
def test_aliases_become_scheduled_names(raw, name):
    assert normalize_frequency(raw) == name
    assert name in FREQUENCY_DELTAS
    assert Magazine(frequency=raw).frequency == name


def test_unknown_names_are_kept():
    assert normalize_frequency("Twice a decade") == "Twice a decade"


@pytest.mark.asyncio
async def test_startup_fixes_stored_names(test_engine, test_session):
    root = RootFolder(path="/magazines")
    profile = QualityProfile(name="any", cutoff="pdf")
    test_session.add_all([root, profile])
    await test_session.commit()
    async with test_engine.begin() as conn:
        # A table insert bypasses the model, like a row an older version saved.
        await conn.execute(sa.insert(Magazine.__table__).values(
            title="T", title_slug="t", frequency="Hebd.",
            root_folder_id=root.id, quality_profile_id=profile.id,
        ))
        await conn.run_sync(_migrate_add_columns)
        stored = (await conn.execute(sa.text("SELECT frequency FROM magazine"))).scalar_one()
    assert stored == "weekly"
