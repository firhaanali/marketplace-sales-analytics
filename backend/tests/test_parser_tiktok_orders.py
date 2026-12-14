"""
Test TikTok parse_orders dengan fixture sintetis (D5 butir 1).

Nama kolom diambil dari TikTokParser.REQUIRED_ORDER_COLS dan parse_orders
(services/parsers/tiktok_parser.py). Semua nilai buatan — BUKAN data asli.
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.parsers.tiktok_parser import TikTokParser  # noqa: E402


def _order(**over) -> dict:
    row = {
        "Order ID": "500000000000000002",
        "Order Status": "Completed",
        "Seller SKU": "Ixora-Brown-All Size",
        "SKU ID": "1000000000000000003",
        "Product ID": "1000000000000000004",
        "Variation": "Brown, All Size",
        "Product Name": "Ixora Gamis",
        "Quantity": "1",
        "SKU Subtotal After Discount": "100000",
        "Handling Fee": "0",
        "Paid Time": "02/06/2026 10:15:00",
        "Created Time": "02/06/2026 10:10:00",
    }
    row.update(over)
    return row


def _xlsx(tmp_path, rows) -> Path:
    p = tmp_path / "pesanan.xlsx"
    pd.DataFrame(rows).to_excel(p, index=False)
    return p


def test_kolom_wajib_dan_tipe_dasar(tmp_path):
    p = _xlsx(tmp_path, [_order()])
    res = TikTokParser().parse_orders(p)
    df = res.df
    for col in ["order_id", "seller_sku", "variation", "product_name", "quantity",
                "net_sales", "handling_fee", "order_status", "paid_time", "bulan",
                "marketplace"]:
        assert col in df.columns, col
    r = df.iloc[0]
    assert r["order_id"] == "500000000000000002"      # ID panjang tidak jadi float
    assert r["order_status"] == "completed"
    assert r["quantity"] == 1
    assert r["net_sales"] == 100000.0
    assert r["marketplace"] == "tiktok"


def test_validate_order_file_kolom_lengkap_dan_kurang(tmp_path):
    ok = _xlsx(tmp_path, [_order()])
    assert TikTokParser().validate_order_file(ok) == []

    bad = tmp_path / "kurang.xlsx"
    pd.DataFrame([{"Order ID": "1", "Quantity": "1"}]).to_excel(bad, index=False)
    errs = TikTokParser().validate_order_file(bad)
    assert errs and "Kolom tidak ditemukan" in errs[0]


def test_bulan_dari_paid_time(tmp_path):
    p = _xlsx(tmp_path, [_order(**{
        "Paid Time": "05/07/2026 08:00:00",
        "Created Time": "30/06/2026 23:59:00",
    })])
    r = TikTokParser().parse_orders(p).df.iloc[0]
    assert r["bulan"] == "2026-07"


def test_bulan_fallback_created_time_bila_paid_kosong(tmp_path):
    p = _xlsx(tmp_path, [_order(**{"Paid Time": "", "Created Time": "15/08/2026 09:00:00"})])
    r = TikTokParser().parse_orders(p).df.iloc[0]
    assert pd.isna(r["paid_time"])
    assert r["bulan"] == "2026-08"


def test_tanggal_iso_tidak_tertukar_hari_bulan(tmp_path):
    p = _xlsx(tmp_path, [_order(**{"Paid Time": "2026-03-04 10:00:00"})])
    r = TikTokParser().parse_orders(p).df.iloc[0]
    assert r["bulan"] == "2026-03"


def test_sku_kosong_cadangan_variation(tmp_path):
    p = _xlsx(tmp_path, [_order(**{"Seller SKU": "", "Variation": "Merah, XL"})])
    r = TikTokParser().parse_orders(p).df.iloc[0]
    assert r["seller_sku"] == "Merah, XL"


def test_sku_kosong_variation_kosong_cadangan_sku_id(tmp_path):
    p = _xlsx(tmp_path, [_order(**{"Seller SKU": "", "Variation": ""})])
    r = TikTokParser().parse_orders(p).df.iloc[0]
    assert r["seller_sku"] == "1000000000000000003"


def test_sku_kosong_semua_cadangan_unknown(tmp_path):
    p = _xlsx(tmp_path, [_order(**{"Seller SKU": "", "Variation": "", "SKU ID": ""})])
    r = TikTokParser().parse_orders(p).df.iloc[0]
    assert r["seller_sku"] == "UNKNOWN__500000000000000002"


def test_kunci_ganda_diberi_akhiran(tmp_path):
    p = _xlsx(tmp_path, [
        _order(**{"SKU Subtotal After Discount": "100000"}),
        _order(**{"SKU Subtotal After Discount": "50000"}),
        _order(**{"Order ID": "500000000000000005"}),
    ])
    df = TikTokParser().parse_orders(p).df
    keys = df["order_item_key"].tolist()
    assert len(set(keys)) == 3
    assert keys[0].endswith("__1") and keys[1].endswith("__2")
    assert keys[2] == "500000000000000005__Ixora-Brown-All Size"


def test_angka_dengan_pemisah_ribuan_koma(tmp_path):
    p = _xlsx(tmp_path, [_order(**{"SKU Subtotal After Discount": "1,250,000", "Quantity": "3"})])
    r = TikTokParser().parse_orders(p).df.iloc[0]
    assert r["net_sales"] == 1250000.0
    assert r["quantity"] == 3
