"""
Test join_orders_income memakai keluaran PARSER asli (D5 butir 5).

Berbeda dari test_joiner.py (DataFrame tulis tangan): di sini fixture xlsx
sintetis → TikTokParser → joiner, supaya kontrak kolom parser↔joiner terkunci.
Temuan U14 (handoff/audit-menyeluruh.md) ditandai xfail.
"""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.joiner import join_orders_income  # noqa: E402
from services.parsers.tiktok_parser import TikTokParser  # noqa: E402


def _order(sku, subtotal, order_id="ORD1") -> dict:
    return {
        "Order ID": order_id, "Order Status": "Completed", "Seller SKU": sku,
        "Quantity": "1", "SKU Subtotal After Discount": str(subtotal),
        "Paid Time": "02/06/2026 10:00:00", "Created Time": "02/06/2026 09:55:00",
    }


def _income(order_id="ORD1", settlement=360000, fees=-40000, **over) -> dict:
    row = {
        "Order/adjustment ID": order_id, "Type": "Order",
        "Order settled time": "2026-06-05 12:00:00",
        "Total settlement amount": settlement, "Total Revenue": settlement - fees,
        "Total Fees": fees,
        "Platform commission fee": fees, "Affiliate Commission": 0, "Platform discounts": 0,
    }
    row.update(over)
    return row


def _parse(tmp_path, orders, income):
    po = tmp_path / "o.xlsx"
    pd.DataFrame(orders).to_excel(po, index=False)
    pi = tmp_path / "i.xlsx"
    with pd.ExcelWriter(pi) as w:
        pd.DataFrame(income).to_excel(w, sheet_name="Order details", index=False)
    parser = TikTokParser()
    return parser.parse_orders(po), parser.parse_income(pi)


def test_dua_item_satu_pesanan_alokasi_proporsional(tmp_path):
    orders, income = _parse(
        tmp_path,
        [_order("A", 300000), _order("B", 100000)],
        [_income(settlement=360000, fees=-40000)],
    )
    df = join_orders_income(orders, income).set_index("seller_sku")
    assert df.loc["A", "total_fees"] == -30000.0
    assert df.loc["B", "total_fees"] == -10000.0
    assert df.loc["A", "settlement_amount"] == 270000.0
    assert df.loc["B", "settlement_amount"] == 90000.0
    assert (df["total_fees"] < 0).all()
    assert round(df["total_fees"].sum(), 2) == -40000.0
    assert (df["settlement_status"] == "lunas").all()


def test_baris_refund_negatif_dibuang(tmp_path):
    orders, income = _parse(
        tmp_path,
        [_order("A", 100000)],
        [
            _income(settlement=-84000, fees=0),
            _income(settlement=84000, fees=-16000),
        ],
    )
    df = join_orders_income(orders, income)
    assert len(df) == 1
    assert df.iloc[0]["settlement_amount"] == 84000.0
    assert df.iloc[0]["total_fees"] == -16000.0


def test_pesanan_tanpa_income_belum_turun(tmp_path):
    orders, income = _parse(
        tmp_path, [_order("A", 100000, order_id="ORD1")],
        [_income(order_id="LAIN", settlement=1, fees=0)],
    )
    df = join_orders_income(orders, income)
    assert df.iloc[0]["settlement_status"] == "belum_turun"
    assert df.iloc[0]["total_fees"] == 0.0


@pytest.mark.xfail(reason="U14a: tidak terjadi di 36 berkas income nyata (cek 2026-11-16); "
                          "perilaku 'baris terakhir' dipertahankan sampai ada contoh nyata.", strict=True)
def test_dua_baris_income_positif_dijumlah(tmp_path):
    orders, income = _parse(
        tmp_path, [_order("A", 100000)],
        [_income(settlement=50000, fees=-5000), _income(settlement=84000, fees=-16000)],
    )
    df = join_orders_income(orders, income)
    assert df.iloc[0]["settlement_amount"] == 134000.0
    assert df.iloc[0]["total_fees"] == -21000.0


def test_pesanan_omzet_nol_biaya_tidak_hilang(tmp_path):
    orders, income = _parse(
        tmp_path,
        [_order("A", 0), _order("B", 0)],
        [_income(settlement=1, fees=-20000)],
    )
    df = join_orders_income(orders, income)
    assert round(df["total_fees"].sum(), 2) == -20000.0
