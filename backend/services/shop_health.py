"""
Kesehatan toko — Shopee dari API, TikTok dari listing yang dibekukan.

Shopee menyediakan `account_health/get_shop_performance` (rating, metrik vs
target). TikTok TIDAK punya endpoint setara — semua path performance 404 —
sehingga sisi TikTok diturunkan dari jumlah listing berstatus bermasalah, yang
justru sudah terbukti menjadi masalah nyata (13 produk dibekukan).

Disnapshot berkala, bukan dipanggil saat halaman dibuka: API-nya lambat dan
kena rate limit, dan menyimpannya membuat penurunan skor terlihat sebagai tren.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from services.shopee_client import ShopeeClient

logger = get_logger(__name__)


def _lolos(nilai, target: dict | None) -> bool | None:
    if nilai is None or not target or target.get("value") is None:
        return None
    v, batas, cmp = float(nilai), float(target["value"]), target.get("comparator")
    return {"<": v < batas, "<=": v <= batas,
            ">": v > batas, ">=": v >= batas}.get(cmp)


async def snapshot_shopee(db: AsyncSession, shop_id: str) -> dict:
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        r = await client._get("/api/v2/account_health/get_shop_performance", {})
    resp = r.get("response") or {}
    ov = resp.get("overall_performance") or {}

    metrik = []
    for m in resp.get("metric_list") or []:
        nilai = m.get("current_period")
        if nilai is None:
            continue
        metrik.append({
            "nama": m.get("metric_name"),
            "nilai": nilai,
            "target": m.get("target"),
            "lolos": _lolos(nilai, m.get("target")),
        })

    gagal = sum(1 for m in metrik if m["lolos"] is False)
    await db.execute(text("""
      insert into shop_health (marketplace, shop_id, rating, gagal_total, metrik)
      values ('shopee', :shop, :rating, :gagal, cast(:metrik as jsonb))
    """), {"shop": shop_id, "rating": ov.get("rating"),
           "gagal": gagal, "metrik": __import__("json").dumps(metrik)})
    await db.commit()
    return {"rating": ov.get("rating"), "gagal": gagal, "metrik": len(metrik)}


async def ringkas(db: AsyncSession) -> dict:
    row = (await db.execute(text("""
      select rating, gagal_total, metrik, fetched_at
      from shop_health where marketplace = 'shopee'
      order by fetched_at desc limit 1
    """))).first()

    shopee = None
    if row:
        shopee = {
            "rating": float(row.rating) if row.rating is not None else None,
            "gagal": row.gagal_total,
            "metrik": row.metrik or [],
            "diperbarui": row.fetched_at.isoformat() if row.fetched_at else None,
        }

    # TikTok: tidak ada API kesehatan toko, jadi dipakai listing yang dibekukan
    # sebagai penggantinya — itulah gejala yang benar-benar terlihat.
    tt = (await db.execute(text("""
      select status, count(distinct tiktok_product_id) n, sum(stock_qty) unit
      from tiktok_stock_snapshot
      where status in ('FAILED', 'FREEZE', 'PLATFORM_DEACTIVATED')
      group by status order by 2 desc
    """))).all()

    return {
        "shopee": shopee,
        "tiktok": {
            "tanpa_api": True,
            "listing_bermasalah": sum(int(r.n) for r in tt),
            "rincian": [{"status": r.status, "produk": int(r.n),
                         "unit": int(r.unit or 0)} for r in tt],
        },
    }
