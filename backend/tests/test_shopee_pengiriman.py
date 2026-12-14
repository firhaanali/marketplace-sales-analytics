"""
Field pengiriman Shopee (kurir, waktu pickup, alasan batal) diminta bersama
field dasar order detail. Belum diverifikasi ke API sungguhan, jadi yang
dikunci di sini adalah jaminan bahwa penolakan Shopee atas field itu TIDAK
menghilangkan pesanan: batch diulang dengan field dasar saja.
"""
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

import services.shopee_client as sc  # noqa: E402
from services.shopee_client import ShopeeClient  # noqa: E402

ORDER = {
    "order_sn": "SN1", "order_status": "SHIPPED", "create_time": 1, "update_time": 2,
    "item_list": [{"item_id": 1, "model_id": 2, "model_sku": "freesia-merah",
                   "model_quantity_purchased": 1, "model_original_price": 100}],
    "recipient_address": {"name": "Ani"},
    "shipping_carrier": "SPX Express", "pickup_done_time": 1760000000,
}


def _klien(get):
    c = object.__new__(ShopeeClient)
    c._get = get
    return c


def test_field_pengiriman_terbaca(monkeypatch):
    monkeypatch.setattr(sc, "_REQUEST_DELAY_S", 0)
    dipanggil = []

    async def get(path, extra):
        dipanggil.append(extra["response_optional_fields"])
        return {"response": {"order_list": [ORDER]}}

    hasil = asyncio.run(_klien(get).get_order_details(["SN1"]))
    assert "shipping_carrier" in dipanggil[0]
    assert hasil[0].shipping_carrier == "SPX Express"
    assert hasil[0].pickup_done_time == 1760000000


def test_field_ditolak_pesanan_tetap_ada(monkeypatch):
    monkeypatch.setattr(sc, "_REQUEST_DELAY_S", 0)
    dipanggil = []

    async def get(path, extra):
        f = extra["response_optional_fields"]
        dipanggil.append(f)
        if "shipping_carrier" in f:
            raise RuntimeError("Shopee API error: error_param")
        dasar = {k: v for k, v in ORDER.items()
                 if k not in ("shipping_carrier", "pickup_done_time")}
        return {"response": {"order_list": [
            {**dasar, "order_sn": sn} for sn in extra["order_sn_list"].split(",")]}}

    sns = [f"SN{i}" for i in range(60)]
    hasil = asyncio.run(_klien(get).get_order_details(sns))
    assert [h.order_sn for h in hasil] == sns
    assert hasil[0].shipping_carrier == ""
    # batch kedua langsung memakai field dasar, tidak mencoba ulang yang ditolak
    assert sum("shipping_carrier" in f for f in dipanggil) == 1


def test_satu_pesanan_hilang_tidak_menggagalkan_batch(monkeypatch):
    """Shopee 2026-01: error_not_found for one old order failed the whole batch, and with it the month."""
    monkeypatch.setattr(sc, "_REQUEST_DELAY_S", 0)
    dipanggil = []

    async def get(path, extra):
        sns = extra["order_sn_list"].split(",")
        dipanggil.append(sns)
        if "HILANG" in sns:
            raise RuntimeError(f"Shopee API error [{path}]: error_not_found — order not found")
        return {"response": {"order_list": [{**ORDER, "order_sn": sn} for sn in sns]}}

    hasil = asyncio.run(_klien(get).get_order_details(["SN1", "HILANG", "SN2"]))
    assert [o.order_sn for o in hasil] == ["SN1", "SN2"]
    assert dipanggil[0] == ["SN1", "HILANG", "SN2"] and ["HILANG"] in dipanggil


def test_galat_lain_tetap_dilaporkan(monkeypatch):
    monkeypatch.setattr(sc, "_REQUEST_DELAY_S", 0)

    async def get(path, extra):
        raise RuntimeError(f"Shopee API error [{path}]: error_auth — invalid token")

    try:
        asyncio.run(_klien(get).get_order_details(["SN1"]))
    except RuntimeError as e:
        assert "error_auth" in str(e)
    else:
        raise AssertionError("error_auth must not be swallowed")
