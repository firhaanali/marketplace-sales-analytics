"""
Satu-satunya cara membangun `sales_profit_fact`: dari SELURUH baris `clean_sales`
bulan & marketplace itu, bukan dari batch yang baru disinkron/diunggah.

Dulu tiap jalur membangun sendiri. Sinkron TikTok sudah membaca dari DB, tetapi
sinkron Shopee, Lazada, dan upload manual membangun dari batch-nya saja lalu
`replace_profit_fact` MENGHAPUS seluruh laba bulan yang tersentuh. Pesanan
Shopee yang dibuat akhir bulan lalu tetapi dibayar bulan ini membuat sinkron
"bulan lalu" mengganti laba bulan ini dengan segelintir pesanan itu saja
(audit U1/U2). Rescan fake order juga tidak membangun ulang sama sekali (P1).
"""
from __future__ import annotations

import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import CleanSales
from repositories.profit_fact_repo import replace_profit_fact
from services.calculator import aggregate_profit, calculate_profit
from services.hpp_lookup import get_hpp_bulk
from services.joiner import join_with_hpp
from services.hpp_lookup import tanggal_hpp

_KOLOM = ("order_item_key", "order_id", "seller_sku", "variation", "product_name", "quantity",
          "marketplace", "net_sales", "handling_fee", "total_fees", "platform_discounts",
          "settlement_amount", "order_status", "settlement_status", "paid_time", "bulan")
_ANGKA = ("net_sales", "handling_fee", "total_fees", "platform_discounts", "settlement_amount")


async def _muat_baris(db: AsyncSession, marketplace: str, bulans: list[str]) -> list[dict]:
    rows = (await db.execute(
        select(*(getattr(CleanSales, k) for k in _KOLOM)).where(
            CleanSales.marketplace == marketplace,
            CleanSales.bulan.in_(bulans),
            CleanSales.is_fake_order.is_not(True),
        )
    )).all()
    return [dict(r._mapping) for r in rows]


def hitung_agregat(baris: list[dict], hpp_map: dict) -> pd.DataFrame:
    if not baris:
        return pd.DataFrame()
    df = pd.DataFrame(baris)
    for k in _ANGKA:
        df[k] = pd.to_numeric(df[k], errors="coerce").fillna(0.0).astype(float)
    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce").fillna(1).astype(int)
    df = join_with_hpp(df, hpp_map)
    df = calculate_profit(df)
    return aggregate_profit(df)


def pasangan_hpp(baris: list[dict]) -> list[tuple]:
    return [(b["seller_sku"], tanggal_hpp(b["paid_time"]))
            for b in baris if b.get("seller_sku") and b.get("paid_time") is not None]


async def bangun_ulang(db: AsyncSession, marketplace: str, bulans) -> int:
    """Bangun ulang `sales_profit_fact` untuk (marketplace, bulan…) dari clean_sales.
    Tidak commit — pemanggil yang commit. Return jumlah baris agregat."""
    bulans = sorted({str(b).strip() for b in bulans if b and str(b).strip() not in ("NaT", "nan", "None")})
    if not bulans:
        return 0
    baris = await _muat_baris(db, marketplace, bulans)
    hpp_map = await get_hpp_bulk(db, pasangan_hpp(baris), marketplace=marketplace)
    agg = hitung_agregat(baris, hpp_map)
    await replace_profit_fact(db=db, marketplace=marketplace, bulans=bulans, agg=agg)
    return len(agg)


async def bangun_ulang_pasangan(db: AsyncSession, pasangan) -> int:
    per_mp: dict[str, set[str]] = {}
    for bulan, mp in pasangan:
        if bulan and mp:
            per_mp.setdefault(mp, set()).add(bulan)
    return sum([await bangun_ulang(db, mp, b) for mp, b in per_mp.items()])
