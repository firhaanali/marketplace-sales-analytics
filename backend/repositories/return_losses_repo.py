from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import CleanSales, ReturnLosses


async def upsert_return_losses(
    db: AsyncSession,
    return_results,
    only_existing_orders: bool = True,
    assign_to_order_month: bool = True,
) -> tuple[int, float]:
    """
    Simpan kerugian retur dengan logic lebih aman.

    Prinsip:
    1. Retur hanya dihitung jika order_id ada di clean_sales.
    2. Jika order_id ada, bulan retur mengikuti bulan order asli.
    3. Jika 1 order punya beberapa adjustment retur, nilainya diakumulasi.
    """

    if not return_results:
        return 0, 0.0

    order_ids = sorted({
        str(ret.order_id).strip()
        for ret in return_results
        if str(ret.order_id).strip()
    })

    if not order_ids:
        return 0, 0.0

    clean_rows = (
        await db.execute(
            select(
                CleanSales.order_id,
                CleanSales.bulan,
                CleanSales.marketplace,
                CleanSales.shop_id,
                CleanSales.seller_sku,
                CleanSales.net_sales,
                CleanSales.order_status,
            ).where(
                CleanSales.order_id.in_(order_ids)
            )
        )
    ).all()

    order_month_lookup: dict[str, str] = {}
    order_marketplace_lookup: dict[str, str] = {}
    order_shop_lookup: dict[str, str] = {}
    order_sku_lookup: dict[str, str] = {}
    _sku_best_ns: dict[str, float] = {}
    # Order batal = settlement selalu 0, fee 0 → TIDAK ada kerugian. Settlement
    # statement bisa punya txn reversal (revenue negatif, settle 0) yg keliru
    # terdeteksi sbg partial_return → over-count loss (cth Jan inflated ~1.94jt).
    cancelled_orders: set[str] = set()

    for row in clean_rows:
        order_id = str(row.order_id).strip()

        if order_id and row.bulan:
            order_month_lookup[order_id] = row.bulan

        if order_id and row.marketplace:
            order_marketplace_lookup[order_id] = row.marketplace

        if order_id and row.shop_id:
            order_shop_lookup[order_id] = row.shop_id

        if order_id and row.order_status and "batal" in str(row.order_status).lower():
            cancelled_orders.add(order_id)

        if order_id and row.seller_sku:
            ns = float(row.net_sales or 0)
            if order_id not in order_sku_lookup or ns > _sku_best_ns.get(order_id, -1):
                order_sku_lookup[order_id] = row.seller_sku
                _sku_best_ns[order_id] = ns

    grouped: dict[tuple[str, str, str], dict] = {}

    for ret in return_results:
        order_id = str(ret.order_id).strip()

        if not order_id:
            continue

        order_exists = order_id in order_month_lookup

        if only_existing_orders and not order_exists:
            continue

        if order_id in cancelled_orders:
            continue

        bulan = (
            order_month_lookup.get(order_id)
            if assign_to_order_month and order_exists
            else ret.bulan
        )

        marketplace = order_marketplace_lookup.get(order_id) or ret.marketplace

        if not bulan:
            bulan = ret.bulan or "unknown"

        key = (order_id, bulan, marketplace)

        if key not in grouped:
            grouped[key] = {
                "order_id": order_id,
                "bulan": bulan,
                "marketplace": marketplace,
                "shop_id": order_shop_lookup.get(order_id),
                "seller_sku": order_sku_lookup.get(order_id),
                "tipe_retur": ret.tipe_retur,
                "refund_subtotal": 0.0,
                "fees_tetap": 0.0,
                "settlement_retur": 0.0,
                "kerugian_komisi": 0.0,
                "kerugian_total": 0.0,
            }

        grouped[key]["refund_subtotal"] += float(ret.refund_subtotal or 0)
        grouped[key]["fees_tetap"] += float(ret.fees_tetap or 0)
        grouped[key]["settlement_retur"] += float(ret.settlement_retur or 0)
        grouped[key]["kerugian_komisi"] += float(ret.kerugian_komisi or 0)
        grouped[key]["kerugian_total"] += float(ret.kerugian_total or 0)

        if ret.tipe_retur == "full_return":
            grouped[key]["tipe_retur"] = "full_return"

    saved_count = 0
    saved_total = 0.0

    for row in grouped.values():
        stmt = pg_insert(ReturnLosses).values(
            order_id=row["order_id"],
            bulan=row["bulan"],
            marketplace=row["marketplace"],
            shop_id=row.get("shop_id"),
            seller_sku=row.get("seller_sku"),
            tipe_retur=row["tipe_retur"],
            refund_subtotal=round(row["refund_subtotal"], 2),
            fees_tetap=round(row["fees_tetap"], 2),
            settlement_retur=round(row["settlement_retur"], 2),
            kerugian_komisi=round(row["kerugian_komisi"], 2),
            kerugian_total=round(row["kerugian_total"], 2),
        )

        stmt = stmt.on_conflict_do_update(
            constraint="uq_return_order",
            set_={
                "bulan": stmt.excluded.bulan,
                "marketplace": stmt.excluded.marketplace,
                "shop_id": func.coalesce(stmt.excluded.shop_id, ReturnLosses.shop_id),
                "seller_sku": stmt.excluded.seller_sku,
                "tipe_retur": stmt.excluded.tipe_retur,
                "refund_subtotal": stmt.excluded.refund_subtotal,
                "fees_tetap": stmt.excluded.fees_tetap,
                "settlement_retur": stmt.excluded.settlement_retur,
                "kerugian_komisi": stmt.excluded.kerugian_komisi,
                "kerugian_total": stmt.excluded.kerugian_total,
                "updated_at": stmt.excluded.updated_at,
            },
        )

        await db.execute(stmt)

        saved_count += 1
        saved_total += float(row["kerugian_total"] or 0)

    return saved_count, saved_total