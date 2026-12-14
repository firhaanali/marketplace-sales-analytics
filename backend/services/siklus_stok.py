"""Webhook pesanan -> satu putaran sinkron pesanan + cermin stok, tanpa menunggu jadwal.

Banyak webhook dalam waktu dekat digabung jadi satu putaran; putaran berikutnya baru boleh jalan
setelah STOK_WEBHOOK_JEDA_DETIK supaya API marketplace tidak dibanjiri. Putaran itu sendiri
(`_sinkron_pesanan_lalu_stok` di main.py) membawa semua penjaganya: sinkron gagal = cermin ditahan,
rem darurat, kunci satu pengiriman. Jadwal 20 menit tetap berjalan sebagai cadangan.
"""
from __future__ import annotations

import asyncio
import time

from config.logging_config import get_logger
from config.settings import settings

logger = get_logger(__name__)

KUMPUL_DETIK = 5
_putaran = None
_menunggu = False
_berjalan = False
_terakhir: float | None = None
STATUS: dict = {"diminta": 0, "putaran": 0, "terakhir_error": None}


def pasang(fn) -> None:
    global _putaran
    _putaran = fn


def cermin_cepat() -> bool:
    return bool(settings.STOK_KIRIM_AKTIF and settings.STOK_CERMIN_OTOMATIS
                and settings.STOK_CERMIN_DARI_WEBHOOK)


def aktif() -> bool:
    """Webhook memicu putaran: untuk kirim stok cepat, atau sekadar menyegarkan pesanan di dashboard.
    Cermin di dalam putaran tetap dijaga STOK_KIRIM_AKTIF/STOK_CERMIN_OTOMATIS."""
    return cermin_cepat() or bool(settings.SINKRON_DARI_WEBHOOK)


def jeda_detik() -> int:
    if cermin_cepat():
        return max(5, int(settings.STOK_WEBHOOK_JEDA_DETIK))
    return max(60, int(settings.SINKRON_WEBHOOK_JEDA_DETIK))


def minta(pesanan_baru: bool = True) -> bool:
    """Dipanggil webhook. Tidak melakukan apa pun bila saklar mati.

    Without stock mirroring a round only refreshes the dashboard, so only a NEW order is worth one: every
    status change (shipped, delivered, completed…) used to start a full round, ~130 a day, and kept Neon
    awake all day (Dec 2026). Those changes arrive with the scheduled sync. With mirroring on, every change
    counts (a cancellation returns stock), so all events trigger."""
    global _menunggu
    if not aktif() or _putaran is None:
        return False
    if not cermin_cepat() and not pesanan_baru:
        return False
    STATUS["diminta"] += 1
    _menunggu = True
    if not _berjalan:
        t = asyncio.create_task(_loop())
        t.add_done_callback(lambda _t: None)
    return True


async def _loop() -> None:
    global _menunggu, _berjalan, _terakhir
    _berjalan = True
    try:
        while _menunggu:
            await asyncio.sleep(KUMPUL_DETIK)
            if _terakhir is not None:
                sisa = jeda_detik() - (time.monotonic() - _terakhir)
                if sisa > 0:
                    await asyncio.sleep(sisa)
            _menunggu = False
            _terakhir = time.monotonic()
            try:
                await _putaran()
                STATUS["putaran"] += 1
            except Exception as e:  # noqa: BLE001 — jadwal cadangan tetap jalan
                STATUS["terakhir_error"] = type(e).__name__
                logger.warning("Putaran stok dari webhook gagal: %s", e)
    finally:
        _berjalan = False
