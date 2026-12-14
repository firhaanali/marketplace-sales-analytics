from datetime import datetime

from services.pembeli_berulang import ringkas


def t(b, d):
    return datetime(2026, b, d)


def test_baru_lama_per_marketplace_dan_tanpa_identitas():
    pesanan = [
        ("tiktok", "a", t(9, 5), 100_000),
        ("tiktok", "a", t(10, 2), 120_000),     # second order -> returning
        ("tiktok", "b", t(10, 3), 90_000),
        ("shopee", "a", t(10, 4), 80_000),      # same id on another marketplace = new there
        ("tiktok", None, t(10, 5), 50_000),     # masked/unknown buyer
        ("tiktok", "b", t(10, 9), 70_000),      # returning within the same month
    ]
    r = {(x["bulan"], x["marketplace"]): x for x in ringkas(pesanan, "2026-10")}
    assert ("2026-09", "tiktok") not in r                          # before the window, still counts as history
    okt = r[("2026-10", "tiktok")]
    assert okt["pesanan"] == 4 and okt["tanpa_identitas"] == 1
    assert okt["pesanan_lama"] == 2 and okt["omzet_lama"] == 190_000
    assert okt["pembeli_baru"] == 1 and okt["pembeli_lama"] == 2  # b is new on 3 Oct and returning on 9 Oct
    assert okt["pesanan_lama_pct"] == 66.7
    assert r[("2026-10", "shopee")]["pembeli_baru"] == 1 and r[("2026-10", "shopee")]["pesanan_lama"] == 0
