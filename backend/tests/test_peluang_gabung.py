import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://x:y@localhost/z")
os.environ.setdefault("JWT_SECRET", "a" * 48)

from services.opportunity_engine import gabung_per_produk  # noqa: E402


def _o(sku, potensi, sev="medium", exe=False, tipe="gap_listing"):
    return {"type": tipe, "marketplace": "shopee", "product_name": "Aster", "canonical_sku": sku,
            "severity": sev, "potensi_omzet_bulan": potensi, "title": "t", "detail": "d",
            "metrics": {"qty_mo": potensi / 100}, "executable": exe}


def test_varian_sama_digabung_jadi_satu_kartu():
    hasil = gabung_per_produk([_o("a", 1000), _o("b", 3000, "high"), _o("c", 500)])
    assert len(hasil) == 1
    o = hasil[0]
    assert o["varian"] == 3 and o["potensi_omzet_bulan"] == 4500 and o["severity"] == "high"
    assert o["title"] == "Aster belum aktif di Shopee"


def test_yang_bisa_dieksekusi_tidak_digabung():
    hasil = gabung_per_produk([_o("a", 1000, exe=True), _o("b", 3000, exe=True)])
    assert len(hasil) == 2
