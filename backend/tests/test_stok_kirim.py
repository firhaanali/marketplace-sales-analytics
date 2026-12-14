"""
Mesin pengirim stok — logika murni di services/stok_kirim.py.

Yang dikunci: hanya SKU yang sudah dihitung di Stok Gudang yang dikirim;
listing yang tak boleh ditulis dilewati dengan alasan; payload tiap
marketplace benar (termasuk item Shopee tanpa varian = model_id 0); gagal
sebagian Shopee terbaca; sidik pratinjau berubah bila angka berubah; dan
saklar utama / staging menolak pengiriman.
"""
import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from config.settings import settings  # noqa: E402
from services import stok_kirim  # noqa: E402
from services.stok_kirim import (  # noqa: E402
    KirimDitolak, gagal_shopee, kelompokkan, payload, sidik, susun_perubahan,
)


def _l(pid, vid, total, terkunci=0, aktif=True, gudang=None):
    return {"produk_id": pid, "varian_id": vid, "stok": total - terkunci, "stok_total": total,
            "terkunci": terkunci, "aktif": aktif, "status": "ACTIVATE" if aktif else "FREEZE",
            "dilihat": None, "gudang": gudang}


def _k(mp, listing, shop="S1"):
    aktif = any(x["aktif"] for x in listing)
    return {"tersedia": sum(x["stok"] for x in listing if x["aktif"]), "terkunci": 0,
            "tersedia_nonaktif": 0, "aktif": aktif, "nama": None, "marketplace": mp,
            "shop_id": shop, "listing": listing}


def _g(tersedia):
    return {"dihitung": True, "tersedia": tersedia, "fisik": tersedia, "dipesan": 0}


GD = [{"warehouse_id": "W1", "quantity": 0}]


def test_hanya_sku_yang_dihitung_dikirim():
    kanal = {"tiktok": {"a": _k("tiktok", [_l("P1", "S1", 10, gudang=GD)]),
                        "b": _k("tiktok", [_l("P2", "S2", 10, gudang=GD)])}}
    per, lewat, info = susun_perubahan(kanal, {"a": _g(8)})
    assert [(p.seller_sku, p.dari, p.menjadi, p.gudang_id) for p in per] == [("a", 10, 8, "W1")]
    assert info["belum_dihitung"] == ["b"] and lewat == []


def test_listing_sama_dan_nonaktif_tidak_dikirim():
    kanal = {"shopee": {"a": _k("shopee", [_l("I1", "M1", 8)]),
                        "b": _k("shopee", [_l("I2", "M2", 3, aktif=False)])}}
    per, _, _ = susun_perubahan(kanal, {"a": _g(8), "b": _g(5)})
    assert per == []


def test_dilewati_dengan_alasan():
    kanal = {
        "tiktok": {"tanpa-gudang": _k("tiktok", [_l("P1", "S1", 4)]),
                   "dua-gudang": _k("tiktok", [_l("P2", "S2", 4, gudang=GD * 2)])},
        "shopee": {"terkunci": _k("shopee", [_l("I1", "M1", 10, terkunci=6)])},
    }
    gudang = {"tanpa-gudang": _g(9), "dua-gudang": _g(9), "terkunci": _g(5)}
    per, lewat, _ = susun_perubahan(kanal, gudang)
    assert per == []
    alasan = {d["seller_sku"]: d["alasan"] for d in lewat}
    assert "warehouse_id" in alasan["tanpa-gudang"]
    assert "2 gudang" in alasan["dua-gudang"]
    assert "terkunci promo (6)" in alasan["terkunci"]


def test_pilih_satu_sku_untuk_uji():
    kanal = {"lazada": {"a": _k("lazada", [_l("L1", "LS1", 1)]),
                        "b": _k("lazada", [_l("L2", "LS2", 1)])}}
    per, _, _ = susun_perubahan(kanal, {"a": _g(4), "b": _g(4)}, pilih={"b"})
    assert [p.seller_sku for p in per] == ["b"]


def test_payload_per_marketplace():
    kanal = {
        "tiktok": {"a": _k("tiktok", [_l("P1", "S1", 1, gudang=GD), _l("P1", "S9", 1, gudang=GD)])},
        "shopee": {"a": _k("shopee", [_l("777", "777", 1), _l("888", "55", 1)])},
        "lazada": {"a": _k("lazada", [_l("L1", "LS1", 1)])},
    }
    per, _, info = susun_perubahan(kanal, {"a": _g(6)})
    pg = {(p.marketplace, p.produk_id): p for p in kelompokkan(per)}
    assert payload(pg[("tiktok", "P1")]) == [
        {"id": "S1", "inventory": [{"warehouse_id": "W1", "quantity": 6}]},
        {"id": "S9", "inventory": [{"warehouse_id": "W1", "quantity": 6}]}]
    # Shopee: item tanpa varian (model_id disimpan = item_id) → model_id 0
    assert payload(pg[("shopee", "777")]) == [{"model_id": 0, "seller_stock": [{"stock": 6}]}]
    assert payload(pg[("shopee", "888")]) == [{"model_id": 55, "seller_stock": [{"stock": 6}]}]
    assert payload(pg[("lazada", None)]) == [{"sku_id": "LS1", "quantity": 6}]
    assert {g["kanal"] for g in info["ganda"]} == {"tiktok", "shopee"}


def test_lazada_dipecah_per_50():
    kanal = {"lazada": {f"s{i:03d}": _k("lazada", [_l(f"L{i}", f"LS{i}", 0)]) for i in range(120)}}
    per, _, _ = susun_perubahan(kanal, {f"s{i:03d}": _g(1) for i in range(120)})
    assert [len(pg.items) for pg in kelompokkan(per)] == [50, 50, 20]


def test_gagal_sebagian_shopee():
    kanal = {"shopee": {"a": _k("shopee", [_l("I1", "11", 1), _l("I1", "12", 1)])}}
    per, _, _ = susun_perubahan(kanal, {"a": _g(3)})
    pg = kelompokkan(per)[0]
    gagal = gagal_shopee(pg, {"response": {"failure_list": [
        {"model_id": 12, "failed_reason": "stock below reserved"}]}})
    assert gagal == {"12": "stock below reserved"}


def test_sidik_berubah_bila_angka_berubah():
    kanal = {"tiktok": {"a": _k("tiktok", [_l("P1", "S1", 10, gudang=GD)])}}
    a, _, _ = susun_perubahan(kanal, {"a": _g(8)})
    b, _, _ = susun_perubahan(kanal, {"a": _g(7)})
    assert sidik(a) != sidik(b) and sidik(a) == sidik(list(a))


def test_saklar_mati_dan_staging_menolak(monkeypatch):
    kanal = {"tiktok": {"a": _k("tiktok", [_l("P1", "S1", 10, gudang=GD)])}}
    per, _, _ = susun_perubahan(kanal, {"a": _g(8)})
    monkeypatch.setattr(settings, "STOK_KIRIM_AKTIF", False)
    with pytest.raises(KirimDitolak, match="STOK_KIRIM_AKTIF"):
        asyncio.run(stok_kirim.kirim(None, per, sumber="manual"))
    monkeypatch.setattr(settings, "STOK_KIRIM_AKTIF", True)
    monkeypatch.setattr(settings, "APP_ENV", "staging")
    with pytest.raises(KirimDitolak, match="staging"):
        asyncio.run(stok_kirim.kirim(None, per, sumber="manual"))


def _ringkas(**kw):
    return {"belum_dihitung": 0, "minus": 0, "beda_kanal": 0, "retur_menunggu": 0, "basi": 0, **kw}


def _kesiapan(ringkas, n=0, **kw):
    return stok_kirim.nilai_kesiapan(ringkas, n, **{"staging": False, "kirim_aktif": False,
                                     "cermin_otomatis": False, "sync_menit": 120, **kw})


def test_kesiapan_bersih_siap():
    assert _kesiapan(_ringkas())["siap"] is True


def test_kesiapan_belum_dihitung_dan_minus_memblokir_selisih_hanya_peringatan():
    assert _kesiapan(_ringkas(belum_dihitung=3))["siap"] is False
    assert _kesiapan(_ringkas(minus=1))["siap"] is False
    h = _kesiapan(_ringkas(beda_kanal=2))
    assert h["siap"] is True
    assert {c["kunci"]: c["status"] for c in h["periksa"]}["selisih"] == "peringatan"


def test_kesiapan_staging_memblokir_dan_kirim_pertama_besar_manual():
    assert _kesiapan(_ringkas(), staging=True)["siap"] is False
    assert _kesiapan(_ringkas(), n=stok_kirim.BATAS_OTOMATIS + 1)["kirim_pertama_manual"] is True
    j = _kesiapan(_ringkas(), cermin_otomatis=True, sync_menit=120)
    assert {c["kunci"]: c["status"] for c in j["periksa"]}["jendela"] == "peringatan"


def test_alasan_tahan_kirim_setelah_mutasi():
    from datetime import datetime, timedelta, timezone
    from services.stok_kirim import alasan_tahan
    now = datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc)
    segar = now - timedelta(minutes=5)
    assert alasan_tahan([], now, 60)
    assert alasan_tahan([("tiktok", "1", "success", segar)], now, 60) is None
    assert "error" in alasan_tahan([("tiktok", "1", "error", segar)], now, 60)
    assert "menit" in alasan_tahan([("shopee", "2", "success", now - timedelta(hours=3))], now, 60)
    assert alasan_tahan([("tiktok", "1", "success", segar), ("shopee", "2", "error", segar)], now, 60)
