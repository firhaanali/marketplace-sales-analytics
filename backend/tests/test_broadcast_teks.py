"""Broadcast chat copy reaches buyers: it must read like the shop admin typed it, and never promise a voucher
the shop does not have (owner feedback 14 Dec 2026: no AI-style long dashes; emoji are fine)."""
import re

import pytest

from services.broadcast_planner import MAKS_ISI, MAKS_JUDUL, SEGMEN_HARIAN, _rakit_isi

_GAYA_AI = re.compile(r"—|–|--|\bcek sekarang\b|sebelum kehabisan|buruan|jangan sampai", re.IGNORECASE)
VOUCHER = {"pembeli_berulang": [{"nominal": 4000, "pct": None, "min": 220000, "mulai": "2026-12-14", "sampai": "2027-01-12",
                                  "tertentu": True}],
           "pelanggan_baru": [{"nominal": None, "pct": 4, "min": 150000, "mulai": "2026-11-15", "sampai": "2027-05-13"}]}
DASAR = {"terlaris": ["Aster", "Begonia", "Azalea"], "stok_lama": ["Tansy", "Rosella"], "produk_baru": ["Mira"],
         "flash": {"tanggal": "2026-12-19", "mulai": "06:00", "n_produk": 32}, "tanggal": "2026-12-19"}


@pytest.mark.parametrize("key", [s["key"] for s in SEGMEN_HARIAN.values()])
@pytest.mark.parametrize("voucher", [{}, VOUCHER])
def test_copy_reads_human(key, voucher):
    judul, isi = _rakit_isi(key, {**DASAR, "voucher": voucher})
    for teks in (judul, isi):
        assert not _GAYA_AI.search(teks), teks
    assert len(judul) <= MAKS_JUDUL and len(isi) <= MAKS_ISI
    assert "voucher" not in isi.lower() or voucher, isi      # no voucher promised without one


def test_notes_for_owner_have_no_long_dash():
    assert not [s["catatan"] for s in SEGMEN_HARIAN.values() if _GAYA_AI.search(s["catatan"])]


def test_voucher_named_with_amount_and_minimum():
    _, isi = _rakit_isi("win_back", {**DASAR, "voucher": VOUCHER})
    assert "voucher Rp4.000 untuk produk tertentu (min. belanja Rp220.000) khusus pelanggan lama" in isi
    _, isi = _rakit_isi("dorong_follower", {**DASAR, "voucher": VOUCHER})
    assert "voucher 4% (min. belanja Rp150.000)" in isi


def test_voucher_not_valid_on_send_date_is_not_mentioned():
    _, isi = _rakit_isi("win_back", {**DASAR, "tanggal": "2026-12-10", "voucher": VOUCHER})
    assert "voucher" not in isi.lower()
