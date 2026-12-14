from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import SalesProfitFact


async def replace_profit_fact(
    db: AsyncSession,
    marketplace: str,
    bulans: list[str],
    agg,
):
    bulans = sorted({str(b).strip() for b in bulans if b})

    if not bulans:
        return

    await db.execute(
        delete(SalesProfitFact).where(
            SalesProfitFact.marketplace == marketplace,
            SalesProfitFact.bulan.in_(bulans),
        )
    )

    if agg is not None and not agg.empty:
        await upsert_profit_fact(db, agg)


async def upsert_profit_fact(
    db: AsyncSession,
    agg,
):
    rows = agg.to_dict("records")

    if not rows:
        return

    stmt = pg_insert(SalesProfitFact).values(rows)

    stmt = stmt.on_conflict_do_update(
        constraint="uq_profit_bulan_sku",
        set_={
            c: stmt.excluded[c]
            for c in [
                "nama_produk",
                "qty",
                "net_sales",
                "total_fees",
                "platform_disc",
                "handling_fee",
                "hpp_per_unit",
                "hpp_total",
                "laba_kotor",
                "laba_bersih",
                "margin_pct",
                "jumlah_order",
                "jumlah_pending",
                "calculated_at",
            ]
        },
    )

    await db.execute(stmt)