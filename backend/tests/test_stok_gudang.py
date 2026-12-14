"""
Stok gudang (stok induk) — logika murni di services/stok_gudang.py.

Yang dikunci: kapan barang pesanan dianggap keluar gudang, apa yang
dihitung terjual/dipesan/retur relatif ke opname, rumus fisik & tersedia,
dan — alasan fitur ini ada — Sinkron Stok tidak lagi menyarankan stok
tertinggi antar kanal untuk SKU yang sudah dihitung (sumber oversell).
"""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.stock_sync import _nilai_sku  # noqa: E402
from services.stok_gudang import (  # noqa: E402
    BarisPesanan, _bandingkan, hitung_sku, rangkum_pesanan, ref_retur, waktu_keluar,
)

SEKARANG = datetime(2026, 10, 15, 12, 0, tzinfo=timezone.utc)
T0 = SEKARANG - timedelta(days=3)
SEBELUM = T0 - timedelta(hours=5)
SESUDAH = T0 + timedelta(hours=5)


def _p(bucket, qty=1, keluar=None, waktu=SESUDAH, batal=None, sku="freesia-merah-m",
       order="A1", mp="tiktok"):
    return BarisPesanan(marketplace=mp, order_id=order, sku=sku, qty=qty, bucket=bucket,
                        waktu=waktu, keluar=keluar, batal=batal)


def test_waktu_kirim_paling_menentukan():
    assert waktu_keluar("diproses", SESUDAH, None, SEBELUM) == SESUDAH


def test_selesai_tanpa_waktu_kirim_pakai_waktu_sampai_lalu_pesanan():
    assert waktu_keluar("selesai", None, SESUDAH, SEBELUM) == SESUDAH
    assert waktu_keluar("selesai", None, None, SEBELUM) == SEBELUM
    assert waktu_keluar("retur", None, None, SEBELUM) == SEBELUM


def test_batal_sebelum_dikirim_tidak_pernah_keluar():
    assert waktu_keluar("dibatalkan", None, None, SEBELUM) is None
    assert waktu_keluar("diproses", None, None, SEBELUM) is None


def test_batal_setelah_dikirim_tetap_keluar():
    assert waktu_keluar("dibatalkan", SESUDAH, None, SEBELUM) == SESUDAH


def test_hanya_yang_keluar_sesudah_opname_mengurangi():
    per, _ = rangkum_pesanan(
        [_p("selesai", 2, keluar=SESUDAH), _p("selesai", 5, keluar=SEBELUM, order="A2")],
        {"freesia-merah-m": T0}, SEKARANG, set())
    assert per["freesia-merah-m"]["terjual"] == 2


def test_pesanan_terbuka_dipesan_yang_basi_tidak():
    per, _ = rangkum_pesanan(
        [_p("diproses", 1), _p("belum_bayar", 2, order="A2"),
         _p("diproses", 4, order="A3", waktu=SEKARANG - timedelta(days=45))],
        {}, SEKARANG, set())
    assert per["freesia-merah-m"]["dipesan"] == 3
    assert per["freesia-merah-m"]["basi"] == 4


def test_retur_menunggu_sampai_diterima():
    b = _p("dibatalkan", 1, keluar=SESUDAH, batal=SESUDAH + timedelta(days=1))
    _, retur = rangkum_pesanan([b], {"freesia-merah-m": T0}, SEKARANG, set())
    assert retur == [b]
    _, retur = rangkum_pesanan([b], {"freesia-merah-m": T0}, SEKARANG,
                               {(ref_retur("tiktok", "A1"), "freesia-merah-m")})
    assert retur == []


def test_retur_barang_yang_keluar_sebelum_hitung_fisik_tidak_ditunggu():
    # Sudah tercakup di opname bila kembali; menandainya diterima = stok dobel.
    b = _p("dibatalkan", 1, keluar=SEBELUM, batal=SESUDAH)
    _, retur = rangkum_pesanan([b], {"freesia-merah-m": T0}, SEKARANG, set())
    assert retur == []
    _, retur = rangkum_pesanan([b], {}, SEKARANG, set())
    assert retur == [b]


def test_batal_sebelum_kirim_bukan_retur():
    _, retur = rangkum_pesanan([_p("dibatalkan", 1, batal=SESUDAH)], {}, SEKARANG, set())
    assert retur == []


def test_belum_dihitung_fisik_tidak_diketahui():
    g = hitung_sku(None, {}, {"dipesan": 2})
    assert not g["dihitung"] and g["fisik"] is None and g["dipesan"] == 2


def test_fisik_dan_tersedia():
    g = hitung_sku({"qty": 10, "at": T0},
                   {"masuk": 5, "keluar": -1, "retur_masuk": 1},
                   {"terjual": 2, "dipesan": 3})
    assert g["fisik"] == 10 + 5 - 1 + 1 - 2
    assert g["tersedia"] == 13 - 3
    assert g["keluar"] == 1 and not g["minus"]


def test_dipesan_melebihi_fisik_ditandai_minus():
    g = hitung_sku({"qty": 1, "at": T0}, {}, {"dipesan": 3})
    assert g["tersedia"] == 0 and g["minus"]


def _k(stok, terkunci=0):
    return {"tersedia": stok - terkunci, "terkunci": terkunci, "total": stok, "aktif": True}


def test_aturan_stok_tertinggi_mengembalikan_pesanan():
    # Stok 10 di semua kanal; pesanan 2 di TikTok → TikTok 8, Shopee masih 10.
    per = {"tiktok": _k(8), "shopee": _k(10)}
    assert _nilai_sku(per)["saran"] == 10

    g = hitung_sku({"qty": 10, "at": T0}, {}, {"dipesan": 2})
    n = _nilai_sku(per, g)
    assert n["saran"] == 8 and n["sumber_saran"] == "gudang"
    assert n["selisih"]


def test_satu_kanal_beda_dari_gudang_tetap_selisih():
    g = hitung_sku({"qty": 5, "at": T0}, {}, {})
    n = _nilai_sku({"tiktok": _k(9)}, g)
    assert n["saran"] == 5 and n["selisih"] and n["satu_kanal"]


def test_beda_kanal_dibanding_total_termasuk_promo():
    # Gudang tersedia 10; TikTok total 10 tapi 8 terkunci flash sale → sama,
    # bukan "beda" (mesin kirim juga membandingkan total).
    g = hitung_sku({"qty": 10, "at": T0}, {}, {})
    assert _bandingkan(g, {"tiktok": _k(10, terkunci=8)}) == {}
    assert _bandingkan(g, {"tiktok": _k(7)}) == {"tiktok": -3}
