"""
Regression tests untuk services/joiner.py — join pesanan+income & alokasi fee.

Mengunci correctness yang gampang rusak diam-diam:
  - alokasi proporsional (bobot by net_sales) untuk order multi-item (split)
  - refund row (settlement_amount<0) di income TIDAK ikut di-join ke pesanan
  - order batal → settlement_status='dibatalkan' walau settled_time terisi
  - duplikat baris income positif per order_id → keep last (safety net)
  - join_with_hpp: lookup by (seller_sku, paid_date), SKU tanpa HPP → hpp_tersedia=False

Jalankan: cd backend && python -m pytest tests/test_joiner.py -v
"""
import sys
from pathlib import Path
from datetime import date

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.joiner import join_orders_income, join_with_hpp  # noqa: E402
from services.parsers.base_parser import ParsedOrders, ParsedIncome  # noqa: E402


def orders_of(*rows) -> ParsedOrders:
    return ParsedOrders(df=pd.DataFrame(list(rows)))


def income_of(*rows) -> ParsedIncome:
    return ParsedIncome(df=pd.DataFrame(list(rows)))


def order_row(**over) -> dict:
    row = {
        "order_id":     "ORD1",
        "seller_sku":   "Ixora-Brown-All Size",
        "variation":    "Brown",
        "quantity":     1,
        "net_sales":    100_000.0,
        "handling_fee": 0.0,
        "order_status": "Selesai",
        "paid_time":    pd.Timestamp("2026-06-01"),
        "bulan":        "2026-06",
        "marketplace":  "tiktok",
    }
    row.update(over)
    return row


def income_row(**over) -> dict:
    row = {
        "order_id":           "ORD1",
        "total_fees":         -16_000.0,
        "platform_discounts": 0.0,
        "settlement_amount":  84_000.0,
        "settled_time":       pd.Timestamp("2026-06-02"),
    }
    row.update(over)
    return row


def test_alokasi_proporsional_dua_item():
    """1 order 2 item (net 300rb + 100rb) → fee dibagi bobot 75%/25%."""
    orders = orders_of(
        order_row(order_id="ORD1", seller_sku="A", net_sales=300_000.0),
        order_row(order_id="ORD1", seller_sku="B", net_sales=100_000.0),
    )
    income = income_of(income_row(order_id="ORD1", total_fees=-40_000.0, settlement_amount=360_000.0))

    df = join_orders_income(orders, income)

    row_a = df[df["seller_sku"] == "A"].iloc[0]
    row_b = df[df["seller_sku"] == "B"].iloc[0]
    assert row_a["total_fees"] == -30_000.0
    assert row_b["total_fees"] == -10_000.0
    assert row_a["settlement_amount"] == 270_000.0
    assert row_b["settlement_amount"] == 90_000.0


def test_alokasi_proporsional_total_sesuai_order():
    orders = orders_of(
        order_row(order_id="ORD1", seller_sku="A", net_sales=333_333.0),
        order_row(order_id="ORD1", seller_sku="B", net_sales=222_222.0),
        order_row(order_id="ORD1", seller_sku="C", net_sales=111_111.0),
    )
    income = income_of(income_row(order_id="ORD1", total_fees=-99_999.0))

    df = join_orders_income(orders, income)
    assert round(df["total_fees"].sum(), 2) == -99_999.0


def test_refund_row_tidak_ikut_join():
    """Baris income settlement<0 (refund) sudah ditangani parse_returns,
    tidak boleh ikut jadi baris settlement order di clean_sales."""
    orders = orders_of(order_row(order_id="ORD1", net_sales=100_000.0))
    income = income_of(
        income_row(order_id="ORD1", settlement_amount=-84_000.0, total_fees=0.0),
        income_row(order_id="ORD1", settlement_amount=84_000.0, total_fees=-16_000.0),
    )

    df = join_orders_income(orders, income)
    assert len(df) == 1
    assert df.iloc[0]["settlement_amount"] == 84_000.0


def test_order_batal_settlement_status_dibatalkan():
    orders = orders_of(order_row(order_id="ORD1", order_status="Dibatalkan"))
    income = income_of(income_row(order_id="ORD1", settlement_amount=0.0))

    df = join_orders_income(orders, income)
    assert df.iloc[0]["settlement_status"] == "dibatalkan"


def test_order_belum_settle_status_belum_turun():
    orders = orders_of(order_row(order_id="ORD1"))
    income = income_of(income_row(order_id="ORD-LAIN"))

    df = join_orders_income(orders, income)
    assert df.iloc[0]["settlement_status"] == "belum_turun"


def test_order_lunas_status_lunas():
    orders = orders_of(order_row(order_id="ORD1"))
    income = income_of(income_row(order_id="ORD1"))

    df = join_orders_income(orders, income)
    assert df.iloc[0]["settlement_status"] == "lunas"


def test_duplikat_income_positif_keep_last():
    orders = orders_of(order_row(order_id="ORD1", net_sales=100_000.0))
    income = income_of(
        income_row(order_id="ORD1", settlement_amount=50_000.0, total_fees=-5_000.0),
        income_row(order_id="ORD1", settlement_amount=84_000.0, total_fees=-16_000.0),
    )

    df = join_orders_income(orders, income)
    assert len(df) == 1
    assert df.iloc[0]["settlement_amount"] == 84_000.0


def test_join_with_hpp_match():
    df = pd.DataFrame([{
        "seller_sku": "Ixora-Brown-All Size",
        "paid_time": pd.Timestamp("2026-06-15"),
    }])
    hpp_map = {("Ixora-Brown-All Size", date(2026, 6, 15)): 85_000.0}

    result = join_with_hpp(df, hpp_map)
    assert result.iloc[0]["hpp_per_unit"] == 85_000.0
    assert result.iloc[0]["hpp_tersedia"] == True  # noqa: E712


def test_join_with_hpp_sku_tanpa_record():
    df = pd.DataFrame([{
        "seller_sku": "SKU-Tidak-Ada",
        "paid_time": pd.Timestamp("2026-06-15"),
    }])
    hpp_map = {("Ixora-Brown-All Size", date(2026, 6, 15)): 85_000.0}

    result = join_with_hpp(df, hpp_map)
    assert pd.isna(result.iloc[0]["hpp_per_unit"])
    assert result.iloc[0]["hpp_tersedia"] == False  # noqa: E712


def test_join_with_hpp_paid_time_kosong():
    df = pd.DataFrame([{
        "seller_sku": "Ixora-Brown-All Size",
        "paid_time": pd.NaT,
    }])
    hpp_map = {("Ixora-Brown-All Size", date(2026, 6, 15)): 85_000.0}

    result = join_with_hpp(df, hpp_map)
    assert pd.isna(result.iloc[0]["hpp_per_unit"])
    assert result.iloc[0]["hpp_tersedia"] == False  # noqa: E712


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
