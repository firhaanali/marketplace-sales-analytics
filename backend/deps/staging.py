"""Penjaga mode staging: tolak penulisan ke marketplace.

Staging memakai salinan DB prod, termasuk token OAuth toko sungguhan —
setiap tulisan dari staging mendarat di toko asli yang sama dengan prod.
Dipasang di router yang menulis ke marketplace (write, OAuth refresh/
putus, eksekusi publish); request baca (GET) tetap dilayani.
"""
from fastapi import HTTPException, Request

from config.settings import settings

_METODE_BACA = {"GET", "HEAD", "OPTIONS"}


async def tolak_tulis_marketplace_di_staging(request: Request) -> None:
    if settings.is_staging and request.method not in _METODE_BACA:
        raise HTTPException(
            status_code=403,
            detail=("Mode staging: penulisan ke marketplace dimatikan. Token di "
                    "staging adalah token toko sungguhan — tulisan dari sini "
                    "akan mengubah toko asli."),
        )


async def tolak_oauth_di_staging() -> None:
    """Menyambungkan toko dari staging menyimpan token baru di DB salinan,
    padahal otorisasi ulang di marketplace bisa membatalkan token prod."""
    if settings.is_staging:
        raise HTTPException(
            status_code=403,
            detail="Mode staging: hubungkan toko hanya dari prod.",
        )
