"""
Regression tests untuk services/calculator.py — jantung perhitungan laba.

Mengunci correctness yang susah-payah dibetulkan (lihat PROJECT_STATE "Recent Work"):
  - order batal (settlement_status='dibatalkan') TIDAK dihitung ke laba
  - order belum settle ('belum_turun') TIDAK dihitung → masuk pending
  - handling_fee (biaya COD pembeli) TIDAK mengurangi laba seller
  - "harga bocor" (net kecil, settlement negatif) TETAP dihitung = kerugian nyata
  - total_fees disimpan NEGATIF; platform_discounts subsidi marketplace MASUK

Jalankan: cd backend && ./venv/bin/python -m pytest tests/ -q
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.calculator import calculate_profit, aggregate_profit  # noqa: E402


def make_row(**over) -> dict:
    row = {
        "order_id":           "ORD1",
        "order_item_key":     "ORD1-A",
        "seller_sku":         "Ixora-Brown-All Size",
        "product_name":       "Ixora",
        "variation":          "Brown",
        "marketplace":        "tiktok",
        "bulan":              "2026-06",
        "order_status":       "Selesai",
        "settlement_status":  "lunas",
        "quantity":           1,
        "net_sales":          100_000.0,
        "total_fees":         -16_000.0,
        "platform_discounts": 0.0,
        "handling_fee":       0.0,
        "settlement_amount":  84_000.0,
        "hpp_per_unit":       50_000.0,
    }
    row.update(over)
    return row


def df_of(*rows) -> pd.DataFrame:
    return pd.DataFrame(list(rows))


def test_lunas_selesai_dihitung():
    df = calculate_profit(df_of(make_row()))
    r = df.iloc[0]
    assert r["hpp_total"] == 50_000
    # laba_kotor = net + platform_discounts + total_fees(neg)
    assert r["laba_kotor"] == 84_000
    assert r["laba_bersih"] == 34_000
    assert r["margin_pct"] == 34.0


def test_order_batal_tidak_dihitung():
    df = calculate_profit(df_of(make_row(settlement_status="dibatalkan", settlement_amount=0)))
    assert pd.isna(df.iloc[0]["laba_bersih"])


def test_belum_turun_tidak_dihitung():
    df = calculate_profit(df_of(make_row(settlement_status="belum_turun", total_fees=0)))
    assert pd.isna(df.iloc[0]["laba_bersih"])


def test_status_bukan_selesai_tidak_dihitung():
    df = calculate_profit(df_of(make_row(order_status="Dikirim")))
    assert pd.isna(df.iloc[0]["laba_bersih"])


def test_net_sales_nol_di_skip():
    df = calculate_profit(df_of(make_row(net_sales=0.0)))
    assert pd.isna(df.iloc[0]["laba_bersih"])


def test_handling_fee_tidak_mengurangi_laba():
    """handling_fee = biaya COD pembeli, BUKAN biaya seller → laba tak berubah."""
    base = calculate_profit(df_of(make_row(handling_fee=0))).iloc[0]["laba_bersih"]
    withhf = calculate_profit(df_of(make_row(handling_fee=25_000))).iloc[0]["laba_bersih"]
    assert base == withhf == 34_000


def test_laba_kotor_dianchor_ke_settlement():
    """settlement_amount = uang yang benar-benar masuk rekening → itulah laba_kotor.

    Merakit ulang dari (net + platform_discounts + total_fees) MELESET: diuji atas
    92 baris lunas Sep 2026, rakitan itu melebihkan laba 6,4% karena tidak seluruh
    platform_discounts sampai ke seller. Settlement yang menang, bukan komponennya.
    """
    r = calculate_profit(df_of(make_row(settlement_amount=80_000))).iloc[0]
    assert r["laba_kotor"] == 80_000          # bukan 84.000 dari komponen
    assert r["laba_bersih"] == 30_000


def test_settlement_kosong_jatuh_ke_estimasi():
    """Celah data: baris lunas tanpa settlement tetap dihitung dari komponennya,
    daripada labanya jadi nol dan hilang dari laporan."""
    r = calculate_profit(df_of(make_row(settlement_amount=0,
                                        platform_discounts=5_000))).iloc[0]
    assert r["laba_kotor"] == 89_000          # 100.000 + 5.000 - 16.000


def test_total_fees_negatif_mengurangi_laba():
    no_fee = calculate_profit(
        df_of(make_row(settlement_amount=0, total_fees=0))).iloc[0]["laba_kotor"]
    fee = calculate_profit(
        df_of(make_row(settlement_amount=0, total_fees=-16_000))).iloc[0]["laba_kotor"]
    assert no_fee == 100_000
    assert fee == 84_000


def test_hpp_kosong_dianggap_nol():
    r = calculate_profit(df_of(make_row(hpp_per_unit=np.nan))).iloc[0]
    assert r["hpp_total"] == 0
    assert r["laba_bersih"] == 84_000


def test_qty_lebih_dari_satu():
    r = calculate_profit(df_of(make_row(quantity=3, hpp_per_unit=50_000))).iloc[0]
    assert r["hpp_total"] == 150_000


def test_harga_bocor_tetap_dihitung_sebagai_rugi():
    """net kecil (Smart Growth drop ke Rp 100) = kerugian NYATA, bukan artefak."""
    r = calculate_profit(df_of(make_row(
        net_sales=100.0, total_fees=-50.0, settlement_amount=-30.0, hpp_per_unit=50_000,
    ))).iloc[0]
    assert not pd.isna(r["laba_bersih"])     # TIDAK boleh di-skip
    assert r["laba_bersih"] < 0


def test_margin_di_clip_supaya_tak_overflow():
    r = calculate_profit(df_of(make_row(
        net_sales=1.0, total_fees=0.0, hpp_per_unit=0,
    ))).iloc[0]
    assert r["margin_pct"] <= 99_999.99


def test_aggregate_pisahkan_settled_dan_pending():
    df = calculate_profit(df_of(
        make_row(order_id="A", order_item_key="A-1"),
        make_row(order_id="B", order_item_key="B-1", settlement_status="belum_turun", total_fees=0),
        make_row(order_id="C", order_item_key="C-1", order_status="Dibatalkan", settlement_status="dibatalkan"),
    ))
    agg = aggregate_profit(df)
    assert len(agg) == 1
    r = agg.iloc[0]
    assert r["jumlah_order"] == 1
    assert r["jumlah_pending"] == 1
    assert r["laba_bersih"] == 34_000


def test_aggregate_jumlahkan_sku_sama():
    df = calculate_profit(df_of(
        make_row(order_id="A", order_item_key="A-1"),
        make_row(order_id="B", order_item_key="B-1"),
    ))
    agg = aggregate_profit(df)
    assert len(agg) == 1
    r = agg.iloc[0]
    assert r["jumlah_order"] == 2
    assert r["net_sales"] == 200_000
    assert r["laba_bersih"] == 68_000


def test_aggregate_kosong_kalau_tak_ada_settled():
    df = calculate_profit(df_of(make_row(settlement_status="belum_turun", total_fees=0)))
    agg = aggregate_profit(df)
    assert agg.empty


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
