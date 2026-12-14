import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.stok_efektif import bangun, kanal_kosong, status  # noqa: E402


def _e(mp, total, aktif=True, terkunci=0, nama=None, sku_asli=None, dilihat=None):
    return {"tersedia": total - terkunci, "terkunci": terkunci, "total": total,
            "tersedia_nonaktif": 0, "aktif": aktif, "nama": nama, "sku_asli": sku_asli,
            "marketplace": mp, "shop_id": "S1",
            "listing": [{"aktif": aktif, "stok_total": total, "dilihat": dilihat}]}


def _g(tersedia, fisik=None, dipesan=0):
    return {"dihitung": True, "tersedia": tersedia,
            "fisik": tersedia + dipesan if fisik is None else fisik, "dipesan": dipesan}


def test_gudang_menang_atas_kanal():
    # Kasus Freesia Merah: TikTok 0, Lazada 65, gudang 60 → bukan stockout.
    kanal = {"tiktok": {"freesia-merah-m": _e("tiktok", 0)},
             "lazada": {"freesia-merah-m": _e("lazada", 65)}}
    s = bangun(kanal, {"freesia-merah-m": _g(60, dipesan=2)})["freesia-merah-m"]
    assert (s.stok, s.sumber) == (60, "gudang")
    assert s.gudang == {"fisik": 62, "dipesan": 2, "tersedia": 60}
    assert status(s) == "timpang" and kanal_kosong(s) == ["tiktok"]


def test_tanpa_gudang_pakai_kanal_aktif_terbesar():
    kanal = {"tiktok": {"a": _e("tiktok", 7)},
             "shopee": {"a": _e("shopee", 9)},
             "lazada": {"a": _e("lazada", 40, aktif=False)}}
    s = bangun(kanal, {})["a"]
    assert (s.stok, s.sumber) == (9, "kanal")
    assert s.kanal == {"tiktok": 7, "shopee": 9}
    assert s.per_mp == {"tiktok": 7, "shopee": 9}
    assert status(s) == "healthy"


def test_promo_terkunci_tetap_dihitung_stok():
    # TikTok 10 dengan 10 terkunci flash sale: barangnya ada, bukan habis.
    kanal = {"tiktok": {"a": _e("tiktok", 10, terkunci=10)},
             "shopee": {"a": _e("shopee", 10)}}
    s = bangun(kanal, {})["a"]
    assert s.stok == 10 and kanal_kosong(s) == [] and status(s) == "healthy"
    assert s.terkunci == {"tiktok": 10}


def test_status_berurutan():
    def st(kanal, gudang=None):
        return status(bangun(kanal, gudang or {})["a"])
    assert st({"tiktok": {"a": _e("tiktok", 0)}, "shopee": {"a": _e("shopee", 0)}}) == "stockout"
    assert st({"tiktok": {"a": _e("tiktok", 0)}, "shopee": {"a": _e("shopee", 16)}}) == "timpang"
    assert st({"tiktok": {"a": _e("tiktok", 3)}, "shopee": {"a": _e("shopee", 4)}}) == "low"
    assert st({"tiktok": {"a": _e("tiktok", 6)}, "shopee": {"a": _e("shopee", 20)}}) == "mismatched"
    assert st({"tiktok": {"a": _e("tiktok", 5)}}, {"a": _g(0)}) == "stockout"
    assert st({"tiktok": {"a": _e("tiktok", 20)}}, {"a": _g(12)}) == "mismatched"


def test_tidak_dijual_dan_belum_dihitung_tidak_dinilai():
    s = bangun({"shopee": {"a": _e("shopee", 30, aktif=False)}}, {})["a"]
    assert s.stok is None and s.sumber is None


def test_dihitung_tanpa_listing_tetap_ikut():
    hasil = bangun({}, {"gudang-saja": _g(12)})
    assert hasil["gudang-saja"].stok == 12 and hasil["gudang-saja"].kanal == {}


def test_ejaan_tampil_dan_waktu_snapshot():
    kanal = {"tiktok": {"flamboyan-ivory-xl": _e("tiktok", 4, sku_asli="Flamboyan-Ivory-XL",
                                              dilihat="2026-10-15T01:00:00+00:00")},
             "shopee": {"flamboyan-ivory-xl": _e("shopee", 4, dilihat="2026-10-14T09:00:00+00:00")}}
    s = bangun(kanal, {})["flamboyan-ivory-xl"]
    assert s.tampil == "Flamboyan-Ivory-XL"
    assert s.dilihat == {"tiktok": "2026-10-15T01:00:00+00:00",
                         "shopee": "2026-10-14T09:00:00+00:00"}
    s2 = bangun(kanal, {}, {"flamboyan-ivory-xl": "FLAMBOYAN-Ivory-XL"})["flamboyan-ivory-xl"]
    assert s2.tampil == "FLAMBOYAN-Ivory-XL"


def test_dua_toko_satu_marketplace_tidak_dijumlah():
    kanal = {"tiktok:A": {"a": _e("tiktok", 70)}, "tiktok:B": {"a": _e("tiktok", 0)}}
    s = bangun(kanal, {})["a"]
    assert s.stok == 70 and s.per_mp == {"tiktok": 70}
    assert kanal_kosong(s) == ["tiktok:B"]
