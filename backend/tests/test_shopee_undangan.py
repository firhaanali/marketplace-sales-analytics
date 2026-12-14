import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.shopee_undangan import isi_campaign, pilih_produk, saring  # noqa: E402


def test_pilih_produk_komisi_10_15_dan_margin():
    produk = [
        {"item_id": 1, "item_name": "Aster", "display_price": "109900", "stock": 50, "sales": 9},
        {"item_id": 2, "item_name": "Tipis", "display_price": "100000", "stock": 50, "sales": 1},
        {"item_id": 3, "item_name": "Stok habis", "display_price": "200000", "stock": 0, "sales": 0},
    ]
    hasil = pilih_produk(produk, {1: 53000, 2: 70000, 3: 90000}, 0.22)
    p1 = next(p for p in hasil if p["item_id"] == 1)
    assert p1["layak"] and 10 <= p1["komisi_pct"] <= 15
    assert not next(p for p in hasil if p["item_id"] == 2)["layak"]
    assert not next(p for p in hasil if p["item_id"] == 3)["layak"]
    assert hasil[0]["item_id"] == 1


def test_isi_campaign_bentuk_body():
    produk = [{"item_id": 1, "komisi_pct": 15.0, "layak": True}, {"item_id": 2, "komisi_pct": None, "layak": False}]
    b = isi_campaign([111, 222], produk, 1_800_000_000)
    assert b["item_list"] == [{"item_id": 1, "rate": 15}]
    assert b["affiliate_list"] == [{"affiliate_id": 111}, {"affiliate_id": 222}]
    assert b["period_start_time"] > 1_800_000_000 and b["is_set_budget"] is False
    assert isi_campaign([], produk, 1) is None


def test_saring_kirim_hanya_pilihan_user():
    r = {"kreator": [{"id": 1}, {"id": 2}],
         "produk": [{"item_id": 10, "layak": True, "komisi_pct": 15}, {"item_id": 11, "layak": False, "komisi_pct": None}]}
    k, p, berubah = saring(r, [2], [10])
    assert k == [2] and [x["item_id"] for x in p] == [10] and not berubah
    _, _, berubah = saring(r, [3], [10, 11])
    assert len(berubah) == 2


def test_pilih_produk_harga_nyata_wajib_bila_diberikan():
    produk = [
        {"item_id": 1, "item_name": "Ixora", "display_price": "219900", "stock": 50, "sales": 9},
        {"item_id": 2, "item_name": "Yarrow", "display_price": "550000", "stock": 50, "sales": 9},
    ]
    hasil = pilih_produk(produk, {1: 93000, 2: 140000}, 0.18, nyata={1: 219900})
    assert next(p for p in hasil if p["item_id"] == 1)["layak"]
    refi = next(p for p in hasil if p["item_id"] == 2)
    assert not refi["layak"] and refi["harga"] is None and refi["harga_etalase"] == 550000


def test_kirim_harian_lewati_bila_kampanye_hari_ini_ada(monkeypatch):
    import asyncio
    import time
    from datetime import date
    from services import shopee_undangan as su

    class K:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

    async def klien(db): return K()
    async def sudah(client):
        return set(), [{"campaign_name": f"{su.NAMA_AWALAN} {date.fromtimestamp(int(time.time())).isoformat()}"}]
    monkeypatch.setattr(su, "_klien", klien)
    monkeypatch.setattr(su, "_sudah_diundang", sudah)
    assert asyncio.run(su.kirim_harian(None))["status"] == "sudah_hari_ini"


def test_alasan_gagal_dan_rentang_terbuka():
    """27 Nov–13 Dec 2026: every daily invite failed (10% offer = the open campaign rate) and only Telegram knew."""
    from services.shopee_affiliate import _rentang
    from services.shopee_undangan import teks_gagal
    galat = "Shopee API error [/api/v2/ams/create_new_targeted_campaign]: error_business — The minimum commission rate limit was not passed."
    teks = teks_gagal({"galat": galat, "dikirim": {"item_list": [{"rate": 10}, {"rate": 10}]}})
    assert "(10%)" in teks and "di atas komisi terbuka" in teks
    assert "Balasan Shopee: something else." in teks_gagal({"galat": "Shopee API error [/x]: error_param — something else"})
    assert _rentang([50000, -1]) == [50000.0] and _rentang([1e10, 0]) == [1e10]
    assert _rentang([200, 500]) == [200.0, 500.0] and _rentang(None) is None


def test_tawaran_di_atas_komisi_terbuka():
    """Shopee refuses a targeted rate that is not above the open-campaign rate (10% = 10% failed 95 times)."""
    produk = [{"item_id": 1, "item_name": "Ixora", "display_price": 219900, "stock": 54, "sales": 9},
              {"item_id": 2, "item_name": "Mahal", "display_price": 219900, "stock": 54, "sales": 1}]
    hasil = {p["item_id"]: p for p in pilih_produk(produk, {1: 93000, 2: 93000}, 0.18, terbuka={1: 10, 2: 15})}
    assert hasil[1]["komisi_pct"] == 11 and hasil[1]["layak"]
    assert hasil[2]["komisi_pct"] is None and not hasil[2]["layak"]       # open rate already at the 15% cap
    tanpa = {p["item_id"]: p["komisi_pct"] for p in pilih_produk(produk, {1: 93000, 2: 93000}, 0.18)}
    assert tanpa[1] == 10                                                  # not in the open campaign: scheme rate
