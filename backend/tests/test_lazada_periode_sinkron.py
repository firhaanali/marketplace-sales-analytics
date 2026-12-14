from datetime import datetime, timezone

from services.lazada_sync import periode_sinkron


def test_sync_covers_current_and_previous_month():
    assert periode_sinkron(datetime(2026, 11, 16, tzinfo=timezone.utc)) == ["2026-11", "2026-10"]
    assert periode_sinkron(datetime(2027, 1, 3, tzinfo=timezone.utc)) == ["2027-01", "2026-12"]
