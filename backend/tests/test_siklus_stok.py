import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from config.settings import settings  # noqa: E402
from services import siklus_stok  # noqa: E402


@pytest.fixture(autouse=True)
def _bersih(monkeypatch):
    monkeypatch.setattr(siklus_stok, "KUMPUL_DETIK", 0)
    monkeypatch.setattr(siklus_stok, "_terakhir", None)
    monkeypatch.setattr(siklus_stok, "_menunggu", False)
    monkeypatch.setattr(siklus_stok, "_berjalan", False)
    monkeypatch.setattr(settings, "STOK_WEBHOOK_JEDA_DETIK", 5)


def test_mati_tanpa_saklar(monkeypatch):
    monkeypatch.setattr(settings, "STOK_KIRIM_AKTIF", True)
    monkeypatch.setattr(settings, "STOK_CERMIN_OTOMATIS", True)
    monkeypatch.setattr(settings, "STOK_CERMIN_DARI_WEBHOOK", False)
    monkeypatch.setattr(settings, "SINKRON_DARI_WEBHOOK", False)
    assert siklus_stok.aktif() is False
    assert siklus_stok.minta() is False


def test_sinkron_saja_jeda_panjang(monkeypatch):
    monkeypatch.setattr(settings, "STOK_KIRIM_AKTIF", False)
    monkeypatch.setattr(settings, "SINKRON_DARI_WEBHOOK", True)
    monkeypatch.setattr(settings, "SINKRON_WEBHOOK_JEDA_DETIK", 300)
    assert siklus_stok.aktif() is True
    assert siklus_stok.cermin_cepat() is False
    assert siklus_stok.jeda_detik() == 300


def test_banyak_webhook_jadi_satu_putaran(monkeypatch):
    monkeypatch.setattr(settings, "STOK_KIRIM_AKTIF", True)
    monkeypatch.setattr(settings, "STOK_CERMIN_OTOMATIS", True)
    monkeypatch.setattr(settings, "STOK_CERMIN_DARI_WEBHOOK", True)
    n = []

    async def putaran():
        n.append(1)

    async def jalan():
        siklus_stok.pasang(putaran)
        assert all(siklus_stok.minta() for _ in range(5))
        for _ in range(50):
            await asyncio.sleep(0)
            if n:
                break

    asyncio.run(jalan())
    assert len(n) == 1


def test_tanpa_cermin_hanya_pesanan_baru_memicu(monkeypatch):
    monkeypatch.setattr(settings, "STOK_KIRIM_AKTIF", False)
    monkeypatch.setattr(settings, "SINKRON_DARI_WEBHOOK", True)

    async def putaran():
        return None
    siklus_stok.pasang(putaran)
    assert siklus_stok.minta(pesanan_baru=False) is False
    monkeypatch.setattr(settings, "STOK_CERMIN_OTOMATIS", True)
    monkeypatch.setattr(settings, "STOK_CERMIN_DARI_WEBHOOK", True)
    monkeypatch.setattr(settings, "STOK_KIRIM_AKTIF", True)
    assert siklus_stok.cermin_cepat() is True

    async def jalan():
        assert siklus_stok.minta(pesanan_baru=False) is True
        await asyncio.sleep(0)
    asyncio.run(jalan())
