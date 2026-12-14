"""
Aturan penimpaan settlement_status saat upsert clean_sales.

Bug yang dikunci: order 'belum_turun' yang kemudian dibatalkan pembeli tetap
'belum_turun' (hanya 'lunas' yang boleh menimpa), sehingga order batal ikut
terhitung pending (490 baris di prod, 2026-10-30).
"""
import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, literal, select

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.settlement_status import ekspresi_settlement_status  # noqa: E402


def _hasil(baru, lama):
    eng = create_engine("sqlite://")
    with eng.connect() as c:
        return c.execute(select(ekspresi_settlement_status(literal(baru), literal(lama)))).scalar()


@pytest.mark.parametrize("baru,lama,harapan", [
    ("lunas", "belum_turun", "lunas"),
    ("lunas", "dibatalkan", "lunas"),
    ("dibatalkan", "belum_turun", "dibatalkan"),   # bug: dulu tetap belum_turun
    ("dibatalkan", "lunas", "lunas"),
    ("belum_turun", "dibatalkan", "dibatalkan"),
    ("belum_turun", "lunas", "lunas"),
    ("belum_turun", "belum_turun", "belum_turun"),
])
def test_settlement_status_upsert(baru, lama, harapan):
    assert _hasil(baru, lama) == harapan
