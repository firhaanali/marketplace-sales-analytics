"""
Helper kanonikal untuk hash fingerprint COD risk (phone / address / recipient).

Tujuan: SUMBER DATA APAPUN — manual upload Excel atau API sync — harus
menghasilkan key yang sama untuk buyer yang sama. Sebelumnya parser pakai
SHA-256 atas teks normalized, sementara sync isi key dengan string mentah
yang sudah dinormalisasi tapi tidak di-hash → mismatch antar sumber.

Pakai helper di file ini di kedua tempat agar key konsisten lintas sumber.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter


_HASH_LEN = 24


def _hash(text: str) -> str | None:
    if not text:
        return None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:_HASH_LEN]


def _norm_text(val) -> str:
    if val is None:
        return ""
    text = str(val).strip()
    if not text:
        return ""
    text = text.casefold()
    text = re.sub(r"[^a-z0-9*]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def phone_key(phone: str | None) -> str | None:
    """
    Normalisasi nomor telepon → hash.
    Strategi:
    - Strip semua non-digit
    - Prefix 62... → 0...
    - Hash digit hasil normalisasi
    """
    if phone is None:
        return None
    digits = re.sub(r"\D", "", str(phone))
    if not digits:
        return None
    if digits.startswith("62"):
        digits = "0" + digits[2:]
    return _hash(digits)


def recipient_key(name: str | None) -> str | None:
    text = _norm_text(name)
    if not text:
        return None
    return _hash(text)


def address_key(
    *,
    country: str | None = None,
    province: str | None = None,
    city: str | None = None,
    district: str | None = None,
    village: str | None = None,
    detail_address: str | None = None,
    additional: str | None = None,
) -> str | None:
    """
    Hash gabungan komponen alamat.

    Komponen dinormalisasi terlebih dulu lalu disambung dengan ' | '.
    Source dengan field set lebih kecil tetap kompatibel karena field
    kosong diabaikan (tidak ikut serta).
    """
    parts = [
        _norm_text(country),
        _norm_text(province),
        _norm_text(city),
        _norm_text(district),
        _norm_text(village),
        _norm_text(detail_address),
        _norm_text(additional),
    ]
    parts = [p for p in parts if p]
    if not parts:
        return None
    joined = " | ".join(parts)
    return _hash(joined)

def kunci_lama_ke_baru(rows: list[dict]) -> dict[str, str]:
    """Upload manual TikTok memberi kunci `order__sku`, sync API `order_sku_id`.
    Tanpa penyatuan, sync API menambah baris kedua (omzet dobel) alih-alih menimpa.
    Hanya dipetakan bila (order, sku) tepat satu di batch — kalau ambigu, biarkan."""
    hitung = Counter((r["order_id"], r["seller_sku"]) for r in rows if r.get("tiktok_sku_id"))
    return {
        f"{r['order_id']}__{r['seller_sku']}": r["order_item_key"]
        for r in rows
        if r.get("tiktok_sku_id") and hitung[(r["order_id"], r["seller_sku"])] == 1
    }
