import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://x:y@localhost/z")
os.environ.setdefault("JWT_SECRET", "a" * 48)

from services import aksi_harga_shopee, asisten  # noqa: E402
from services.aksi_usulan import rugi_disengaja  # noqa: E402


def test_rugi_disengaja_kata_utuh():
    assert rugi_disengaja("TOKO CONTOH \"Camelia\" Atasan Tunik", None)
    assert rugi_disengaja(None, "Jasmin-Hitam-L")
    assert not rugi_disengaja("Zoraya Dress", "Zoraya-Hitam")
    assert not rugi_disengaja("Aster", "Aster-Pink")


def test_aksi_tidak_ikut_saat_pertanyaan_umum():
    assert "aksi" not in asisten.pilih_topik("halo apa kabar toko")
    assert "aksi" in asisten.pilih_topik("ada usulan aksi?")


def _pratinjau(sidik):
    async def palsu(db, **kw):
        return {"dibuat": [{"seller_sku": "Aster-Pink", "sidik": sidik, "ringkasan": "r",
                            "payload": {"shop_id": "1", "models": []}}], "dilewati": []}
    return palsu


def test_setujui_ditolak_bila_angka_berubah(monkeypatch):
    monkeypatch.setattr(aksi_harga_shopee, "usulkan_dari_peluang", _pratinjau("b" * 32))
    h = asyncio.run(asisten.setujui(None, "shopee", "Aster-Pink", "a" * 32, "web:t"))
    assert h["status"] == "berubah"


def test_setujui_marketplace_tanpa_usulan():
    h = asyncio.run(asisten.setujui(None, "tiktok", "X", "a" * 32, "web:t"))
    assert h["status"] == "ditolak"
