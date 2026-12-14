import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.biaya_kemasan import biaya, cocok  # noqa: E402


def test_biaya_polymailer_dengan_cadangan_rusak():
    # 30x40: Rp54.000 isi 100 = Rp540/kantong; 200 paket + 5% rusak.
    assert biaya(200, 54000, 100, 5) == 113400
    # 35x50: Rp44.500 isi 50 = Rp890/kantong; 30 paket, tanpa cadangan.
    assert biaya(30, 44500, 50, 0) == 26700


def test_ukuran_kemasan_menurut_jumlah_barang():
    assert cocok(1, 1, 1) and not cocok(2, 1, 1)
    assert cocok(2, 2, None) and cocok(5, 2, None) and not cocok(1, 2, None)
    assert cocok(3, None, None)
