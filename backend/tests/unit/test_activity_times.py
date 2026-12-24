from datetime import datetime

from app.services.activity_service import _with_offset


def test_activity_times_carry_the_server_offset():
    naive = datetime(2026, 12, 22, 18, 0)
    assert datetime.fromisoformat(_with_offset(naive)).utcoffset() is not None
    assert _with_offset(naive.isoformat()) == _with_offset(naive)
    assert _with_offset(None) is None
