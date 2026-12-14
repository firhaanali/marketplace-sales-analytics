"""
Test TikTok parse_income format Inggris DAN Indonesia (D5 butir 2).

Kolom dari TikTokParser.REQUIRED_INCOME_COLS / INCOME_COL_RENAME_ID.
Nilai sintetis. Aturan CLAUDE.md: biaya tetap NEGATIF di parser.
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.parsers.tiktok_parser import TikTokParser  # noqa: E402


def _en_row(**over) -> dict:
    row = {
        "Order/adjustment ID": "500000000000000002",
        "Type": "Order",
        "Order created time": "2026-06-01 10:00:00",
        "Order settled time": "2026-06-05 12:00:00",
        "Total settlement amount": 84000,
        "Total Revenue": 100000,
        "Total Fees": -16000,
        "Platform commission fee": -5000,
        "Dynamic commission": -1000,
        "Bonus cashback service fee": -2000,
        "Order processing fee": -1500,
        "Affiliate Commission": -3000,
        "Affiliate Shop Ads commission": -500,
        "Platform discounts": 4000,
    }
    row.update(over)
    return row


def _id_row(**over) -> dict:
    row = {
        "ID Pesanan/Penyesuaian": "500000000000000002",
        "Jenis transaksi": "Pesanan",
        "Waktu pemesanan": "2026-06-01 10:00:00",
        "Waktu pembayaran pesanan": "2026-06-05 12:00:00",
        "Jumlah penyelesaian pembayaran": 84000,
        "Total Pendapatan": 100000,
        "Total Biaya": -16000,
        "Biaya komisi platform": -5000,
        "Komisi dinamis": -1000,
        "Biaya layanan cashback bonus": -2000,
        "Biaya pemrosesan pesanan": -1500,
        "Komisi Afiliasi": -3000,
        "Komisi mitra afiliasi": -700,
        "Komisi Iklan Toko afiliasi": -500,
        "Komisi iklan toko Mitra Afiliasi": -300,
        "Diskon platform": 4000,
    }
    row.update(over)
    return row


def _write(tmp_path, sheet, rows) -> Path:
    p = tmp_path / "income.xlsx"
    with pd.ExcelWriter(p) as w:
        pd.DataFrame(rows).to_excel(w, sheet_name=sheet, index=False)
    return p


def test_en_biaya_tetap_negatif_dan_komponen(tmp_path):
    p = _write(tmp_path, "Order details", [_en_row()])
    df = TikTokParser().parse_income(p).df
    r = df.iloc[0]
    assert r["order_id"] == "500000000000000002"
    assert r["total_fees"] == -16000.0
    assert r["settlement_amount"] == 84000.0
    assert r["fee_platform"] == -5000.0
    assert r["fee_dynamic"] == -1000.0
    assert r["fee_cashback"] == -2000.0
    assert r["fee_opf"] == -1500.0
    assert r["platform_commission"] == -9500.0
    assert r["platform_commission"] < 0
    assert r["marketplace"] == "tiktok"


def test_en_affiliate_komisi_dijumlah_biasa_dan_iklan_toko(tmp_path):
    p = _write(tmp_path, "Order details", [_en_row()])
    r = TikTokParser().parse_income(p).df.iloc[0]
    assert r["affiliate_commission"] == -3500.0


def test_en_hanya_tipe_order(tmp_path):
    p = _write(tmp_path, "Order details", [
        _en_row(),
        _en_row(**{"Order/adjustment ID": "ADJ1", "Type": "Adjustment"}),
        _en_row(**{"Order/adjustment ID": "ADS1", "Type": "GMV Payment for TikTok Ads"}),
    ])
    df = TikTokParser().parse_income(p).df
    assert df["order_id"].tolist() == ["500000000000000002"]


def test_en_settled_time_terisi(tmp_path):
    p = _write(tmp_path, "Order details", [_en_row()])
    r = TikTokParser().parse_income(p).df.iloc[0]
    assert r["settled_time"] == pd.Timestamp("2026-06-05 12:00:00")


def test_validate_income_en_dan_id(tmp_path):
    en = _write(tmp_path, "Order details", [_en_row()])
    assert TikTokParser().validate_income_file(en) == []
    idp = tmp_path / "id.xlsx"
    with pd.ExcelWriter(idp) as w:
        pd.DataFrame([_id_row()]).to_excel(w, sheet_name="Detail pesanan", index=False)
    assert TikTokParser().validate_income_file(idp) == []


def test_validate_income_sheet_tidak_ada(tmp_path):
    p = _write(tmp_path, "Sheet Lain", [_en_row()])
    errs = TikTokParser().validate_income_file(p)
    assert errs and "tidak ditemukan" in errs[0]


def test_id_biaya_negatif_tetap_negatif(tmp_path):
    p = _write(tmp_path, "Detail pesanan", [_id_row()])
    r = TikTokParser().parse_income(p).df.iloc[0]
    assert r["total_fees"] == -16000.0
    assert r["settlement_amount"] == 84000.0
    assert r["platform_commission"] == -9500.0
    assert r["fee_platform"] == -5000.0


def test_id_komisi_affiliate_partner_dijumlah(tmp_path):
    p = _write(tmp_path, "Detail pesanan", [_id_row()])
    r = TikTokParser().parse_income(p).df.iloc[0]
    assert r["affiliate_commission"] == -4500.0


def test_id_hanya_jenis_pesanan(tmp_path):
    p = _write(tmp_path, "Detail pesanan", [
        _id_row(),
        _id_row(**{"ID Pesanan/Penyesuaian": "ADJ1", "Jenis transaksi": "Penyesuaian"}),
    ])
    df = TikTokParser().parse_income(p).df
    assert df["order_id"].tolist() == ["500000000000000002"]


def test_id_settled_time_hanya_bila_settlement_tidak_nol(tmp_path):
    p = _write(tmp_path, "Detail pesanan", [
        _id_row(),
        _id_row(**{
            "ID Pesanan/Penyesuaian": "500000000000000005",
            "Jumlah penyelesaian pembayaran": 0,
        }),
    ])
    df = TikTokParser().parse_income(p).df.set_index("order_id")
    assert df.loc["500000000000000002", "settled_time"] == pd.Timestamp("2026-06-05 12:00:00")
    assert pd.isna(df.loc["500000000000000005", "settled_time"])
