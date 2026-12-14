"""Pengingat sekali jalan ke pemilik (email + notifikasi HP lewat services/warta) pada jam WIB tertentu.

Dicek tiap 10 menit tanpa menyentuh database (pitfall #12). Pengingat terkirim bila waktunya sudah lewat
dan belum lebih dari JENDELA_JAM; daftar terkirim disimpan di memori.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from config.profil import PENGINGAT as DAFTAR

WIB = timezone(timedelta(hours=7))
JENDELA_JAM = 3

_TERKIRIM: set[str] = set()


def jatuh_tempo(sekarang: datetime) -> list[tuple[str, str]]:
    hasil = []
    for waktu, kunci, teks in DAFTAR:
        if kunci in _TERKIRIM:
            continue
        if waktu <= sekarang <= waktu + timedelta(hours=JENDELA_JAM):
            hasil.append((kunci, teks))
    return hasil


def tandai(kunci: str) -> None:
    _TERKIRIM.add(kunci)
