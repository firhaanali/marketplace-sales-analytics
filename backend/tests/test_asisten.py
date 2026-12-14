import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.asisten import SISTEM, bersihkan, pilih_topik  # noqa: E402


def test_pilih_topik_dari_kata_kunci():
    assert pilih_topik("Berapa laba bulan ini?") == ["laba"]
    assert "stok" in pilih_topik("SKU mana yang stoknya timpang")
    assert "bayangan" in pilih_topik("kapan siap matikan BigSeller")


def test_tanpa_kata_kunci_ambil_semua_topik():
    assert set(pilih_topik("apa kabar")) == {"laba", "stok", "restock", "retur", "iklan", "bayangan"}


def test_restock_punya_topik_sendiri():
    assert "restock" in pilih_topik("produk apa yang laris dan perlu restock")


def test_sistem_melarang_klaim_menulis():
    assert "hanya membaca" in SISTEM


def test_sapaan_tidak_memanggil_data():
    import asyncio
    from services.asisten import tanya
    h = asyncio.run(tanya(None, "Halo!"))
    assert h["topik"] == [] and "laba" in h["jawaban"]


def test_retur_dan_iklan_punya_topik():
    assert "retur" in pilih_topik("berapa kerugian retur bulan ini")
    assert pilih_topik("biaya iklan tiktok") == ["iklan"]


def test_bersihkan_pemisah_gaya_mesin():
    t = "Edelweis-Grey-Standar — stok 0\n---\n| a | b |\n|---|---|\nTotal 10–20"
    h = bersihkan(t)
    assert "—" not in h and "\n---\n" not in h
    assert "Edelweis-Grey-Standar, stok 0" in h
    assert "|---|---|" in h
    assert "10-20" in h


def test_agenda_punya_topik_dan_bukan_tangkapan_umum():
    assert pilih_topik("apa prioritas hari ini?") == ["agenda"]
    assert "agenda" not in pilih_topik("apa kabar")
