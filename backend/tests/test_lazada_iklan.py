import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.lazada_sync import rentang_iklan  # noqa: E402


def test_rentang_iklan_dibatasi_kemarin():
    assert rentang_iklan("2026-11", date(2026, 11, 24)) == (date(2026, 11, 1), date(2026, 11, 23))
    assert rentang_iklan("2026-10", date(2026, 11, 24)) == (date(2026, 10, 1), date(2026, 10, 31))
    assert rentang_iklan("2026-12", date(2026, 12, 1)) is None
    assert rentang_iklan("2026-12", date(2027, 1, 5)) == (date(2026, 12, 1), date(2026, 12, 31))
