"""
Persetujuan 1-tap: bagian murni (tanpa DB/Telegram).

Yang dikunci: callback hanya membawa id+keputusan dan format lain ditolak; secret
webhook kosong/salah ditolak; hanya chat pemilik yang diterima; usulan identik
bersidik sama; jenis tanpa eksekutor berakhir 'gagal', bukan sukses diam-diam.
"""
import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from config.settings import settings  # noqa: E402
from services import aksi_usulan as au  # noqa: E402


@pytest.mark.parametrize("data,harapan", [
    ("aksi:12:y", (12, True)),
    ("aksi:12:n", (12, False)),
    ("aksi:0:y", (0, True)),
    (None, None), ("", None), ("aksi:x:y", None), ("aksi:12:z", None),
    ("aksi:12:y;DROP", None), ("aksi:-1:y", None), ("AKSI:1:y", None),
    ("aksi:" + "9" * 19 + ":y", None),
])
def test_baca_callback(data, harapan):
    assert au.baca_callback(data) == harapan


def test_callback_bolak_balik():
    assert au.baca_callback(au.buat_callback(77, True)) == (77, True)
    assert au.baca_callback(au.buat_callback(77, False)) == (77, False)


def test_secret_valid(monkeypatch):
    monkeypatch.setattr(settings, "TELEGRAM_WEBHOOK_SECRET", "rahasia-uji")
    assert au.secret_valid("rahasia-uji") is True
    assert au.secret_valid("salah") is False
    assert au.secret_valid(None) is False
    assert au.secret_valid("") is False


def test_secret_kosong_selalu_ditolak(monkeypatch):
    monkeypatch.setattr(settings, "TELEGRAM_WEBHOOK_SECRET", "")
    assert au.secret_valid("") is False
    assert au.secret_valid("apa-saja") is False


def test_chat_diizinkan(monkeypatch):
    monkeypatch.setattr(settings, "TELEGRAM_CHAT_ID", "12345")
    assert au.chat_diizinkan(12345) is True
    assert au.chat_diizinkan("12345") is True
    assert au.chat_diizinkan(99999) is False
    assert au.chat_diizinkan(None) is False
    monkeypatch.setattr(settings, "TELEGRAM_CHAT_ID", "")
    assert au.chat_diizinkan(12345) is False


def test_sidik_stabil_dan_membedakan():
    a = au.sidik_payload("harga", "tiktok", {"sku": "a", "harga": 100})
    assert a == au.sidik_payload("harga", "tiktok", {"harga": 100, "sku": "a"})
    assert a != au.sidik_payload("harga", "tiktok", {"sku": "a", "harga": 101})
    assert a != au.sidik_payload("harga", "shopee", {"sku": "a", "harga": 100})


def test_susun_pesan_memakai_wib():
    batas = datetime(2026, 10, 30, 5, 0, tzinfo=timezone.utc)
    teks = au.susun_pesan({"id": 5, "jenis": "uji", "marketplace": None,
                           "ringkasan": "tes", "kedaluwarsa_at": batas})
    assert "#5" in teks and "30/10 12:00" in teks and "Tidak ada yang berjalan" in teks


def test_jenis_tanpa_eksekutor_berakhir_gagal():
    class DB:
        def __init__(self):
            self.dipanggil = []

        async def execute(self, stmt, params=None):
            self.dipanggil.append(params)

        async def commit(self):
            pass

    db = DB()
    hasil = asyncio.run(au.jalankan(db, {"id": 1, "jenis": "belum_ada", "payload": {}}))
    assert hasil["status"] == au.GAGAL
    assert db.dipanggil[-1]["st"] == au.GAGAL


def test_eksekutor_uji_selesai_tanpa_efek():
    class DB:
        async def execute(self, stmt, params=None):
            self.terakhir = params

        async def commit(self):
            pass

    db = DB()
    hasil = asyncio.run(au.jalankan(db, {"id": 2, "jenis": "uji", "payload": {}}))
    assert hasil["status"] == au.SELESAI


def test_eksekutor_melempar_galat_menjadi_gagal(monkeypatch):
    async def meledak(db, usulan):
        raise RuntimeError("boom")

    monkeypatch.setitem(au.EKSEKUTOR, "meledak", meledak)

    class DB:
        async def execute(self, stmt, params=None):
            self.p = params

        async def commit(self):
            pass

    db = DB()
    hasil = asyncio.run(au.jalankan(db, {"id": 3, "jenis": "meledak", "payload": {}}))
    assert hasil["status"] == au.GAGAL and "RuntimeError" in hasil["hasil"]["galat"]
