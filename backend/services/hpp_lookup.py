from datetime import date, datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from models.models import MasterHPPHistory


HPPKey = tuple[str, date]


async def get_hpp_bulk(
    db: AsyncSession,
    sku_tanggal_pairs: list[tuple[str, date]],
    marketplace: str | None = None,
) -> dict[HPPKey, float]:
    """
    Resolve HPP untuk banyak pasangan (sku, tanggal) dalam beberapa query.

    Strategi:
    1. Try direct match: SKU exact ada di master_hpp_history.
    2. Untuk SKU yang tidak match, resolve via sku_alias table:
       alias_sku → canonical_sku → master_hpp_history (kalau marketplace
       disediakan, filter alias per marketplace; else accept semua).
    3. Pilih entri dgn berlaku_dari terbesar yang <= tanggal.

    Kompleksitas: O(N + K + A) — 2-3 query total.
    """
    if not sku_tanggal_pairs:
        return {}

    unique_pairs: set[HPPKey] = set()
    for sku, tanggal in sku_tanggal_pairs:
        if not sku or not tanggal:
            continue
        sku_clean = str(sku).strip()
        if not sku_clean:
            continue
        unique_pairs.add((sku_clean, tanggal))

    if not unique_pairs:
        return {}

    all_skus = sorted({sku for sku, _ in unique_pairs})

    direct_rows = (await db.execute(
        select(
            MasterHPPHistory.seller_sku,
            MasterHPPHistory.berlaku_dari,
            MasterHPPHistory.hpp,
        )
        .where(MasterHPPHistory.seller_sku.in_(all_skus))
        .order_by(
            MasterHPPHistory.seller_sku,
            MasterHPPHistory.berlaku_dari.desc(),
        )
    )).all()

    history_by_sku: dict[str, list[tuple[date, float]]] = {}
    for row in direct_rows:
        history_by_sku.setdefault(row.seller_sku, []).append(
            (row.berlaku_dari, float(row.hpp))
        )

    unmatched_skus = [sku for sku in all_skus if sku not in history_by_sku]
    canonical_by_alias: dict[str, str] = {}

    if unmatched_skus:
        # Import lokal supaya tidak circular
        from models.models import SKUAlias

        alias_q = select(SKUAlias.alias_sku, SKUAlias.canonical_sku).where(
            SKUAlias.alias_sku.in_(unmatched_skus)
        )
        if marketplace:
            alias_q = alias_q.where(SKUAlias.marketplace == marketplace)

        alias_rows = (await db.execute(alias_q)).all()
        for r in alias_rows:
            canonical_by_alias[r.alias_sku] = r.canonical_sku

        canonical_skus = list(set(canonical_by_alias.values()))
        if canonical_skus:
            extra_rows = (await db.execute(
                select(
                    MasterHPPHistory.seller_sku,
                    MasterHPPHistory.berlaku_dari,
                    MasterHPPHistory.hpp,
                )
                .where(MasterHPPHistory.seller_sku.in_(canonical_skus))
                .order_by(
                    MasterHPPHistory.seller_sku,
                    MasterHPPHistory.berlaku_dari.desc(),
                )
            )).all()
            for row in extra_rows:
                history_by_sku.setdefault(row.seller_sku, []).append(
                    (row.berlaku_dari, float(row.hpp))
                )

    hasil: dict[HPPKey, float] = {}
    for sku, tanggal in unique_pairs:
        history = history_by_sku.get(sku)
        if not history:
            canonical = canonical_by_alias.get(sku)
            if canonical:
                history = history_by_sku.get(canonical)

        if not history:
            continue

        matched = None
        for berlaku_dari, hpp in history:
            if berlaku_dari <= tanggal:
                matched = hpp
                break
        # Fallback: order LEBIH LAMA dari record HPP paling awal → pakai HPP paling
        # awal sbg estimasi (drpd 0 yg bikin margin palsu). Bikin HPP yg baru
        # dimasukkan tetap meng-cover penjualan historis.
        if matched is None:
            matched = history[-1][1]

        hasil[(sku, tanggal)] = matched

    return hasil


_WIB = timezone(timedelta(hours=7))


def tanggal_hpp(paid_time) -> date:
    """Sale date in WIB: the key of every HPP lookup, so an HPP 'berlaku dari 10 Des' applies from 10 Dec 00:00 WIB.

    Aware times (API syncs, the database) are converted; a naive time is already the Seller Center's WIB clock (manual
    uploads before pipeline.utils.to_utc). The UTC date used before put orders paid 00:00-06:59 WIB on the day before.
    Unpaid rows use today (WIB).
    """
    import pandas as pd
    if paid_time is None or pd.isna(paid_time):
        return datetime.now(_WIB).date()
    ts = pd.Timestamp(paid_time)
    return (ts.tz_convert(_WIB) if ts.tzinfo is not None else ts).date()


async def hpp_per_item(db: AsyncSession, items) -> dict[tuple[str, str, date], float]:
    """HPP per (marketplace, seller_sku, sale date) for rows exposing marketplace, seller_sku and
    paid_time, so a per-order view prices old orders at the HPP of their own day, like the profit fact."""
    per_mp: dict[str, list[tuple[str, date]]] = {}
    for it in items:
        if it.seller_sku:
            per_mp.setdefault(it.marketplace, []).append((str(it.seller_sku).strip(), tanggal_hpp(it.paid_time)))
    hasil: dict[tuple[str, str, date], float] = {}
    for mp, pasangan in per_mp.items():
        for (sku, tgl), h in (await get_hpp_bulk(db, pasangan, marketplace=mp)).items():
            hasil[(mp, sku, tgl)] = float(h)
    return hasil
