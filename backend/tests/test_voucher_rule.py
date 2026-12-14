import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.opportunity_engine import analisis_voucher  # noqa: E402


def test_kasus_user_voucher_10_persen_laba_30rb():
    # harga rata-rata 90rb, laba 30rb/pcs (margin 33%): voucher 10% = 9rb = 30% laba
    a = analisis_voucher(10, ns=9_000_000, qty=100, laba=3_000_000)
    assert a["harga_pcs"] == 90_000 and a["laba_pcs"] == 30_000
    assert abs(a["share"] - 0.30) < 0.01
    assert a["pct_aman"] == 8
    assert a["nominal_aman"] == 8_000
    assert a["min_belanja"] == 180_000


def test_margin_tipis_voucher_besar_memakan_lebih_dari_laba():
    a = analisis_voucher(10, ns=27_642_367, qty=252, laba=2_139_202)
    assert a["share"] > 1.0


def test_data_tak_cukup_atau_rugi_tidak_dinilai():
    assert analisis_voucher(10, 0, 10, 100) is None
    assert analisis_voucher(10, 1000, 0, 100) is None
    assert analisis_voucher(10, 1000, 10, -5) is None
    assert analisis_voucher(0, 1000, 10, 100) is None


def test_pct_aman_tidak_nol():
    assert analisis_voucher(5, ns=1_000_000, qty=10, laba=30_000)["pct_aman"] >= 1


def test_share_terukur_memakai_celah_nyata():
    # margin 19,8%, celah 2,04% omzet -> ±10% laba, jauh di bawah batas atas 50%
    a = analisis_voucher(10, ns=1_000_000, qty=10, laba=198_000, celah_pct_omzet=2.04)
    assert abs(a["share"] - 0.505) < 0.01
    assert abs(a["share_terukur"] - 0.103) < 0.01
    assert analisis_voucher(10, 1_000_000, 10, 198_000)["share_terukur"] is None
