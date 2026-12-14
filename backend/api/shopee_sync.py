from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query
from pydantic import BaseModel
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from config.logging_config import get_logger
from models.models import ApiSyncLog
from services.shopee_sync import sync_shopee_orders, get_connected_shop_ids
from services.galat import pesan_galat

logger = get_logger(__name__)
router = APIRouter(prefix="/api/shopee", tags=["shopee-sync"])

# Menyegarkan stok adalah pekerjaan harian staf gudang, dan endpoint
# inventory/sync tiap kanal memang sudah terdaftar di area OPERASIONAL.
# Selama endpointnya menempel di router superadmin, daftar area itu
# menjanjikan akses yang penjaga role diam-diam cabut — tombol "Perbarui
# stok" akan gagal untuk staf, dan sebabnya tidak kelihatan dari halaman.
router_stok = APIRouter(prefix="/api/shopee", tags=["shopee-stok"])


class SyncRequest(BaseModel):
    shop_id: str
    periode: str


_active_syncs: dict[str, dict] = {}


def _key(shop_id: str, periode: str) -> str:
    return f"shopee_{shop_id}_{periode}"


async def _run_bg(shop_id: str, periode: str):
    from config.database import AsyncSessionLocal as make_session

    k = _key(shop_id, periode)
    _active_syncs[k] = {"status": "running", "started_at": datetime.now(timezone.utc).isoformat()}
    try:
        async with make_session() as db:
            result = await sync_shopee_orders(db=db, shop_id=shop_id, periode=periode)
        _active_syncs[k] = {
            "status":          "success" if result.success else "error",
            "finished_at":     datetime.now(timezone.utc).isoformat(),
            "orders_fetched":  result.orders_fetched,
            "records_saved":   result.records_saved,
            "error":           result.error,
            "steps":           result.steps,
        }
    except Exception as e:
        logger.exception("Shopee bg sync error: %s", e)
        _active_syncs[k] = {
            "status": "error",
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "error": pesan_galat(e),
        }


@router.post("/sync/start")
async def start_sync(
    req: SyncRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    try:
        datetime.strptime(req.periode, "%Y-%m")
    except ValueError:
        raise HTTPException(400, "Format periode harus YYYY-MM, contoh: 2024-01")

    connected = await get_connected_shop_ids(db)
    if req.shop_id not in connected:
        raise HTTPException(
            404,
            f"Shop Shopee {req.shop_id} tidak terhubung atau token expired. "
            "Silakan reconnect dari halaman Koneksi API.",
        )

    k = _key(req.shop_id, req.periode)
    if _active_syncs.get(k, {}).get("status") == "running":
        raise HTTPException(409, f"Sync Shopee {req.shop_id} bulan {req.periode} sedang berjalan.")

    background_tasks.add_task(_run_bg, req.shop_id, req.periode)
    return {"message": f"Sync Shopee dimulai untuk bulan {req.periode}.", "shop_id": req.shop_id, "periode": req.periode}


@router.get("/sync/probe-voucher-pesanan")
async def probe_voucher_pesanan(
    hari: int = Query(30, ge=1, le=90),
    maks: int = Query(600, ge=10, le=2000),
    db: AsyncSession = Depends(get_db),
):
    """Diagnostic HANYA-BACA — beban voucher seller NYATA per pesanan Shopee.

    Order detail membawa `voucher_from_seller` dan `voucher_from_shopee`, jadi
    tidak perlu diperkirakan dari sebaran harga seperti di TikTok. Hanya angka
    agregat (tanpa pembeli/alamat). Pesanan batal tidak dihitung.
    """
    import time as _time

    from services.shopee_client import ShopeeClient

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()

    sampai = int(_time.time())
    sejak = sampai - hari * 86400
    n = n_voucher = 0
    omzet = v_seller = v_shopee = 0.0
    for shop_id in shop_ids:
        client = await ShopeeClient.from_db(db, shop_id)
        await db.commit()
        async with client:
            sn_list: list[str] = []
            async for batch in client.iter_orders(sejak, sampai):
                sn_list.extend(batch)
                if len(sn_list) >= maks:
                    break
            for i in range(0, min(len(sn_list), maks), 50):
                for o in await client.get_order_details(sn_list[i:i + 50]):
                    if any(k in (o.order_status or "").upper() for k in ("CANCEL", "UNPAID", "INVOICE_PENDING")):
                        continue
                    n += 1
                    omzet += sum(it.deal_price * it.quantity for it in o.items)
                    v_seller += o.seller_voucher or 0.0
                    v_shopee += o.platform_voucher or 0.0
                    n_voucher += 1 if (o.seller_voucher or 0) > 0 else 0
    return {
        "pesanan": n, "hari": hari, "toko": len(shop_ids),
        "omzet_deal_price": round(omzet),
        "voucher_seller_total": round(v_seller),
        "voucher_seller_pct_omzet": round(v_seller / omzet * 100, 2) if omzet else None,
        "pesanan_pakai_voucher_seller": n_voucher,
        "porsi_pesanan": round(n_voucher / n, 3) if n else None,
        "rata_voucher_per_pesanan_pakai": round(v_seller / n_voucher) if n_voucher else None,
        "voucher_shopee_total": round(v_shopee),
    }


@router.get("/sync/status")
async def sync_status(shop_id: str = Query(...), periode: str = Query(...)):
    k     = _key(shop_id, periode)
    state = _active_syncs.get(k)
    if not state:
        return {"status": "idle", "shop_id": shop_id, "periode": periode}
    return {"shop_id": shop_id, "periode": periode, **state}


@router.get("/sync/history")
async def sync_history(
    shop_id: str | None = Query(None),
    limit:   int        = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    q = (
        select(ApiSyncLog)
        .where(ApiSyncLog.marketplace == "shopee")
        .order_by(desc(ApiSyncLog.started_at))
        .limit(limit)
    )
    if shop_id:
        q = q.where(ApiSyncLog.shop_id == shop_id)
    rows = (await db.execute(q)).scalars().all()
    return {
        "history": [
            {
                "id":              r.id,
                "shop_id":         r.shop_id,
                "sync_type":       r.sync_type,
                "status":          r.status,
                "periode":         r.periode,
                "started_at":      r.started_at.isoformat() if r.started_at else None,
                "finished_at":     r.finished_at.isoformat() if r.finished_at else None,
                "records_fetched": r.records_fetched,
                "records_saved":   r.records_saved,
                "error_message":   r.error_message,
            }
            for r in rows
        ]
    }


@router.get("/sync/shops")
async def connected_shops(db: AsyncSession = Depends(get_db)):
    shop_ids = await get_connected_shop_ids(db)
    return {"shop_ids": shop_ids, "count": len(shop_ids)}


@router_stok.post("/inventory/sync")
async def trigger_shopee_inventory_sync(
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    from services.shopee_inventory import sync_shopee_inventory
    from config.database import AsyncSessionLocal

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(404, "Tidak ada Shopee shop terhubung")

    async def _bg(shop_id: str):
        try:
            async with AsyncSessionLocal() as bg_db:
                result = await sync_shopee_inventory(bg_db, shop_id)
            logger.info("Shopee inventory sync shop=%s: %s", shop_id, result)
        except Exception as e:
            logger.exception("Shopee inventory sync gagal shop=%s: %s", shop_id, e)

    for sid in shop_ids:
        background_tasks.add_task(_bg, sid)

    return {"triggered": True, "shop_ids": shop_ids}


@router.get("/inventory/status")
async def get_shopee_inventory_status(db: AsyncSession = Depends(get_db)):
    from models.models import ShopeeStockSnapshot
    from sqlalchemy import func

    rows = (await db.execute(
        select(
            func.count().label("total_skus"),
            func.sum(ShopeeStockSnapshot.stock_available).label("total_stock"),
            func.max(ShopeeStockSnapshot.fetched_at).label("last_fetched"),
        )
    )).first()

    last_fetched = rows.last_fetched if rows else None
    return {
        "total_skus":   int(rows.total_skus or 0) if rows else 0,
        "total_stock":  int(rows.total_stock or 0) if rows else 0,
        "last_fetched": last_fetched.isoformat() if last_fetched else None,
        "is_stale":     (
            (datetime.now(timezone.utc) - last_fetched).total_seconds() > 24 * 3600
            if last_fetched else True
        ),
    }
