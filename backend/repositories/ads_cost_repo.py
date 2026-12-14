from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import AdsCost, OAuthToken


async def _kunci_lama_toko_sama(db: AsyncSession, marketplace: str, shop_id: str) -> list[str]:
    """Other shop_ids under which THIS same store was connected before (reconnect issues a new key).
    Without this, re-syncing a month after reconnecting stored its ads twice: TikTok Oct 2026
    -2.04M counted double in laba. A genuinely different store (other name) is never touched."""
    if not shop_id:
        return []
    rows = (await db.execute(select(OAuthToken.shop_id, OAuthToken.shop_name)
                             .where(OAuthToken.marketplace == marketplace))).all()
    nama = {r.shop_id: (r.shop_name or "").strip().lower() for r in rows}
    ini = nama.get(shop_id)
    if not ini:
        return []
    return [sid for sid, n in nama.items() if sid != shop_id and n == ini]


async def upsert_ads_cost(
    db: AsyncSession,
    ads_results,
    shop_id: str | None = None,
) -> tuple[int, float]:
    """
    Simpan GMV Ads dengan cara diakumulasi dulu.

    Kenapa perlu grouping?
    - parser bisa menghasilkan beberapa row GMV Ads.
    - setelah semua row dipaksa ke periode upload, semua row bisa punya key sama.
    - jika langsung upsert satu per satu, data sebelumnya bisa tertimpa row terakhir.

    shop_id ikut kunci unik: tanpa itu GMV toko kedua di marketplace yang
    sama menimpa toko pertama. None → '' (toko tak diketahui).
    """
    shop_key = (shop_id or "").strip()

    if not ads_results:
        return 0, 0.0

    grouped: dict[tuple[str, str, str], dict] = {}

    for ads in ads_results:
        bulan = str(ads.bulan).strip()
        marketplace = str(ads.marketplace).strip()
        tipe = str(ads.tipe).strip()

        key = (bulan, marketplace, tipe)

        if key not in grouped:
            grouped[key] = {
                "bulan": bulan,
                "marketplace": marketplace,
                "tipe": tipe,
                "shop_id": shop_key,
                "jumlah": 0,
                "total_amount": 0.0,
                "raw_detail": {
                    "aggregated": True,
                    "source_count": 0,
                    "items": [],
                },
            }

        jumlah = int(ads.jumlah or 0)
        total_amount = float(ads.total_amount or 0)

        grouped[key]["jumlah"] += jumlah
        grouped[key]["total_amount"] += total_amount
        grouped[key]["raw_detail"]["source_count"] += 1

        grouped[key]["raw_detail"]["items"].append({
            "bulan_asal": getattr(ads, "bulan", None),
            "jumlah": jumlah,
            "total_amount": total_amount,
        })

    saved_count = 0
    saved_total = 0.0
    kunci_lama = await _kunci_lama_toko_sama(db, next(iter(grouped.values()))["marketplace"], shop_key)

    for item in grouped.values():
        if kunci_lama:
            await db.execute(delete(AdsCost).where(
                AdsCost.bulan == item["bulan"], AdsCost.marketplace == item["marketplace"],
                AdsCost.tipe == item["tipe"], AdsCost.shop_id.in_(kunci_lama)))
        stmt = pg_insert(AdsCost).values(
            bulan=item["bulan"],
            marketplace=item["marketplace"],
            tipe=item["tipe"],
            shop_id=item["shop_id"],
            jumlah=item["jumlah"],
            total_amount=round(item["total_amount"], 2),
            raw_detail=item["raw_detail"],
        )

        stmt = stmt.on_conflict_do_update(
            constraint="uq_ads_cost_bulan",
            set_={
                "jumlah": stmt.excluded.jumlah,
                "total_amount": stmt.excluded.total_amount,
                "raw_detail": stmt.excluded.raw_detail,
                "updated_at": stmt.excluded.updated_at,
            },
        )

        await db.execute(stmt)

        saved_count += 1
        saved_total += abs(float(item["total_amount"] or 0))

    return saved_count, saved_total