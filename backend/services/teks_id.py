"""Wording helpers for messages the owner reads (email, push): Indonesian dates and marketplace names."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

WIB = timezone(timedelta(hours=7))
_BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
NAMA_MP = {"tiktok": "TikTok", "shopee": "Shopee", "shopee_ams": "Shopee Affiliate", "lazada": "Lazada"}


def mp(kode: str) -> str:
    return NAMA_MP.get(kode, kode)


def tanggal(nilai: date | datetime | str, jam: bool = False, tahun: bool = True) -> str:
    """'6 Des 2026', or with jam=True '6 Des 2026 pukul 23.05 WIB'. Aware datetimes are shown in WIB."""
    if isinstance(nilai, str):
        nilai = datetime.fromisoformat(nilai) if "T" in nilai or " " in nilai else date.fromisoformat(nilai)
    if isinstance(nilai, datetime) and nilai.tzinfo is not None:
        nilai = nilai.astimezone(WIB)
    teks = f"{nilai.day} {_BULAN[nilai.month - 1]}" + (f" {nilai.year}" if tahun else "")
    if jam and isinstance(nilai, datetime):
        teks += f" pukul {nilai:%H.%M} WIB"
    return teks
