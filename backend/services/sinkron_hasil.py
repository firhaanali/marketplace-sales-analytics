"""Menilai hasil sinkron pesanan otomatis per toko → gagal atau tidak.

Dipakai penjadwal untuk memutuskan apakah cermin stok boleh jalan: pesanan
yang tidak terbaca membuat `tersedia` gudang terlalu tinggi, dan mengirimnya ke
semua kanal = oversell. Dulu hanya bentuk `{"error": ...}` yang dikenali,
sehingga sinkron Shopee yang gagal (hasilnya DAFTAR per bulan dengan
`success: False`) tidak pernah menahan cermin (audit S1), dan pesanan Lazada
yang item-nya gagal dibaca dilewati diam-diam (S2).
"""
from __future__ import annotations

from typing import Any


def gagal(r: Any) -> bool:
    if r is None:
        return True
    if isinstance(r, list):
        return not r or any(gagal(x) for x in r)
    if isinstance(r, dict):
        if r.get("error"):
            return True
        if r.get("success") is False:
            return True
        if int(r.get("gagal_item") or 0) > 0:
            return True
        return False
    if hasattr(r, "success"):
        return not r.success
    return False


def toko_gagal(nama: str, hasil: dict) -> list[str]:
    return [f"{nama} {shop_id}" for shop_id, r in (hasil or {}).items() if gagal(r)]
