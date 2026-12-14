from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import LazadaStockSnapshot
from services.lazada_client import LazadaClient
from services.snapshot_prune import tandai_listing_hilang

logger = get_logger(__name__)


def _to_float(v) -> float | None:
    try:
        f = float(v)
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None


def status_sku(prod: dict, sku: dict) -> str | None:
    """Status tayang satu varian.

    Status SKU tetap "active" walau PRODUKNYA InActive/Suspended — memakainya
    saja membuat listing yang tidak tayang dihitung aktif oleh stok efektif dan
    pengirim stok. Status produk menang bila produknya tidak aktif.
    """
    produk = str(prod.get("status") or "")
    if produk and produk.lower() != "active":
        return produk
    return sku.get("Status") or produk or None


async def _semua_produk(client: LazadaClient) -> list[dict]:
    """Produk "all" + Suspended ("rejected"), tanpa ganda.

    Tanpa yang Suspended, listing itu ditandai TIDAK_ADA seolah terhapus,
    padahal masih ada dan bisa dipulihkan (mis. pindah kategori).
    """
    produk: dict[str, dict] = {}
    for filter_ in (None, "rejected"):
        async for p in client.iter_products(filter_):
            produk.setdefault(str(p.get("item_id") or ""), p)
    return list(produk.values())


async def sync_lazada_inventory(db: AsyncSession, shop_id: str) -> dict:
    client = await LazadaClient.from_db(db, shop_id)
    snapshots: list[dict] = []
    varian_terlihat: dict[str, set[str]] = {}
    async with client:
        # iter_products melempar galat bila satu halaman gagal — tidak pernah
        # menghasilkan daftar terpotong — jadi selesai berarti lengkap.
        for prod in await _semua_produk(client):
            name = (prod.get("attributes") or {}).get("name") or ""
            item_id = str(prod.get("item_id") or "")
            for sku in (prod.get("skus") or []):
                sku_id = str(sku.get("SkuId") or sku.get("ShopSku") or "")
                if not sku_id:
                    continue
                varian_terlihat.setdefault(item_id, set()).add(sku_id)
                snapshots.append({
                    "lazada_sku_id":   sku_id,
                    "lazada_item_id":  str(prod.get("item_id") or ""),
                    "seller_sku":      sku.get("SellerSku") or None,
                    "product_name":    name[:200],
                    "stock_qty":       int(sku.get("quantity") or 0),
                    "stock_available": int(sku.get("Available") or sku.get("quantity") or 0),
                    "price":           _to_float(sku.get("price")),
                    "original_price":  _to_float(sku.get("special_price")) or _to_float(sku.get("price")),
                    "status":          status_sku(prod, sku),
                })

    if not snapshots:
        return {"total_skus": 0, "fetched_at": datetime.now(timezone.utc).isoformat(),
                "note": "KERANGKA / belum ada data"}

    for i in range(0, len(snapshots), 200):
        batch = [{**snap, "shop_id": shop_id} for snap in snapshots[i:i + 200]]
        stmt = pg_insert(LazadaStockSnapshot).values(batch)
        stmt = stmt.on_conflict_do_update(
            index_elements=["lazada_sku_id"],
            set_={
                "shop_id": stmt.excluded.shop_id,
                "lazada_item_id":  stmt.excluded.lazada_item_id,
                "seller_sku":      stmt.excluded.seller_sku,
                "product_name":    stmt.excluded.product_name,
                "stock_qty":       stmt.excluded.stock_qty,
                "stock_available": stmt.excluded.stock_available,
                "price":           stmt.excluded.price,
                "original_price":  stmt.excluded.original_price,
                "status":          stmt.excluded.status,
                "fetched_at":      datetime.now(timezone.utc),
            },
        )
        await db.execute(stmt)
    ditandai_hilang = await tandai_listing_hilang(
        db, LazadaStockSnapshot, shop_id=shop_id,
        kol_listing="lazada_item_id", kol_varian="lazada_sku_id",
        listing_terlihat=set(varian_terlihat), varian_terlihat=varian_terlihat,
    )
    await db.commit()
    return {"total_skus": len(snapshots), "ditandai_tidak_ada": ditandai_hilang,
            "fetched_at": datetime.now(timezone.utc).isoformat()}
