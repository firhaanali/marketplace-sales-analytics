import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.waktu_ramai import ringkas  # noqa: E402


def test_ringkas_grid_dan_rata_rata():
    h = ringkas([(6, 20, 10, 1_000_000), (6, 15, 4, 400_000), (0, 20, 2, 200_000)], jumlah_minggu=2)
    assert h["grid"][6][20] == 10 and h["grid"][0][20] == 2
    assert h["per_hari"][6] == {"hari": "Sabtu", "pesanan": 14, "omzet": 1_400_000, "rata_rata": 7.0}
    assert h["per_jam"][20] == 12 and h["total"] == 16


def test_ringkas_pisah_organik_affiliate():
    h = ringkas([(3, 19, 10, 1_000_000, 1, 8), (3, 17, 6, 600_000, 4, 1)], jumlah_minggu=1)
    assert h["per_jam_organik"][17] == 4 and h["per_jam_afiliasi"][19] == 8
    assert h["grid_organik"][3][17] == 4 and h["total_cair"] == 14
