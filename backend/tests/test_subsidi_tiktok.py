"""Pola subsidi TikTok: dasar = dibayar + subsidi, persen dihitung hanya atas pesanan bersubsidi."""
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.subsidi_tiktok import ringkas_pesanan  # noqa: E402


def _p(jam, net, sub, aff=None, produk="aster", hari=10):
    return {"waktu": datetime(2026, 11, hari, jam, 5), "produk": produk, "net": net, "subsidi": sub, "affiliate": aff}


def test_persen_atas_pesanan_bersubsidi_saja():
    r = ringkas_pesanan([_p(20, 88478, 19422, True), _p(20, 107900, 0, False)])
    assert r["pesanan"] == 2 and r["bersubsidi"] == 1
    assert r["persen_pesanan"] == 50.0
    assert r["persen_subsidi"] == 18.0
    assert r["rata_rp"] == 19422
    assert r["tingkat_persen"] == [{"persen": 18, "pesanan": 1}]


def test_kelompok_jam_hari_jalur():
    r = ringkas_pesanan([_p(20, 80925, 26975, True), _p(9, 109900, 0, None)])
    assert [j["jam"] for j in r["per_jam"]] == [9, 20]
    assert r["per_hari"][0]["hari"] == "Selasa"
    assert set(r["per_jalur"]) == {"affiliate"}


def test_dasar_nol_dilewati():
    assert ringkas_pesanan([_p(1, 0, 0)])["pesanan"] == 0
