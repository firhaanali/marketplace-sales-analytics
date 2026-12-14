import os

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services import kemampuan_api as k  # noqa: E402


def test_status_saklar_mengikuti_settings(monkeypatch):
    monkeypatch.setattr(k.settings, "SHOPEE_BOOST_AUTO", False)
    boost = next(f for f in k.katalog()["fitur"] if f["saklar"] == "SHOPEE_BOOST_AUTO")
    assert boost["status"] == "mati" and boost["bisa_otomasi"]
    monkeypatch.setattr(k.settings, "SHOPEE_BOOST_AUTO", True)
    boost = next(f for f in k.katalog()["fitur"] if f["saklar"] == "SHOPEE_BOOST_AUTO")
    assert boost["status"] == "otomatis"


def test_semua_entri_valid():
    hasil = k.katalog()["fitur"]
    assert {f["marketplace"] for f in hasil} == {"tiktok", "shopee", "lazada"}
    assert all(f["status"] in k.STATUS_LABEL for f in hasil)
    # 13 Dec 2026: TikTok voucher writing got an API (Promotion 202611); Shopee creator samples still have none
    voucher = next(f for f in hasil if f["marketplace"] == "tiktok" and f["fitur"].startswith("Buat / ubah / akhiri voucher"))
    assert voucher["bisa_otomasi"] is True
    # 14 Dec 2026: the first voucher created from the recommendation was read back from TikTok
    buat = next(f for f in hasil if f["marketplace"] == "tiktok" and f["fitur"].startswith("Buat voucher dari saran"))
    assert buat["status"] == "aktif"
    sampel = next(f for f in hasil if f["marketplace"] == "shopee" and f["fitur"] == "Permintaan sampel kreator")
    assert sampel["bisa_otomasi"] is False
    assert all("{" not in (f["catatan"] or "") for f in hasil)


def test_setiap_saklar_katalog_ada_di_settings_dan_terbaca():
    from config.settings import settings
    from services.kemampuan_api import KATALOG, katalog
    saklar = {e["saklar"] for e in KATALOG if e.get("saklar")}
    assert all(hasattr(settings, s) for s in saklar)
    assert saklar <= set(katalog()["saklar"])
