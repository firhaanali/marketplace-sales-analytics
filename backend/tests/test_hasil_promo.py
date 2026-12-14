import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.hasil_promo import jendela, vonis  # noqa: E402

T0 = datetime(2026, 11, 1, tzinfo=timezone.utc)


def test_belum_mulai():
    assert jendela(T0, T0 + timedelta(days=30), T0 - timedelta(hours=1)) is None


def test_jendela_berjalan_dibatasi_sekarang():
    awal, akhir, sebelum = jendela(T0, T0 + timedelta(days=30), T0 + timedelta(days=10))
    assert (akhir - awal) == timedelta(days=10)
    assert sebelum == T0 - timedelta(days=10)


def test_jendela_selesai_dibatasi_berakhir():
    awal, akhir, sebelum = jendela(T0, T0 + timedelta(days=30), T0 + timedelta(days=90))
    assert akhir == T0 + timedelta(days=30)
    assert sebelum == T0 - timedelta(days=30)


@pytest.mark.parametrize("sebelum,selama,hari,selesai,harapan", [
    (0, 0, 10, False, "tidak_ada_penjualan"),
    (0, 3, 10, False, "naik"),
    (10, 12, 10, False, "naik"),
    (10, 11, 10, False, "tetap"),
    (10, 8, 10, False, "turun"),
    (10, 20, 3, False, "terlalu_dini"),
    (10, 20, 3, True, "naik"),
])
def test_vonis(sebelum, selama, hari, selesai, harapan):
    assert vonis(sebelum, selama, hari, selesai) == harapan
