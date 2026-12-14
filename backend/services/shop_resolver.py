"""Penentuan toko (shop_id) untuk data yang tidak membawa identitas toko.

Sync API selalu tahu tokonya. Upload manual (file pesanan/income) tidak —
file export marketplace tidak mencantumkan shop_id. Selama hanya ada SATU
toko terhubung untuk marketplace itu, toko tsb pasti asalnya; begitu ada
lebih dari satu, menebak berarti berisiko menempelkan penjualan ke toko yang
salah, jadi dikembalikan None dan barisnya dibiarkan tanpa toko.
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import OAuthToken


async def resolve_default_shop_id(db: AsyncSession, marketplace: str | None) -> str | None:
    if not marketplace:
        return None
    rows = (
        await db.execute(
            select(OAuthToken.shop_id)
            .where(OAuthToken.marketplace == marketplace)
            .group_by(OAuthToken.shop_id)
            .limit(2)
        )
    ).scalars().all()
    return rows[0] if len(rows) == 1 else None
