"""
Test TikTok parse_returns & parse_ads_cost (D5 butir 3).

Format Inggris: harus lulus. Format Indonesia (sejak ~Apr 2026): temuan U5 di
handoff/audit-menyeluruh.md — kedua pembaca hanya mengenal sheet
"Order details" / tipe "Order", diperbaiki di K9 (`TikTokParser._muat_detail`).
Nilai sintetis, kolom dari tiktok_parser.py.
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.parsers.tiktok_parser import TikTokParser  # noqa: E402


def _write(tmp_path, sheet, rows) -> Path:
    p = tmp_path / "income.xlsx"
    with pd.ExcelWriter(p) as w:
        pd.DataFrame(rows).to_excel(w, sheet_name=sheet, index=False)
    return p


def _en(**over) -> dict:
    row = {
        "Order/adjustment ID": "ORD-A",
        "Type": "Order",
        "Order settled time": "2026-06-10 10:00:00",
        "Total settlement amount": 80000,
        "Total Revenue": 100000,
        "Total Fees": -20000,
        "Refund subtotal after seller discounts": 0,
        "Customer refund": 0,
        "Refund of platform discounts": 0,
    }
    row.update(over)
    return row


def _idf(**over) -> dict:
    row = {
        "ID Pesanan/Penyesuaian": "ORD-A",
        "Jenis transaksi": "Pesanan",
        "Waktu pembayaran pesanan": "2026-06-10 10:00:00",
        "Jumlah penyelesaian pembayaran": 80000,
        "Total Pendapatan": 100000,
        "Total Biaya": -20000,
    }
    row.update(over)
    return row


def test_returns_en_full_return(tmp_path):
    p = _write(tmp_path, "Order details", [
        _en(),
        _en(**{"Order/adjustment ID": "ORD-R", "Total settlement amount": -30000,
               "Total Fees": -5000, "Refund subtotal after seller discounts": -100000}),
    ])
    res = TikTokParser().parse_returns(p)
    assert len(res) == 1
    r = res[0]
    assert r.order_id == "ORD-R"
    assert r.tipe_retur == "full_return"
    assert r.bulan == "2026-06"
    assert r.kerugian_total == 30000.0
    assert r.kerugian_komisi == 5000.0
    assert r.settlement_retur == -30000.0


def test_returns_en_partial_return(tmp_path):
    p = _write(tmp_path, "Order details", [
        _en(**{"Order/adjustment ID": "ORD-P", "Total settlement amount": 0,
               "Total Fees": -2000, "Refund subtotal after seller discounts": -15000}),
    ])
    res = TikTokParser().parse_returns(p)
    assert len(res) == 1
    assert res[0].tipe_retur == "partial_return"
    assert res[0].kerugian_total == 15000.0
    assert res[0].kerugian_komisi == 0.0


def test_returns_en_tanpa_retur(tmp_path):
    p = _write(tmp_path, "Order details", [_en()])
    assert TikTokParser().parse_returns(p) == []


def test_ads_cost_en_dikelompokkan_per_bulan(tmp_path):
    p = _write(tmp_path, "Order details", [
        _en(**{"Order/adjustment ID": "ADS1", "Type": "GMV Payment for TikTok Ads",
               "Total settlement amount": -10000, "Order settled time": "2026-06-03 00:00:00"}),
        _en(**{"Order/adjustment ID": "ADS2", "Type": "GMV Payment for TikTok Ads",
               "Total settlement amount": -5000, "Order settled time": "2026-06-20 00:00:00"}),
        _en(**{"Order/adjustment ID": "ADS3", "Type": "GMV Payment for TikTok Ads",
               "Total settlement amount": -7000, "Order settled time": "2026-07-01 00:00:00"}),
        _en(),
    ])
    res = {a.bulan: a for a in TikTokParser().parse_ads_cost(p)}
    assert set(res) == {"2026-06", "2026-07"}
    assert res["2026-06"].jumlah == 2
    assert res["2026-06"].total_amount == -15000.0
    assert res["2026-07"].total_amount == -7000.0
    assert res["2026-06"].tipe == "gmv_ads"


def test_ads_cost_en_tanpa_iklan(tmp_path):
    p = _write(tmp_path, "Order details", [_en()])
    assert TikTokParser().parse_ads_cost(p) == []


def test_returns_format_indonesia(tmp_path):
    p = _write(tmp_path, "Detail pesanan", [
        _idf(),
        _idf(**{"ID Pesanan/Penyesuaian": "ORD-R", "Jumlah penyelesaian pembayaran": -30000,
                "Total Biaya": -5000}),
    ])
    res = TikTokParser().parse_returns(p)
    assert [r.order_id for r in res] == ["ORD-R"]
    assert res[0].tipe_retur == "full_return"
    assert res[0].kerugian_total == 30000.0


def test_ads_cost_format_indonesia(tmp_path):
    p = _write(tmp_path, "Detail pesanan", [
        _idf(**{"ID Pesanan/Penyesuaian": "ADS1",
                "Jenis transaksi": "GMV Payment for TikTok Ads",
                "Jumlah penyelesaian pembayaran": -10000}),
    ])
    res = TikTokParser().parse_ads_cost(p)
    assert len(res) == 1
    assert res[0].total_amount == -10000.0
