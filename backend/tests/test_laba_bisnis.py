"""Mengunci rumus laba bisnis (CLAUDE.md → Profit Calculation Logic)."""
from services.laba_bisnis import fee_cost, hitung_laba_bisnis, margin_pct

BASE = dict(
    total_laba_bersih=10_000_000,
    total_gmv_ads=1_000_000,
    total_kerugian_retur=500_000,
    total_expense=2_000_000,
    fake_order_fee_cost=300_000,
)


def test_fee_cost_dari_total_fees_negatif():
    assert fee_cost(-12_500) == 12_500


def test_fee_cost_nol_bila_belum_settle_atau_positif():
    assert fee_cost(0) == 0
    assert fee_cost(None) == 0
    assert fee_cost(5_000) == 0


def test_laba_bisnis_tanpa_fake_tidak_memotong_fee_fake():
    assert hitung_laba_bisnis(**BASE, include_fake=False) == 6_500_000


def test_laba_bisnis_dengan_fake_hanya_fee_yang_dipotong():
    assert hitung_laba_bisnis(**BASE, include_fake=True) == 6_200_000


def test_margin_nol_bila_tanpa_omzet():
    assert margin_pct(1_000, 0) == 0


def test_margin_dibulatkan_dua_desimal():
    assert margin_pct(6_500_000, 31_000_000) == 20.97
