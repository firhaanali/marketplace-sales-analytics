from __future__ import annotations

import asyncio
from collections import OrderedDict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query, Request
from pydantic import BaseModel
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from config.logging_config import get_logger
from deps.auth import get_client_ip, get_current_user
from deps.staging import tolak_tulis_marketplace_di_staging
from models.models import ApiSyncLog, User
from services.tiktok_sync import sync_tiktok_orders, sync_incremental_tiktok, get_connected_shop_ids
from services.galat import pesan_galat

logger = get_logger(__name__)
router = APIRouter(prefix="/api/tiktok", tags=["tiktok-sync"])

# Menyegarkan stok adalah pekerjaan harian staf gudang, dan endpoint
# inventory/sync tiap kanal memang sudah terdaftar di area OPERASIONAL.
# Selama endpointnya menempel di router superadmin, daftar area itu
# menjanjikan akses yang penjaga role diam-diam cabut — tombol "Perbarui
# stok" akan gagal untuk staf, dan sebabnya tidak kelihatan dari halaman.
router_stok = APIRouter(prefix="/api/tiktok", tags=["tiktok-stok"])

# Cetak resi dipisah ke routernya sendiri karena HAK AKSESNYA berbeda.
# Router di atas berisi pemicu sinkron dan probe — itu pekerjaan superadmin.
# Mencetak resi adalah pekerjaan harian staf gudang, dan `/api/tiktok/resi/`
# memang sudah terdaftar di area OPERASIONAL — tapi selama endpointnya
# menempel di router superadmin, staf tetap ditolak. Daftar area menjanjikan
# akses yang penjaga role diam-diam cabut; ketahuannya baru saat staf mencoba
# mencetak.
router_resi = APIRouter(prefix="/api/tiktok", tags=["tiktok-resi"])


class SyncRequest(BaseModel):
    shop_id: str
    periode: str


class SyncResponse(BaseModel):
    message: str
    shop_id: str
    periode: str


_MAX_ACTIVE_SYNCS = 50


class _BoundedSyncs(OrderedDict):
    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        super().move_to_end(key)
        while len(self) > _MAX_ACTIVE_SYNCS:
            oldest_key = next(iter(self))
            super().__delitem__(oldest_key)


_active_syncs: dict[str, dict] = _BoundedSyncs()


def _sync_key(shop_id: str, periode: str) -> str:
    return f"{shop_id}_{periode}"


async def _run_sync_bg(shop_id: str, periode: str):
    from config.database import AsyncSessionLocal as async_session_maker

    key = _sync_key(shop_id, periode)
    _active_syncs[key] = {"status": "running", "started_at": datetime.now(timezone.utc).isoformat()}

    try:
        async with async_session_maker() as db:
            result = await sync_tiktok_orders(
                db=db,
                shop_id=shop_id,
                periode=periode,
            )

        _active_syncs[key] = {
            "status": "success" if result.success else "error",
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "orders_fetched": result.orders_fetched,
            "records_saved": result.records_saved,
            "error": result.error,
            "steps": result.steps,
        }

    except Exception as e:
        logger.exception("Background sync error: %s", e)
        _active_syncs[key] = {
            "status": "error",
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "error": pesan_galat(e),
        }


@router.post("/sync/start", response_model=SyncResponse)
async def start_sync(
    req: SyncRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    try:
        datetime.strptime(req.periode, "%Y-%m")
    except ValueError:
        raise HTTPException(status_code=400, detail="Format periode harus YYYY-MM, contoh: 2024-01")

    connected = await get_connected_shop_ids(db)
    if req.shop_id not in connected:
        raise HTTPException(
            status_code=404,
            detail=f"Shop {req.shop_id} tidak terhubung atau token sudah expired. "
                   "Silakan reconnect dari halaman Koneksi API.",
        )

    key = _sync_key(req.shop_id, req.periode)
    if _active_syncs.get(key, {}).get("status") == "running":
        raise HTTPException(
            status_code=409,
            detail=f"Sync untuk shop {req.shop_id} bulan {req.periode} sedang berjalan.",
        )

    background_tasks.add_task(_run_sync_bg, req.shop_id, req.periode)

    logger.info("Sync started: shop=%s periode=%s", req.shop_id, req.periode)

    return SyncResponse(
        message=f"Sync dimulai untuk bulan {req.periode}. Cek status di /api/tiktok/sync/status.",
        shop_id=req.shop_id,
        periode=req.periode,
    )


@router.get("/sync/status")
async def sync_status(
    shop_id: str = Query(...),
    periode: str = Query(...),
):
    key = _sync_key(shop_id, periode)
    state = _active_syncs.get(key)

    if not state:
        return {"status": "idle", "shop_id": shop_id, "periode": periode}

    return {"shop_id": shop_id, "periode": periode, **state}


@router.get("/sync/history")
async def sync_history(
    shop_id: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    query = select(ApiSyncLog).where(
        ApiSyncLog.marketplace == "tiktok"
    ).order_by(desc(ApiSyncLog.started_at)).limit(limit)

    if shop_id:
        query = query.where(ApiSyncLog.shop_id == shop_id)

    rows = (await db.execute(query)).scalars().all()

    return {
        "history": [
            {
                "id":               r.id,
                "shop_id":          r.shop_id,
                "sync_type":        r.sync_type,
                "status":           r.status,
                "periode":          r.periode,
                "started_at":       r.started_at.isoformat() if r.started_at else None,
                "finished_at":      r.finished_at.isoformat() if r.finished_at else None,
                "records_fetched":  r.records_fetched,
                "records_saved":    r.records_saved,
                "error_message":    r.error_message,
                # Meta berisi by_source + diagnostic per endpoint (Voucher/Campaign)
                # → krusial untuk debug endpoint discovery & finalize mapping.
                "meta":             r.meta,
            }
            for r in rows
        ]
    }


@router.post("/sync/incremental")
async def start_incremental_sync(
    shop_id: str = Query(...),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_db),
):
    connected = await get_connected_shop_ids(db)
    if shop_id not in connected:
        raise HTTPException(status_code=404, detail=f"Shop {shop_id} tidak terhubung.")

    key = f"{shop_id}_incremental"
    if _active_syncs.get(key, {}).get("status") == "running":
        raise HTTPException(status_code=409, detail="Incremental sync sedang berjalan.")

    async def _run():
        from config.database import AsyncSessionLocal as make_session
        _active_syncs[key] = {"status": "running", "started_at": datetime.now(timezone.utc).isoformat()}
        try:
            async with make_session() as db2:
                result = await sync_incremental_tiktok(db=db2, shop_id=shop_id)
            _active_syncs[key] = {
                "status":        "success" if result.success else "error",
                "finished_at":   datetime.now(timezone.utc).isoformat(),
                "orders_fetched": result.orders_fetched,
                "records_saved": result.records_saved,
                "error":         result.error,
                "steps":         result.steps,
            }
        except Exception as e:
            logger.exception("Incremental sync error: %s", e)
            _active_syncs[key] = {"status": "error", "error": pesan_galat(e), "finished_at": datetime.now(timezone.utc).isoformat()}

    background_tasks.add_task(_run)
    return {"message": f"Incremental sync dimulai untuk shop {shop_id}.", "shop_id": shop_id}


@router.get("/sync/shops")
async def connected_shops(db: AsyncSession = Depends(get_db)):
    shop_ids = await get_connected_shop_ids(db)
    return {"shop_ids": shop_ids, "count": len(shop_ids)}


@router.get("/sync/probe-promotion-products")
async def probe_promotion_products(
    activity_id: str = Query(..., description="ID activity TikTok untuk di-probe"),
    db: AsyncSession = Depends(get_db),
):
    from services.tiktok_client import TikTokClient
    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(404, "Tidak ada shop terhubung")
    shop_id = shop_ids[0]
    await db.commit()

    client = await TikTokClient.from_db(db, shop_id)
    await db.commit()

    items: list[dict] = []
    async with client:
        async for item in client.iter_promotion_products(activity_id):
            items.append(item)
            if len(items) >= 5:
                break

    return {
        "activity_id": activity_id,
        "diagnostic": getattr(client, "product_diag", {}),
        "sample_items": items,
    }


@router_stok.post("/inventory/sync")
async def trigger_inventory_sync(
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    from services.tiktok_inventory import sync_tiktok_inventory
    from config.database import AsyncSessionLocal

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(404, "Tidak ada shop terhubung")

    async def _bg(shop_id: str):
        try:
            async with AsyncSessionLocal() as bg_db:
                result = await sync_tiktok_inventory(bg_db, shop_id)
            logger.info("Inventory sync shop=%s: %s", shop_id, result)
        except Exception as e:
            logger.exception("Inventory sync gagal shop=%s: %s", shop_id, e)

    for sid in shop_ids:
        background_tasks.add_task(_bg, sid)

    return {"triggered": True, "shop_ids": shop_ids, "note": "Sync berjalan di background, cek status via /inventory/status"}


@router.get("/inventory/probe")
async def probe_product_search(db: AsyncSession = Depends(get_db)):
    import traceback
    diag: dict = {}
    try:
        from services.tiktok_inventory import _fetch_all_products, _fetch_product_detail
        from services.tiktok_client import TikTokClient as _TikTokClient
        shop_ids = await get_connected_shop_ids(db)
        if not shop_ids:
            return {"error": "No shop"}
        shop_id = shop_ids[0]
        diag["shop_id"] = shop_id
        await db.commit()

        client = await _TikTokClient.from_db(db, shop_id)
        await db.commit()

        async with client:
            products = await _fetch_all_products(client)
            diag["total_products"] = len(products)
            diag["sample_product_keys"] = list(products[0].keys()) if products else []
            diag["sample_product"] = products[0] if products else None
            if products:
                first_id = str(products[0].get("id") or products[0].get("product_id") or "")
                if first_id:
                    diag["first_product_id"] = first_id
                    detail = await _fetch_product_detail(client, first_id)
                    diag["sample_detail_keys"] = list(detail.keys()) if detail else []
                    diag["sample_detail"] = detail
    except Exception as e:
        diag["error"] = f"{type(e).__name__}: {e}"
        diag["traceback"] = traceback.format_exc()[:1500]
    return diag


@router.get("/inventory/status")
async def get_inventory_status(db: AsyncSession = Depends(get_db)):
    from models.models import TikTokStockSnapshot
    from sqlalchemy import func

    rows = (await db.execute(
        select(
            func.count().label("total_skus"),
            func.sum(TikTokStockSnapshot.stock_available).label("total_stock"),
            func.max(TikTokStockSnapshot.fetched_at).label("last_fetched"),
        )
    )).first()

    by_stock_band = (await db.execute(
        select(
            func.count(TikTokStockSnapshot.tiktok_sku_id).label("count"),
        )
    )).first()
    _ = by_stock_band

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


@router.get("/sync/campaign")
async def campaign_tiktok(db: AsyncSession = Depends(get_db)):
    """Read-only: platform campaigns open to the shop, the ones it joined, and registrations awaiting the owner."""
    from services import tiktok_campaign
    from services.tiktok_client import TikTokClient

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(404, "Tidak ada toko TikTok terhubung")
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()
    try:
        async with client:
            data = await tiktok_campaign.muat(client)
            await tiktok_campaign.nilai_menunggu(db, client, data)
    except ValueError as e:
        raise HTTPException(502, f"Campaign TikTok tidak terbaca: {pesan_galat(e)[:300]}")
    await tiktok_campaign.beri_nama(db, data["menunggu"])
    return data


@router.get("/sync/campaign/{campaign_id}/produk")
async def campaign_tiktok_produk(campaign_id: str, db: AsyncSession = Depends(get_db)):
    """Read-only: the shop's product registrations in one PRODUCT campaign and their review status."""
    from services import tiktok_campaign
    from services.tiktok_client import TikTokClient

    if not campaign_id.isdigit() or len(campaign_id) > 19:
        raise HTTPException(422, "ID campaign tidak valid")
    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(404, "Tidak ada toko TikTok terhubung")
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()
    try:
        async with client:
            data = await tiktok_campaign.produk(client, campaign_id)
    except ValueError as e:
        raise HTTPException(502, f"Produk campaign tidak terbaca: {pesan_galat(e)[:300]}")
    await tiktok_campaign.beri_nama(db, data["produk"])
    return data


@router.get("/sync/campaign/{campaign_id}/pendaftaran/{registration_id}/sku")
async def campaign_tiktok_sku_mentah(campaign_id: str, registration_id: str, db: AsyncSession = Depends(get_db)):
    """Read-only probe: TikTok's raw answer for one registration's SKUs (first page), to check what it returns."""
    from services.tiktok_campaign import V
    from services.tiktok_client import TikTokClient

    if not (campaign_id.isdigit() and registration_id.isdigit()):
        raise HTTPException(422, "ID tidak valid")
    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(404, "Tidak ada toko TikTok terhubung")
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()
    hasil = {}
    async with client:
        for nama, path, params in (
            ("sku", f"{V}/product_campaigns/{campaign_id}/registrations/{registration_id}/skus", {"page_size": 20}),
            ("pendaftaran_menunggu", f"{V}/product_campaigns/{campaign_id}/registrations",
             {"registration_view": "PENDING_CONFIRMATION", "page_size": 20}),
        ):
            try:
                hasil[nama] = {"status": "ok", "data": await client._get(path, params)}
            except ValueError as e:
                hasil[nama] = {"status": "galat", "pesan": pesan_galat(e)[:300]}
    return hasil


@router.get("/sync/probe-activity-types")
async def probe_activity_types(
    statuses: str = Query("ONGOING,UPCOMING,NOT_START,ENDED",
                          description="Status yang dicari, dipisah koma"),
    per_status: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """Diagnostic HANYA-BACA — rekap `activity_type` promosi yang ada di toko.

    Latar: otomasi membuat `FIXED_PRICE`, yang di Seller Center tampil sebagai
    "Diskon produk", BUKAN "Seller flash sale". Endpoint ini menjawab satu
    pertanyaan: nama tipe apa yang TikTok pakai untuk "Seller flash sale" yang
    dibuat manual oleh user? Tanpa itu, memindahkan otomasi ke tipe lain cuma
    tebakan.

    `iter_promotions` tidak dipakai karena ia mengunci status ke
    ONGOING+UPCOMING, sedangkan flash sale manual yang jadi pembanding
    berstatus ENDED.

    POST ke `/activities/search` adalah operasi BACA — tidak membuat,
    mengubah, atau menonaktifkan apa pun.
    """
    from services.tiktok_client import TikTokClient

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(404, "Tidak ada shop terhubung")
    shop_id = shop_ids[0]
    await db.commit()

    client = await TikTokClient.from_db(db, shop_id)
    await db.commit()

    per_tipe: dict[str, dict] = {}
    galat: list[dict] = []
    total = 0

    async with client:
        for status in [s.strip().upper() for s in statuses.split(",") if s.strip()]:
            try:
                data = await client._post(
                    "/promotion/202309/activities/search",
                    payload={"status": status, "page_size": per_status},
                )
            except Exception as e:
                galat.append({"status": status, "error": pesan_galat(e)[:300]})
                continue

            items = (data.get("activities") or data.get("activity_list")
                     or data.get("promotions") or data.get("promotion_list") or [])
            for it in items:
                if not isinstance(it, dict):
                    continue
                total += 1
                tipe = (it.get("activity_type") or it.get("promotion_type")
                        or it.get("type") or "(tidak disebut)")
                ringkas = per_tipe.setdefault(tipe, {"jumlah": 0, "contoh_judul": []})
                ringkas["jumlah"] += 1
                judul = it.get("title") or it.get("name") or "(tanpa judul)"
                if len(ringkas["contoh_judul"]) < 5:
                    ringkas["contoh_judul"].append({
                        "judul": judul,
                        # Status ASLI item, bukan status yang diminta. Versi
                        # pertama mencatat `status` (parameter kueri) sehingga
                        # keluarannya hanya memantulkan pertanyaan dan tidak
                        # bisa dipakai mendiagnosis apa pun.
                        "status": it.get("status") or it.get("activity_status") or "(?)",
                        "status_dicari": status,
                        "id": it.get("id") or it.get("activity_id"),
                    })

    # Judul buatan otomasi diawali "Flash Sale DD/MM"; kalau tipe yang sama
    # juga memuat judul lain, berarti tipe itu dipakai bersama promo manual.
    import re
    pola_otomasi = re.compile(r"^Flash Sale \d\d/\d\d")
    for tipe, v in per_tipe.items():
        v["ada_judul_otomasi"] = any(pola_otomasi.match(c["judul"]) for c in v["contoh_judul"])

    return {
        "shop_id": shop_id,
        "total_activity_terbaca": total,
        "per_tipe": per_tipe,
        "galat": galat,
        "catatan": (
            "Cari tipe yang judulnya BUKAN 'Flash Sale DD/MM', itulah tipe "
            "yang dipakai Seller flash sale manual. Kalau semua tipe yang "
            "muncul hanya FIXED_PRICE, berarti flash sale manual tidak "
            "terbaca lewat endpoint ini dan jalur API memang buntu."
        ),
    }


@router.get("/sync/produk-terkunci-promo")
async def produk_terkunci(db: AsyncSession = Depends(get_db)):
    """Diagnostic HANYA-BACA — produk yang sedang dipegang promo lain.

    Terutama `SmartAuto_*` (Smart Growth) milik TikTok, yang memasukkan produk
    tanpa persetujuan seller. Satu produk hanya boleh ikut SATU promo, jadi
    daftar ini sekaligus menjelaskan produk mana yang TIDAK bisa diikutkan
    flash sale — dan inilah yang dipakai `build_tiktok_flash_sale` untuk
    menyaring di muka.
    """
    from sqlalchemy import select as _select
    from models.models import TikTokStockSnapshot
    from services.tiktok_flash import produk_terkunci_promo

    peta = await produk_terkunci_promo(db, hanya_smart=False)
    snap = (await db.execute(
        _select(TikTokStockSnapshot.tiktok_product_id, TikTokStockSnapshot.product_name)
    )).all()
    nama = {str(p): (n or "") for p, n in snap if p}

    baris = []
    for pid, promos in peta.items():
        # Pakai pola yang sama dengan penyaring build, supaya tabel ini dan
        # perilaku nyatanya tidak berbeda. `_smart` ikut karena "Beli Banyak
        # Lebih Hemat ... _smart" terbukti juga memblokir (Ixora, 11 Okt 2026).
        from services.tiktok_flash import POLA_PROMO_SMART
        smart = [p for p in promos if POLA_PROMO_SMART.search(p)]
        baris.append({
            "produk": nama.get(pid) or "(tidak ada di snapshot)",
            "tiktok_product_id": pid,
            "smart_growth": bool(smart),
            "promo": promos,
        })
    baris.sort(key=lambda b: (not b["smart_growth"], b["produk"]))

    return {
        "total_produk_terkunci": len(baris),
        "terkunci_smart_growth": sum(1 for b in baris if b["smart_growth"]),
        "terkunci_promo_lain": sum(1 for b in baris if not b["smart_growth"]),
        "produk": baris,
    }


@router.get("/sync/stok-mentah")
async def stok_mentah(
    q: str = Query(..., description="Cari seller_sku, mis. Melati"),
    db: AsyncSession = Depends(get_db),
):
    """Diagnostic HANYA-BACA — angka stok MENTAH dari snapshot TikTok & Shopee.

    `/report/inventory-status` hanya menampilkan `stock_available`, yang dihitung
    `max(0, stock_qty - stock_committed)`. Nol di sana karena itu ambigu: bisa
    berarti stoknya memang habis, ATAU stoknya ada tapi seluruhnya ter-reserve
    (pesanan berjalan, atau dikunci promo). Dua sebab itu butuh tindakan yang
    sama sekali berbeda, jadi angka mentahnya perlu terbaca.

    Dipakai menelusuri Melati Broken White 12 Okt 2026: BigSeller melaporkan 16
    & 11 tersedia dan pemetaannya lengkap ke dua kanal, tapi TikTok menampilkan 0.
    """
    from sqlalchemy import select as _select
    from models.models import TikTokStockSnapshot, ShopeeStockSnapshot

    tt = (await db.execute(
        _select(TikTokStockSnapshot).where(TikTokStockSnapshot.seller_sku.ilike(f"%{q}%"))
    )).scalars().all()
    sh = (await db.execute(
        _select(ShopeeStockSnapshot).where(ShopeeStockSnapshot.seller_sku.ilike(f"%{q}%"))
    )).scalars().all()

    return {
        "tiktok": [{
            "seller_sku": r.seller_sku,
            "sku_id": r.tiktok_sku_id,
            "qty": r.stock_qty,
            "committed": r.stock_committed,
            "available": r.stock_available,
            "status": r.status,
            "audit": (r.audit_reasons or "")[:120] or None,
            "fetched_at": r.fetched_at.isoformat() if r.fetched_at else None,
        } for r in tt],
        "shopee": [{
            "seller_sku": r.seller_sku,
            "model_id": r.shopee_model_id,
            # item_id diperlukan untuk mencocokkan dengan flash sale Shopee:
            # `get_shop_flash_sale_items` mengembalikan `item_info` yang TIDAK
            # memuat model_id, jadi pencocokan hanya mungkin lewat item_id.
            "item_id": r.shopee_item_id,
            "qty": r.stock_qty,
            "reserved": r.stock_reserved,
            "available": r.stock_available,
            "status": r.status,
            "fetched_at": r.fetched_at.isoformat() if r.fetched_at else None,
        } for r in sh],
    }


@router.get("/sync/probe-analytics")
async def probe_analytics(
    hari: int = Query(7, ge=1, le=30),
    db: AsyncSession = Depends(get_db),
):
    """Diagnostic HANYA-BACA — jalur mana dari Analytics API yang hidup.

    Analytics memakai token dan kredensial aplikasi utama.

    Jalur endpoint TIDAK ditebak lalu dipakai. Riwayat proyek ini jelas soal
    itu — penelusuran campaign dulu menguji 7 bentuk path × 4 versi dan
    semuanya balas 404. Jadi kandidat diuji dulu dengan GET, hasilnya dicatat,
    baru yang hidup diimplementasikan.

    Semua panggilan read-only. Tidak ada yang dibuat, diubah, atau dihapus.
    """
    from datetime import date, timedelta as _td
    from services.tiktok_client import TikTokClient

    from sqlalchemy import select as _select
    from models.models import OAuthToken

    shop_id = (await db.execute(
        _select(OAuthToken.shop_id).where(
            OAuthToken.marketplace == "tiktok",
            OAuthToken.is_active == True,  # noqa: E712
        ).limit(1)
    )).scalar_one_or_none()
    if not shop_id:
        return {
            "status": "belum_terotorisasi",
            "error": "Tidak ada token aktif untuk marketplace 'tiktok'",
            "langkah": ("Buka /api/tiktok/oauth/auth di browser untuk "
                        "mengotorisasi app utama ke toko."),
        }
    await db.commit()

    try:
        client = await TikTokClient.from_db(db, shop_id, app="main")
    except Exception as e:
        return {
            "status": "belum_terotorisasi",
            "error": pesan_galat(e)[:300],
            "langkah": ("Buka /api/tiktok/oauth/auth di browser untuk "
                        "mengotorisasi app utama ke toko."),
        }
    await db.commit()

    akhir = date.today()
    mulai = akhir - _td(days=hari)
    rentang = {"start_date_ge": mulai.isoformat(), "end_date_lt": akhir.isoformat()}

    kandidat = [
        ("shop performance", "/analytics/202405/shop/performance", rentang),
        ("shop performance 202406", "/analytics/202406/shop/performance", rentang),
        ("produk performance", "/analytics/202405/shop_products/performance", rentang),
        ("produk performance 202409", "/analytics/202409/shop_products/performance", rentang),
        ("sku performance", "/analytics/202409/shop_skus/performance", rentang),
        ("video performance", "/analytics/202409/shop_videos/performance", rentang),
    ]

    hasil = []
    async with client:
        for nama, path, params in kandidat:
            try:
                data = await client._get(path, params)
                isi = data if isinstance(data, dict) else {}
                hasil.append({"nama": nama, "path": path, "status": "HIDUP",
                              "kunci": list(isi.keys())[:8],
                              "cuplikan": str(isi)[:300]})
            except Exception as e:
                hasil.append({"nama": nama, "path": path, "status": "gagal",
                              "error": pesan_galat(e)[:200]})

    hidup = [h for h in hasil if h["status"] == "HIDUP"]
    return {
        "status": "ok",
        "shop_id": shop_id,
        "rentang": rentang,
        "hidup": len(hidup),
        "dicoba": len(hasil),
        "hasil": hasil,
    }


@router.get("/sync/probe-retur")
async def probe_retur(
    hari: int = Query(90, ge=1, le=365),
    app: str = Query("main", description="main | analytics, app mana yang dipakai"),
    db: AsyncSession = Depends(get_db),
):
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    if app == "analytics":
        from sqlalchemy import select as _sel
        from models.models import OAuthToken as _OT
        sid = (await db.execute(
            _sel(_OT.shop_id).where(_OT.marketplace == "tiktok",
                                    _OT.is_active == True).limit(1)  # noqa: E712
        )).scalar_one_or_none()
        shop_ids = [sid] if sid else []
    else:
        shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi", "marketplace": "tiktok", "app": app}
    await db.commit()

    sekarang = int(_dt.now(_tz.utc).timestamp())
    sejak = int((_dt.now(_tz.utc) - _td(days=hari)).timestamp())

    client = await TikTokClient.from_db(
        db, shop_ids[0], app=("analytics" if app == "analytics" else "main"))
    await db.commit()

    hasil = []
    async with client:
        for ver in ("202309",):
            path = f"/return_refund/{ver}/returns/search"
            body = {"create_time_ge": sejak, "create_time_lt": sekarang}
            try:
                data = await client._post(path, body, {"page_size": 20})
                daftar = (data or {}).get("return_orders") or (data or {}).get("returns") or []
                contoh = daftar[0] if daftar else {}
                # Field foto tidak muncul di tingkat atas. Kandidat
                # berikutnya ada di dalam `return_line_items` — dibuka utuh
                # di sini supaya tidak perlu menebak bentuknya.
                rli = (contoh or {}).get("return_line_items") or []
                hasil.append({"nama": "return_line_items (isi utuh)",
                              "status": "HIDUP" if rli else "kosong",
                              "jumlah": len(rli),
                              "field": sorted(rli[0].keys()) if rli and isinstance(rli[0], dict) else [],
                              "cuplikan": str(rli[:2])[:900]})
                hasil.append({"nama": f"returns/search {ver}", "path": path,
                              "metode": "POST (kueri, read-only)", "status": "HIDUP",
                              "jumlah": len(daftar),
                              "field_satu_baris": sorted(contoh.keys()) if isinstance(contoh, dict) else [],
                              "ada_alasan": [k for k in (contoh or {}) if "reason" in k.lower()],
                              "ada_gambar": [k for k in (contoh or {}) if "image" in k.lower() or "photo" in k.lower()]})
                rid = None
                if isinstance(contoh, dict):
                    rid = contoh.get("return_id") or contoh.get("return_order_id")
                if rid:
                    for sub in (f"/return_refund/{ver}/returns/{rid}/records",):
                        try:
                            d2 = await client._get(sub, {})
                            rec = (d2 or {}).get("records") or []
                            hasil.append({"nama": "returns/records", "path": sub,
                                          "metode": "GET", "status": "HIDUP",
                                          "kunci": list((d2 or {}).keys())[:12],
                                          "field_record": sorted(rec[0].keys()) if rec and isinstance(rec[0], dict) else [],
                                          "ada_gambar_di_record": sorted({k for r in rec if isinstance(r, dict)
                                                                          for k in r
                                                                          if "image" in k.lower() or "photo" in k.lower()}),
                                          "cuplikan": str(d2)[:1200]})
                        except Exception as e:
                            hasil.append({"nama": "returns/records", "path": sub,
                                          "status": "gagal", "error": pesan_galat(e)[:200]})
            except Exception as e:
                hasil.append({"nama": f"returns/search {ver}", "path": path,
                              "status": "gagal", "error": pesan_galat(e)[:200]})

    hidup = [h for h in hasil if h.get("status") == "HIDUP"]
    return {"status": "ok", "marketplace": "tiktok", "app": app,
            "shop_id": shop_ids[0],
            "hidup": len(hidup), "dicoba": len(hasil), "hasil": hasil}


@router.get("/sync/probe-voucher-pesanan")
async def probe_voucher_pesanan(
    hari: int = Query(30, ge=1, le=90),
    maks: int = Query(300, ge=10, le=1000),
    db: AsyncSession = Depends(get_db),
):
    """Diagnostic HANYA-BACA — field diskon/voucher apa yang dikirim TikTok per pesanan.

    Hanya angka agregat per nama field (tanpa pembeli/alamat). Field tidak
    ditebak: setiap isian numerik di `payment` dan `line_items` dijumlahkan.
    """
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()

    sejak = int((_dt.now(_tz.utc) - _td(days=hari)).timestamp())
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()

    def _angka(v):
        try:
            return float(v) if isinstance(v, (str, int, float)) and not isinstance(v, bool) else None
        except ValueError:
            return None

    payment: dict[str, dict] = {}
    item: dict[str, dict] = {}
    harga_sku: dict[str, list[float]] = {}
    n = 0
    async with client:
        sampai = int(_dt.now(_tz.utc).timestamp())
        async for order in client.iter_orders(from_ts=sejak, to_ts=sampai):
            if "CANCEL" in (order.order_status or "").upper():
                continue
            n += 1
            raw = order.raw or {}
            for k, v in (raw.get("payment") or {}).items():
                a = _angka(v)
                if a is not None:
                    d = payment.setdefault(k, {"total": 0.0, "pesanan_berisi": 0})
                    d["total"] += a
                    d["pesanan_berisi"] += 1 if a else 0
            for li in raw.get("line_items") or []:
                _h = _angka(li.get("sale_price"))
                if _h:
                    _h += _angka(li.get("platform_discount")) or 0.0   # subsidi platform bukan beban seller
                    harga_sku.setdefault(f"{li.get('product_id')}:{li.get('sku_id')}", []).append(_h)
                for k, v in li.items():
                    a = _angka(v)
                    if a is not None and k not in ("quantity",):
                        d = item.setdefault(k, {"total": 0.0, "baris_berisi": 0})
                        d["total"] += a
                        d["baris_berisi"] += 1 if a else 0
            if n >= maks:
                break
    unit = turun = 0
    ref_total = celah = 0.0
    for harga in harga_sku.values():
        if len(harga) < 5:
            continue
        urut = sorted(harga)
        ref = urut[int(len(urut) * 0.75)]
        for h in harga:
            unit += 1
            ref_total += ref
            if h < ref * 0.97:
                turun += 1
                celah += ref - h
    sebaran = {"unit_dinilai": unit, "unit_di_bawah_acuan_3pct": turun,
               "porsi_unit": round(turun / unit, 3) if unit else None,
               "celah_pct_omzet": round(celah / ref_total * 100, 2) if ref_total else None}
    return {"pesanan": n, "hari": hari, "payment": payment, "line_items": item,
            "sebaran_harga": sebaran}


@router.get("/sync/probe-harga-pesanan")
async def probe_harga_pesanan(order_id: str = Query(..., min_length=5, max_length=40),
                              db: AsyncSession = Depends(get_db)):
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    def _ambil(d: dict) -> dict:
        return {k: v for k, v in d.items()
                if not isinstance(v, (dict, list)) and not any(x in k for x in ("buyer", "recipient", "address", "phone", "name_"))
                and (isinstance(v, (int, float)) or k.endswith(("price", "discount", "amount", "fee", "_id", "type", "status"))
                     or "promotion" in k or "voucher" in k or "campaign" in k)}

    for sid in await get_connected_shop_ids(db):
        client = await TikTokClient.from_db(db, sid)
        async with client:
            orders = await client.get_order_details([order_id])
        if orders:
            raw = orders[0].raw or {}
            return {"payment": _ambil(raw.get("payment") or {}),
                    "line_items": [{**_ambil(li), "sku": li.get("seller_sku"),
                                    "item_tax": None} for li in raw.get("line_items") or []]}
    raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan di toko terhubung.")


@router.get("/retur/probe-aksi")
async def probe_aksi_retur(return_id: str = Query(..., min_length=5, max_length=40),
                           db: AsyncSession = Depends(get_db)):
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    hasil: dict = {}
    for sid in await get_connected_shop_ids(db):
        client = await TikTokClient.from_db(db, sid)
        async with client:
            try:
                d = await client._post("/return_refund/202309/returns/search", {"return_ids": [return_id]},
                                       {"page_size": 1})
                r = ((d or {}).get("return_orders") or [{}])[0]
                hasil["retur"] = {k: v for k, v in r.items()
                                  if k in ("return_id", "return_status", "return_type", "role", "arbitration_status",
                                           "seller_next_action_response", "return_method", "shipment_type",
                                           "can_buyer_keep_item", "handover_method")
                                  or "next_action" in k or "deadline" in k or "status" in k}
                hasil["kunci_retur"] = sorted(r.keys())
            except Exception as e:  # noqa: BLE001
                hasil["galat_retur"] = str(e)[:300]
            try:
                hasil["alasan_tolak"] = await client._get("/return_refund/202309/reject_reasons",
                                                          {"return_or_cancel_id": return_id})
            except Exception as e:  # noqa: BLE001
                hasil["galat_alasan"] = str(e)[:300]
        if hasil.get("retur"):
            break
    return hasil


@router.get("/sync/probe-waktu-order")
async def probe_waktu_order(
    hari: int = Query(14, ge=1, le=120),
    status: str | None = Query(None, description="mis. DELIVERED / COMPLETED"),
    db: AsyncSession = Depends(get_db),
):
    """Diagnostic HANYA-BACA — stempel waktu apa yang dikirim TikTok per pesanan.

    `tiktok_sync` tidak pernah mengisi `delivered_time`, `shipped_time`,
    `cancelled_time`, atau `rts_time`; kolom itu hanya terisi dari upload
    Excel manual. Akibatnya setiap deteksi yang bersandar pada "barang sudah
    sampai" buta untuk seluruh data hasil sync — bukan salah, tapi sunyi,
    yang lebih berbahaya.

    Field mana yang tersedia TIDAK ditebak: dibaca dari `raw` pesanan nyata,
    dicatat, baru dipetakan.
    """
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()

    sejak = int((_dt.now(_tz.utc) - _td(days=hari)).timestamp())
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()

    contoh, kunci_waktu, per_status = [], {}, {}
    async with client:
        n = 0
        sampai = int(_dt.now(_tz.utc).timestamp())
        async for order in client.iter_orders(from_ts=sejak, to_ts=sampai,
                                              order_status=status):
            n += 1
            raw = order.raw or {}
            st = order.order_status
            per_status[st] = per_status.get(st, 0) + 1
            for k, v in raw.items():
                if not isinstance(v, (int, float)) or isinstance(v, bool):
                    continue
                if "time" in k.lower() and 1577836800 < float(v) < 4102444800:
                    kunci_waktu.setdefault(k, 0)
                    kunci_waktu[k] += 1
            if len(contoh) < 3:
                # Hasil PEMETAAN ikut ditampilkan, bukan hanya raw-nya.
                # Kolom batas kirim tetap kosong setelah sinkron ulang padahal
                # raw jelas membawanya — tanpa melihat apa yang dihasilkan
                # _order_to_rows, tidak bisa dibedakan antara pemetaan yang
                # tidak jalan dan penulisan ke DB yang tidak jalan.
                try:
                    from services.tiktok_sync import _order_to_rows
                    baris = _order_to_rows(order, None)
                    dipetakan = {k: (v.isoformat() if hasattr(v, "isoformat") else v)
                                 for k, v in (baris[0] if baris else {}).items()
                                 if k in ("shipping_due_time", "cancel_sla_time",
                                          "rts_time", "shipped_time",
                                          "delivered_time", "order_item_key")}
                except Exception as e:
                    dipetakan = {"error": f"{type(e).__name__}: {str(e)[:150]}"}
                contoh.append({
                    "order_id": order.order_id,
                    "status": st,
                    "field_waktu": {k: v for k, v in raw.items()
                                    if "time" in k.lower()},
                    "dipetakan": dipetakan,
                })
            if n >= 60:
                break

    return {
        "status": "ok",
        "filter_status": status,
        "order_diperiksa": n,
        "per_status": per_status,
        "field_waktu_terisi": dict(sorted(kunci_waktu.items(), key=lambda x: -x[1])),
        "contoh": contoh,
        "catatan": ("`field_waktu_terisi` = berapa pesanan yang BENAR-BENAR "
                    "mengisi field itu, bukan sekadar field yang ada."),
    }


@router.get("/sync/probe-asal-pesanan")
async def probe_asal_pesanan(hari: int = Query(14, ge=1, le=60), maks: int = Query(150, ge=10, le=1500),
                             db: AsyncSession = Depends(get_db)):
    """READ-ONLY: does an order say whether it was placed on Tokopedia or TikTok?

    Returns every top-level field NAME seen, and value counts ONLY for fields whose name looks like an
    origin/channel/type flag (never buyer, address or other personal fields)."""
    import re
    from datetime import datetime as _dt, timezone as _tz
    from services.tiktok_client import TikTokClient

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    pola = re.compile(r"channel|source|platform|tokopedia|marketplace|order_type|biz|scene|traffic|^is_|_type$", re.I)
    pribadi = re.compile(r"buyer|recipient|address|phone|name|email|message|note|tracking|user", re.I)
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()
    kunci: dict[str, int] = {}
    nilai: dict[str, dict[str, int]] = {}
    n = 0
    sampai = int(_dt.now(_tz.utc).timestamp())
    async with client:
        async for order in client.iter_orders(from_ts=sampai - hari * 86400, to_ts=sampai):
            n += 1
            for k, v in (order.raw or {}).items():
                kunci[k] = kunci.get(k, 0) + 1
                if pola.search(k) and not pribadi.search(k) and isinstance(v, (str, int, bool)) and len(str(v)) <= 40:
                    nilai.setdefault(k, {})
                    nilai[k][str(v)] = nilai[k].get(str(v), 0) + 1
            if n >= maks:
                break
    return {"status": "ok", "order_diperiksa": n, "field": sorted(kunci), "nilai_penanda": nilai}


@router.post("/retur/sync")
async def sync_retur_tiktok_endpoint(
    hari: int = Query(120, ge=1, le=365),
    mulai_hari_lalu: int = Query(0, ge=0, le=730,
                                 description="geser jendela ke belakang"),
    db: AsyncSession = Depends(get_db),
):
    from services.return_sync import sync_retur_tiktok
    from services.tiktok_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=400, detail="TikTok belum terhubung.")
    hasil = {}
    for sid in shop_ids:
        try:
            hasil[str(sid)[:6]] = await sync_retur_tiktok(db, sid, hari=hari,
                                                          mulai_hari_lalu=mulai_hari_lalu or None)
        except Exception as e:  # noqa: BLE001 — satu toko gagal tidak boleh jadi 500 tanpa keterangan
            await db.rollback()
            hasil[str(sid)[:6]] = {"status": "gagal", "galat": f"{type(e).__name__}: {str(e)[:300]}"}
    return {"status": "ok", "per_toko": hasil,
            "disimpan": sum(int(r.get("disimpan") or 0) for r in hasil.values())}


@router.get("/sync/cakupan-waktu-kirim")
async def cakupan_waktu_kirim(db: AsyncSession = Depends(get_db)):
    """Diagnostic HANYA-BACA — berapa baris yang punya stempel waktu kejadian.

    Dipakai untuk memverifikasi backfill. Setiap deteksi yang bersandar pada
    "barang sudah sampai" hanya sekuat cakupan kolom ini; kalau cakupannya
    nol untuk satu bulan, hasil nol dari deteksi itu berarti BELUM DIPERIKSA,
    bukan AMAN.
    """
    from sqlalchemy import select as _s, func as _f
    from models.models import CleanSales as _CS

    rows = (await db.execute(
        _s(_CS.bulan,
           _f.count().label("baris"),
           _f.count(_CS.delivered_time).label("ada_delivered"),
           _f.count(_CS.shipped_time).label("ada_shipped"),
           _f.count(_CS.cancelled_time).label("ada_cancelled"))
        .group_by(_CS.bulan).order_by(_CS.bulan.desc())
    )).all()
    return {
        "per_bulan": [{
            "bulan": r.bulan, "baris": r.baris,
            "ada_delivered_time": r.ada_delivered,
            "ada_shipped_time": r.ada_shipped,
            "ada_cancelled_time": r.ada_cancelled,
            "cakupan_delivered_pct": round(r.ada_delivered / r.baris * 100, 1) if r.baris else 0,
        } for r in rows],
        "catatan": ("Bulan dengan cakupan 0% belum di-sync ulang setelah "
                    "pemetaan stempel waktu diperbaiki."),
    }


@router.get("/sync/probe-status-paket")
async def probe_status_paket(
    hari: int = Query(30, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
):
    from collections import Counter
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()
    sampai = int(_dt.now(_tz.utc).timestamp())
    sejak = int((_dt.now(_tz.utc) - _td(days=hari)).timestamp())
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()

    status_pesanan: Counter = Counter()
    sub_status: Counter = Counter()
    kunci_pesanan: set = set()
    paket_sampel: list[tuple[str, str]] = []
    async with client:
        n = 0
        async for o in client.iter_orders(from_ts=sejak, to_ts=sampai):
            n += 1
            raw = o.raw or {}
            status_pesanan[str(raw.get("status"))] += 1
            if raw.get("status") == "CANCELLED":
                sub_status["batal:" + str(raw.get("cancellation_initiator")) + " | " + str(raw.get("cancel_reason"))] += 1
            kunci_pesanan.update(raw.keys())
            for li in raw.get("line_items") or []:
                if li.get("package_status"):
                    sub_status["package_status:" + str(li["package_status"])] += 1
                if li.get("display_status"):
                    sub_status["display_status:" + str(li["display_status"])] += 1
            if raw.get("status") in ("IN_TRANSIT", "DELIVERED") and len(paket_sampel) < 45:
                for pk in raw.get("packages") or []:
                    if pk.get("id"):
                        paket_sampel.append((str(pk["id"]), str(raw.get("status"))))
            if n >= 400:
                break
        status_paket: Counter = Counter()
        kunci_paket: set = set()
        contoh_pelacakan = None
        for pid, st in paket_sampel:
            try:
                d = await client._get(f"/fulfillment/202309/packages/{pid}")
                data = d.get("data", d) if isinstance(d, dict) else {}
                kunci_paket.update(data.keys())
                status_paket[f"{st}→{data.get('package_status')}/{data.get('package_sub_status')}"] += 1
                if contoh_pelacakan is None:
                    contoh_pelacakan = {k: (v if not isinstance(v, (list, dict)) else "…") for k, v in data.items()}
            except Exception as e:  # noqa: BLE001 — probe: laporkan, jangan gagal
                status_paket[f"galat:{str(e)[:80]}"] += 1
    return {
        "pesanan_diperiksa": n,
        "status_pesanan": dict(status_pesanan),
        "status_per_item": dict(sub_status),
        "kunci_pesanan": sorted(kunci_pesanan),
        "paket_diperiksa": len(paket_sampel),
        "status_paket": dict(status_paket),
        "kunci_paket": sorted(kunci_paket),
        "contoh_paket": contoh_pelacakan,
    }


@router.get("/sync/probe-resi")
async def probe_resi_tiktok(
    db: AsyncSession = Depends(get_db),
):
    """Diagnostic HANYA-BACA — apakah resi TikTok bisa diambil lewat API.

    Menyatukan cetak resi hanya berguna kalau dokumennya benar-benar bisa
    ditarik. TikTok menyumbang hampir seluruh volume, jadi kalau jalur ini
    mati, fitur cetak terpusat kehilangan sebagian besar manfaatnya —
    itulah yang perlu dipastikan SEBELUM membangun sinkron stok di atasnya.

    Hanya GET. Endpoint `ship`/`rts` yang benar-benar mengirim pesanan TIDAK
    disentuh.
    """
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()

    sampai = int(_dt.now(_tz.utc).timestamp())
    sejak = int((_dt.now(_tz.utc) - _td(days=14)).timestamp())

    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()

    hasil = []
    async with client:
        # Resi TikTok terbit setelah paket dibuat. Status mana yang sudah
        # punya paket tidak ditebak — ketiganya diperiksa dan dilaporkan.
        order_id, package_id = None, None
        per_status = {}
        # IN_TRANSIT didahulukan: resi baru terbit SETELAH pengiriman diatur
        # (`21042104 Documents couldn't be printed before shipped`), jadi
        # menguji dengan paket AWAITING_SHIPMENT selalu gagal karena keadaan
        # pesanannya, bukan karena jalurnya buntu.
        for st in ("IN_TRANSIT", "AWAITING_COLLECTION", "AWAITING_SHIPMENT"):
            n, berpaket = 0, 0
            async for o in client.iter_orders(from_ts=sejak, to_ts=sampai,
                                              order_status=st):
                n += 1
                paket = (o.raw or {}).get("packages") or []
                if paket:
                    berpaket += 1
                    if not package_id and paket[0].get("id"):
                        package_id = str(paket[0]["id"])
                        order_id = o.order_id
                if n >= 25:
                    break
            per_status[st] = {"diperiksa": n, "punya_paket": berpaket}
        hasil.append({"nama": "pesanan per status", "status": "HIDUP",
                      "per_status": per_status, "order_id": order_id,
                      "package_id": package_id})

        if package_id:
            # Pembeda yang menentukan: kalau DETAIL PAKET bisa dibaca, berarti
            # scope fulfillment memang sudah ada dan yang salah cuma jalur
            # dokumennya. Kalau detail paket pun ditolak, scope-nya yang kurang.
            # Tanpa uji ini, "105005" mudah disalahartikan sebagai izin kurang
            # padahal path-nya yang keliru.
            kandidat = [
                ("detail paket (penentu scope)",
                 f"/fulfillment/202309/packages/{package_id}", {}),
                ("dokumen paket (jamak)",
                 f"/fulfillment/202309/packages/{package_id}/shipping_documents",
                 {"document_type": "SHIPPING_LABEL", "document_size": "A6"}),
                ("dokumen paket (tunggal)",
                 f"/fulfillment/202309/packages/{package_id}/shipping_document",
                 {"document_type": "SHIPPING_LABEL", "document_size": "A6"}),
                ("dokumen per order",
                 f"/fulfillment/202309/orders/{order_id}/shipping_document",
                 {"document_type": "SHIPPING_LABEL", "document_size": "A6"}),
            ]
            for nama, path, params in kandidat:
                try:
                    d = await client._get(path, params)
                    hasil.append({"nama": nama, "path": path, "status": "HIDUP",
                                  "kunci": list((d or {}).keys())[:10],
                                  "cuplikan": str(d)[:400]})
                except Exception as e:
                    pesan = str(e)
                    kode = "105005" if "105005" in pesan else (
                        "404" if "404" in pesan else "lain")
                    hasil.append({"nama": nama, "path": path, "status": "gagal",
                                  "kode": kode, "error": pesan[:200]})
        else:
            hasil.append({"nama": "catatan", "status": "-",
                          "error": ("Tidak ada paket siap kirim; jalur dokumen "
                                    "tidak bisa diuji tanpa package_id nyata.")})

        # Peta scope: satu endpoint mewakili tiap keluarga izin. Ini yang
        # menjawab "scope mana yang BENAR-BENAR masuk ke token" tanpa perlu
        # menyimpan daftar scope — yang tidak dikembalikan TikTok ke kita.
        peta = [
            ("Order", "GET", "/authorization/202309/shops", {}),
            ("Product", "POST", "/product/202309/products/search",
             {"page_size": 1}),
            ("Return", "POST", "/return_refund/202309/returns/search",
             {"page_size": 1}),
            ("Fulfillment", "GET",
             f"/fulfillment/202309/packages/{package_id}" if package_id
             else "/fulfillment/202309/packages/0", {}),
        ]
        for nama, metode, path, params in peta:
            try:
                if metode == "POST":
                    await client._post(path, {}, params)
                else:
                    await client._get(path, params)
                hasil.append({"nama": f"scope {nama}", "status": "HIDUP"})
            except Exception as e:
                pesan = str(e)
                kode = "105005" if "105005" in pesan else (
                    "404" if "404" in pesan else "lain")
                hasil.append({"nama": f"scope {nama}", "status": "gagal",
                              "kode": kode, "error": pesan[:150]})

    hidup = [h for h in hasil if h.get("status") == "HIDUP"]
    return {"status": "ok", "hidup": len(hidup), "dicoba": len(hasil),
            "hasil": hasil}


@router.get("/sync/probe-kualitas-listing")
async def probe_kualitas_listing(
    product_ids: str = Query(..., description="id produk TikTok dipisah koma (maks 10)"),
    db: AsyncSession = Depends(get_db),
):
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    ids = [i.strip() for i in product_ids.split(",") if i.strip()][:10]
    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()

    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()

    hasil = []
    async with client:
        for pid in ids:
            try:
                d = await client._get(f"/product/202309/products/{pid}", {})
            except Exception as e:  # noqa: BLE001 — probe
                hasil.append({"id": pid, "error": pesan_galat(e)[:160]})
                continue
            skus = d.get("skus") or []
            harga = []
            for k in skus:
                pr = (k.get("price") or {})
                v = pr.get("sale_price") or pr.get("tax_exclusive_price")
                if v:
                    harga.append(float(v))
            desc = d.get("description") or ""
            hasil.append({
                "id": pid,
                "judul": d.get("title"),
                "panjang_judul": len(d.get("title") or ""),
                "n_foto_utama": len(d.get("main_images") or []),
                "ada_video": bool(d.get("video") or d.get("video_url")),
                "panjang_deskripsi": len(desc),
                "n_gambar_deskripsi": desc.count("<img"),
                "n_sku": len(skus),
                "harga_min": min(harga) if harga else None,
                "harga_maks": max(harga) if harga else None,
                "ada_size_chart": bool(d.get("size_chart")),
                "status": d.get("status"),
                "kunci_tersedia": sorted(d.keys())[:40],
            })
    return {"status": "ok", "hasil": hasil}


@router.get("/sync/probe-akselerator")
async def probe_akselerator(
    product_id: str = Query(..., description="satu id produk TikTok"),
    db: AsyncSession = Depends(get_db),
):
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()
    kandidat = [
        ("/product/202405/products/diagnoses", {"product_ids": product_id}),
        ("/product/202411/products/diagnoses", {"product_ids": product_id}),
        ("/product/202309/products/diagnoses", {"product_ids": product_id}),
        ("/product/202405/products/suggestions", {"product_ids": product_id}),
        ("/product/202409/products/suggestions", {"product_ids": product_id}),
        ("/product/202501/products/optimization_tasks", {}),
        ("/product/202501/sales_accelerator/tasks", {}),
    ]
    hasil = []
    async with client:
        for jalur, q in kandidat:
            try:
                d = await client._get(jalur, q)
                hasil.append({"jalur": jalur, "ok": True, "kunci": sorted((d or {}).keys())[:20],
                              "contoh": str(d)[:600]})
            except Exception as e:  # noqa: BLE001 — probe
                hasil.append({"jalur": jalur, "ok": False, "galat": pesan_galat(e)[:200]})
    return {"status": "ok", "hasil": hasil}


@router.get("/sync/probe-berat-produk")
async def probe_berat_produk(
    db: AsyncSession = Depends(get_db),
):
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()

    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()

    hasil = {}
    async with client:
        d = await client._post("/product/202309/products/search", {},
                               {"page_size": 5})
        produk = (d or {}).get("products") or []
        hasil["produk_terbaca"] = len(produk)
        contoh = []
        for p in produk[:3]:
            pid = str(p.get("id") or "")
            if not pid:
                continue
            try:
                rinci = await client._get(f"/product/202309/products/{pid}", {})
            except Exception as e:
                contoh.append({"id": pid, "error": pesan_galat(e)[:160]})
                continue
            contoh.append({
                "id": pid,
                "nama": str(rinci.get("title") or "")[:46],
                "package_weight": rinci.get("package_weight"),
                "package_dimensions": rinci.get("package_dimensions"),
                "field_tersedia": sorted(rinci.keys())[:28],
            })
        hasil["contoh"] = contoh
    return {"status": "ok", **hasil}


@router_resi.get("/resi/siap-cetak")
async def resi_siap_cetak(
    hari: int = Query(14, ge=1, le=60),
    db: AsyncSession = Depends(get_db),
):
    """Pesanan yang resinya BISA dicetak sekarang, beserta tahapannya.

    Resi hanya terbit di jendela sempit: setelah pengiriman diatur, sebelum
    kurir menjemput. Di luar itu TikTok menolak dengan pesan yang jelas —
    `21042104` kalau terlalu awal, `21042102` kalau terlambat. Daftar ini
    memisahkan ketiganya supaya yang bisa dikerjakan sekarang tidak
    tenggelam di antara yang belum waktunya dan yang sudah lewat.

    Semua toko TikTok terhubung dibaca; tiap baris membawa `shop_id` karena
    dokumen resi hanya bisa diambil lewat token toko pemilik paketnya. Satu
    toko yang gagal (token kedaluwarsa, dsb.) tidak menyembunyikan resi toko
    lain — kegagalannya dilaporkan di `toko_gagal`.
    """
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    from models.models import OAuthToken
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    nama_toko = dict((await db.execute(
        select(OAuthToken.shop_id, OAuthToken.shop_name)
        .where(OAuthToken.marketplace == "tiktok")
    )).all())
    await db.commit()

    sampai = int(_dt.now(_tz.utc).timestamp())
    sejak = int((_dt.now(_tz.utc) - _td(days=hari)).timestamp())

    ember = {"siap_cetak": [], "belum_diatur": [], "sudah_dijemput": []}
    toko_gagal = []
    dijemput_terpotong = False
    for shop_id in shop_ids:
        toko = nama_toko.get(shop_id) or shop_id
        try:
            client = await TikTokClient.from_db(db, shop_id)
            await db.commit()
            async def _baca(st: str, nama: str, batas: int | None) -> tuple[str, list[dict], bool]:
                baris: list[dict] = []
                async for o in client.iter_orders(from_ts=sejak, to_ts=sampai, order_status=st):
                    paket = (o.raw or {}).get("packages") or []
                    baris.append({
                        "order_id": o.order_id,
                        "package_id": str(paket[0]["id"]) if paket and paket[0].get("id") else None,
                        "shop_id": shop_id,
                        "toko": toko,
                        "penerima": o.recipient_name,
                        "kota": o.city,
                        "kurir": o.shipping_provider,
                        "resi": o.tracking_number or None,
                        "batas_kirim": (o.raw or {}).get("shipping_due_time") or (o.raw or {}).get("rts_sla_time"),
                    })
                    # Hanya ember "sudah_dijemput" (sekadar hitungan) yang dipotong;
                    # siap_cetak / belum_diatur harus lengkap agar tidak ada resi terlewat.
                    if batas and len(baris) >= batas:
                        return nama, baris, True
                return nama, baris, False

            async with client:
                # Tiga ember dibaca bersamaan — berurutan memakan ~5 dtk (tiap ember = search + detail per 50 pesanan).
                hasil = await asyncio.gather(
                    _baca("AWAITING_COLLECTION", "siap_cetak", None),
                    _baca("AWAITING_SHIPMENT", "belum_diatur", None),
                    _baca("IN_TRANSIT", "sudah_dijemput", 50),
                )
                for nama, baris, terpotong in hasil:
                    ember[nama].extend(baris)
                    dijemput_terpotong = dijemput_terpotong or terpotong
        except Exception as e:
            await db.rollback()
            logger.warning("Resi toko %s gagal dibaca: %s", shop_id, e)
            toko_gagal.append({"shop_id": shop_id, "toko": toko,
                               "galat": pesan_galat(e)[:200]})

    if len(toko_gagal) == len(shop_ids):
        raise HTTPException(status_code=502, detail=toko_gagal[0]["galat"])

    return {
        "status": "ok",
        "jumlah_toko": len(shop_ids),
        "toko_gagal": toko_gagal,
        "siap_cetak": len(ember["siap_cetak"]),
        "belum_diatur": len(ember["belum_diatur"]),
        "sudah_dijemput": len(ember["sudah_dijemput"]),
        "sudah_dijemput_terpotong": dijemput_terpotong,
        "daftar": ember["siap_cetak"],
        "daftar_belum_diatur": ember["belum_diatur"],
        "catatan": ("Hanya `siap_cetak` yang bisa diambil dokumennya. "
                    "`belum_diatur` perlu diatur pengirimannya dulu di Seller "
                    "Center; `sudah_dijemput` sudah lewat jendelanya."),
    }


@router_resi.get("/resi/pratinjau-atur")
async def resi_pratinjau_atur(
    hari: int = Query(14, ge=1, le=30),
    batas: int = Query(5, ge=1, le=20),
    db: AsyncSession = Depends(get_db),
):
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()
    sampai = int(_dt.now(_tz.utc).timestamp())
    sejak = int((_dt.now(_tz.utc) - _td(days=hari)).timestamp())
    hasil = []
    for shop_id in shop_ids:
        client = await TikTokClient.from_db(db, shop_id)
        await db.commit()
        async with client:
            n = 0
            async for o in client.iter_orders(from_ts=sejak, to_ts=sampai, order_status="AWAITING_SHIPMENT"):
                raw = o.raw or {}
                paket = raw.get("packages") or []
                pid = str(paket[0]["id"]) if paket and paket[0].get("id") else None
                baris = {
                    "order_id": o.order_id, "shop_id": shop_id, "package_id": pid,
                    "metode_bayar": raw.get("payment_method_name"),
                    "kurir_pesanan": o.shipping_provider,
                    "delivery_option": raw.get("delivery_option_name") or raw.get("shipping_type"),
                    "batas_kirim": raw.get("shipping_due_time") or raw.get("rts_sla_time"),
                    "kunci_pesanan": sorted(k for k in raw if any(x in k for x in ("ship", "deliver", "rts", "collect", "pickup", "handover"))),
                }
                if pid:
                    try:
                        d = await client._get(f"/fulfillment/202309/packages/{pid}", {})
                        baris["detail_paket"] = d
                    except Exception as e:
                        baris["detail_paket_error"] = str(e)[:200]
                hasil.append(baris)
                n += 1
                if n >= batas:
                    break
    return {"status": "ok", "jumlah": len(hasil), "hasil": hasil}


@router_resi.get("/resi/ambil")
async def ambil_resi(
    package_id: str = Query(..., description="package_id dari /resi/siap-cetak"),
    ukuran: str = Query("A6", description="A6 | A5"),
    shop_id: str | None = Query(None, description="toko pemilik paket; default toko utama"),
    db: AsyncSession = Depends(get_db),
):
    """Ambil dokumen resi satu paket (hanya BACA, tidak mengubah pesanan).

    Mengembalikan URL dokumen dari TikTok, bukan file-nya — dokumen itu
    bertanda tangan waktu dan hanya berlaku sebentar, jadi menyimpannya
    sendiri justru membuatnya kedaluwarsa tanpa terlihat.
    """
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=400, detail="TikTok belum terhubung.")
    if shop_id and shop_id not in shop_ids:
        raise HTTPException(status_code=400,
                            detail=f"Toko {shop_id} tidak terhubung / tokennya kedaluwarsa.")
    client = await TikTokClient.from_db(db, shop_id or shop_ids[0])
    await db.commit()

    async with client:
        try:
            d = await client._get(
                f"/fulfillment/202309/packages/{package_id}/shipping_documents",
                {"document_type": "SHIPPING_LABEL", "document_size": ukuran},
            )
        except Exception as e:
            pesan = str(e)
            if "21042104" in pesan:
                raise HTTPException(
                    status_code=409,
                    detail=("Pengiriman paket ini belum diatur, jadi resinya "
                            "belum terbit. Atur pengiriman dulu."))
            if "21042102" in pesan:
                raise HTTPException(
                    status_code=409,
                    detail=("Paket sudah dijemput kurir, resi tidak bisa "
                            "dicetak lagi lewat API."))
            raise HTTPException(status_code=502, detail=pesan[:300])

    return {"status": "ok", "package_id": package_id, "dokumen": d}


@router.get("/sync/token-terdaftar")
async def token_terdaftar(db: AsyncSession = Depends(get_db)):
    """Diagnostic HANYA-BACA — daftar token OAuth yang tersimpan, TANPA nilainya.

    Menampilkan semua baris `oauth_tokens` (semua marketplace) — berguna saat
    klien melaporkan "tidak ada token aktif" untuk membedakan "callback tidak
    pernah jalan" dari "tersimpan di bawah shop_id/marketplace yang berbeda".

    Hanya metadata: marketplace, shop_id, status, waktu. Token dan refresh
    token TIDAK dikembalikan.
    """
    from sqlalchemy import select as _select
    from models.models import OAuthToken

    rows = (await db.execute(
        _select(OAuthToken).order_by(OAuthToken.marketplace, OAuthToken.shop_id)
    )).scalars().all()
    return {
        "total": len(rows),
        "token": [{
            "marketplace": r.marketplace,
            "shop_id": r.shop_id,
            "shop_name": getattr(r, "shop_name", None),
            "aktif": bool(getattr(r, "is_active", None)),
            "dibuat": r.created_at.isoformat() if getattr(r, "created_at", None) else None,
            "diperbarui": r.updated_at.isoformat() if getattr(r, "updated_at", None) else None,
            "kedaluwarsa": (r.expires_at.isoformat()
                            if getattr(r, "expires_at", None) else None),
        } for r in rows],
    }


@router.get("/analytics/performa-produk")
async def analytics_performa_produk(
    hari: int = Query(30, ge=1, le=90),
    semua: bool = Query(False, description="True = ikutkan listing lama/nonaktif"),
    db: AsyncSession = Depends(get_db),
):
    from services.tiktok_analytics import performa_produk
    return await performa_produk(db, hari=hari, semua=semua)


@router.get("/analytics/performa-video")
async def analytics_performa_video(
    hari: int = Query(30, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
):
    """Video mana yang benar-benar menjual, dan produk apa yang dibawanya.

    Diurut berdasarkan GMV, bukan tontonan — video paling ditonton belum tentu
    paling menjual, dan selama ini tidak ada satu pun angka yang menghubungkan
    konten dengan rupiah.
    """
    from services.tiktok_analytics import performa_video
    return await performa_video(db, hari=hari)


@router.get("/analytics/performa-toko")
async def analytics_performa_toko(
    hari: int = Query(7, ge=1, le=60),
    db: AsyncSession = Depends(get_db),
):
    from services.tiktok_analytics import performa_toko
    return await performa_toko(db, hari=hari)


@router.get("/sync/probe-paginasi-analytics")
async def probe_paginasi_analytics(
    hari: int = Query(30, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
):
    """Diagnostic HANYA-BACA — strategi paginasi mana yang benar-benar maju.

    Analytics API selalu mengembalikan token yang sama (`page_number=1`), jadi
    mengikutinya berputar di tempat. Menyusun token sendiri menaikkan hasil
    dari 100 ke 120 video, tapi berhenti di situ padahal `total_count`
    melaporkan 751+ — artinya asumsi formatnya masih salah.

    Tiga strategi diuji berdampingan dan jumlah per halaman dicatat apa adanya,
    supaya pilihannya berdasar bukti, bukan dugaan:
      A. token disusun sendiri  `base64("page_number=N")`
      B. parameter langsung     `page_number` + `page_size`
      C. token dari respons     (pembanding — diharapkan mandek)
    """
    import base64
    from datetime import date, timedelta as _td
    from sqlalchemy import select as _select
    from models.models import OAuthToken
    from services.tiktok_client import TikTokClient

    shop_id = (await db.execute(
        _select(OAuthToken.shop_id).where(
            OAuthToken.marketplace == "tiktok",
            OAuthToken.is_active == True,  # noqa: E712
        ).limit(1)
    )).scalar_one_or_none()
    if not shop_id:
        return {"status": "belum_terotorisasi"}
    await db.commit()

    akhir = date.today()
    dasar = {"start_date_ge": (akhir - _td(days=hari)).isoformat(),
             "end_date_lt": akhir.isoformat()}
    PATH = "/analytics/202409/shop_videos/performance"

    hasil: dict = {"total_count_dilaporkan": None, "strategi": {}}
    client = await TikTokClient.from_db(db, shop_id, app="main")
    async with client:
        async def jalankan(nama, buat_params):
            jejak, id_terlihat, token = [], set(), None
            for n in range(1, 5):
                try:
                    p = buat_params(n, token)
                except StopIteration:
                    break
                try:
                    d = await client._get(PATH, p)
                except Exception as e:
                    jejak.append({"halaman": n, "error": pesan_galat(e)[:120]})
                    break
                vids = d.get("videos") or []
                ids = {str(v.get("id")) for v in vids}
                jejak.append({
                    "halaman": n, "jumlah": len(vids),
                    "baru": len(ids - id_terlihat),
                    "param": {k: v for k, v in p.items() if k not in dasar},
                })
                id_terlihat |= ids
                token = d.get("next_page_token")
                hasil["total_count_dilaporkan"] = d.get("total_count")
                if not vids:
                    break
            hasil["strategi"][nama] = {"unik_terkumpul": len(id_terlihat), "jejak": jejak}

        await jalankan("A_token_disusun", lambda n, t: {
            **dasar, **({} if n == 1 else
                        {"page_token": base64.b64encode(f"page_number={n}".encode()).decode()})})
        await jalankan("B_param_langsung", lambda n, t: {
            **dasar, "page_number": n, "page_size": 100})
        await jalankan("C_token_respons", lambda n, t: {
            **dasar, **({} if n == 1 else {"page_token": t or ""})})
        # Gabungan: `page_size` TERBUKTI dipatuhi (B memberi 100 baris), dan
        # token TERBUKTI memajukan halaman (A & C memberi id baru tiap kali).
        # Yang diabaikan hanya `page_number` sebagai parameter langsung.
        await jalankan("D_size_plus_token", lambda n, t: {
            **dasar, "page_size": 100,
            **({} if n == 1 else
               {"page_token": base64.b64encode(f"page_number={n}".encode()).decode()})})

    return hasil


@router.get("/analytics/cakupan-konten")
async def analytics_cakupan_konten(
    hari: int = Query(30, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
):
    """Produk mana yang punya konten, mana yang tak pernah dipromosikan.

    Produk yang tidak laku bisa berarti dua hal yang menuntut tindakan
    BERLAWANAN: belum pernah ada videonya (buat konten — menurunkan harga
    percuma kalau tak ada yang tahu produknya ada), atau sudah ada videonya
    tapi tetap sepi (menambah video hanya mengulang hasil yang sama).

    Di laporan penjualan keduanya terlihat identik — sama-sama nol.
    """
    from services.tiktok_analytics import cakupan_konten
    return await cakupan_konten(db, hari=hari)


@router.get("/sync/probe-affiliate")
async def probe_affiliate(db: AsyncSession = Depends(get_db)):
    from services.tiktok_affiliate_probe import probe
    return await probe(db)


@router.get("/sync/probe-undangan")
async def probe_undangan(db: AsyncSession = Depends(get_db)):
    """Diagnostic — apakah app boleh MENGUNDANG kreator & mengirim pesan.

    Undangan diuji dengan body KOSONG: balasan "parameter salah" = akses ada,
    "tidak berizin/404" = tidak. Tidak ada undangan yang terbuat. Daftar
    percakapan & pesanan affiliate hanya dibaca. Balasan dipotong dan tidak
    memuat data kreator."""
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids
    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terhubung"}
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()
    uji = (
        ("undang_target_collaboration", "POST", "/affiliate_seller/202508/target_collaborations", {}),
        ("percakapan_kreator", "GET", "/affiliate_seller/202412/conversations", {"page_size": 1}),
        ("pesanan_affiliate", "POST", "/affiliate_seller/202410/orders/search", {}),
    )
    hasil = {}
    async with client:
        for nama, metode, path, isi in uji:
            try:
                d = await (client._get(path, isi) if metode == "GET"
                           else client._post(path, isi, {"page_size": 1} if "search" in path else None))
                hasil[nama] = {"status": "ok", "kunci": sorted((d or {}).keys())[:12]}
            except Exception as e:  # noqa: BLE001 — probe: catat apa pun balasannya
                hasil[nama] = {"status": "galat", "pesan": pesan_galat(e)[:300]}
        # Skema undangan dibaca dari pesan galat: body sengaja TANPA kreator &
        # produk, jadi tidak mungkin sah — tiap langkah hanya membuka nama
        # field wajib berikutnya.
        skema, isi = [], {}
        # Produk diisi ID SUNGGUHAN supaya validasi melangkah ke field berikutnya;
        # daftar kreator tetap KOSONG — tanpa kreator undangan tidak mungkin terbuat.
        pid = None
        try:
            k = await client._post("/affiliate_seller/202412/open_collaborations/search", {},
                                   {"page_size": 1})
            pid = str((((k or {}).get("open_collaborations") or [{}])[0].get("product") or {}).get("id") or "")
        except Exception:  # noqa: BLE001
            pass
        for tambah in ({"name": "probe"}, {"message": "probe"},
                       {"end_time": "4102444800"},
                       {"products": [{"id": pid or "0", "target_commission_rate": 1000}]},
                       {"creator_user_ids": []}, {"creators": []}):
            isi.update(tambah)
            try:
                await client._post("/affiliate_seller/202508/target_collaborations", dict(isi))
                skema.append({"dikirim": sorted(isi), "balasan": "DITERIMA: hentikan"})
                break
            except Exception as e:  # noqa: BLE001
                skema.append({"dikirim": sorted(isi), "balasan": str(e)[-220:]})
        hasil["skema_undangan"] = skema
        try:
            d = await client._post("/affiliate_seller/202608/marketplace_creators/search", {},
                                   {"page_size": 12})
            satu = ((d or {}).get("creators") or [{}])[0]
            hasil["field_kreator"] = sorted(satu.keys())
        except Exception as e:  # noqa: BLE001
            hasil["field_kreator"] = str(e)[-200:]
    return {"status": "ok", "hasil": hasil}


def _bentuk(v, d=0):
    """Field names and types only (no values) — reveals a response schema without leaking data."""
    if d > 4:
        return "…"
    if isinstance(v, dict):
        return {k: _bentuk(x, d + 1) for k, x in list(v.items())[:40]}
    if isinstance(v, list):
        return [_bentuk(v[0], d + 1)] if v else []
    return type(v).__name__


@router.get("/affiliate/probe-pesanan")
async def probe_pesanan_affiliate(hari: int = Query(30, ge=1, le=90), db: AsyncSession = Depends(get_db)):
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids
    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terhubung"}
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()
    akhir = int(datetime.now(timezone.utc).timestamp())
    awal = akhir - hari * 86400
    hasil = {}
    async with client:
        for nama, isi in (("waktu", {"create_time_ge": awal, "create_time_lt": akhir}), ("kosong", {})):
            try:
                d = await client._post("/affiliate_seller/202410/orders/search", isi, {"page_size": 20})
                hasil[nama] = {"status": "ok", "bentuk": _bentuk(d)}
                break
            except Exception as e:  # noqa: BLE001 — probe
                hasil[nama] = {"status": "galat", "pesan": pesan_galat(e)[-300:]}
    return hasil


@router.get("/affiliate/penjualan-kreator")
async def affiliate_penjualan_kreator(hari: int = Query(60, ge=1, le=90), segar: bool = False,
                                      db: AsyncSession = Depends(get_db)):
    from sqlalchemy import text as _t
    from services.kreator_undangan import MIN_QTY_TERBUKTI, qty_konten
    from services.tiktok_affiliate_pesanan import laba_per_kreator, muat, pesanan_mentah
    hasil = await muat(db, hari, segar)
    laba = await laba_per_kreator(db, await pesanan_mentah(db, hari)) if hasil.get("kreator") else {}
    try:
        ids = {r[0].lower() for r in (await db.execute(_t(
            "select username from kreator_kandidat where creator_open_id is not null"))).all()}
        diundang = {r[0].lower() for r in (await db.execute(_t("select username from kreator_undangan"))).all()}
    except Exception:  # noqa: BLE001 — migrasi 061 belum diterapkan
        await db.rollback()
        ids, diundang = set(), set()
    kreator = []
    for k in hasil.get("kreator") or []:
        u = k["username"].lower()
        status = ("sudah_diundang" if u in diundang or k.get("kolaborasi_target")
                  else "kurang_bukti" if qty_konten(k) < MIN_QTY_TERBUKTI
                  else "siap" if u in ids else "mencari_id")
        kreator.append({**k, "undangan": status, "laba": laba.get(k["username"])})
    return {**hasil, "kreator": kreator}


@router.get("/affiliate/penjualan-kreator/pesanan")
async def affiliate_pesanan_kreator(username: str = Query(..., min_length=1, max_length=100),
                                    hari: int = Query(60, ge=1, le=90), db: AsyncSession = Depends(get_db)):
    from services.tiktok_affiliate_pesanan import pesanan_kreator, pesanan_mentah
    return {"username": username, "pesanan": await pesanan_kreator(db, await pesanan_mentah(db, hari), username)}


@router.get("/affiliate/kandidat/profil")
async def affiliate_kandidat_profil(username: str = Query(..., max_length=100), db: AsyncSession = Depends(get_db)):
    from sqlalchemy import text as _t
    r = (await db.execute(_t("select * from kreator_kandidat where lower(username) = lower(:u)"),
                          {"u": username.lstrip("@")})).mappings().first()
    sebaran = (await db.execute(_t("""
      select creator_level lvl, count(*) n,
             count(*) filter (where coalesce(gmv_live, 0) > 0) live,
             count(*) filter (where gender = 'FEMALE' and gender_pct >= 55 and coalesce(gmv_live, 0) > 0
                              and kategori->>0 in ('Pakaian & Dalaman Wanita', 'Muslim Fashion')) cocok_live
      from kreator_kandidat group by 1 order by 1"""))).mappings().all()
    return {"kreator": {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()} if r else None,
            "sebaran_level": [dict(x) for x in sebaran]}


@router.get("/affiliate/kolaborasi")
async def affiliate_kolaborasi(page_token: str = Query("", max_length=2048), page_size: int = Query(12, ge=1, le=20), db: AsyncSession = Depends(get_db)):
    from services.tiktok_affiliate import cari
    return await cari(db, "kolaborasi", page_token, page_size)


@router.get("/affiliate/kreator")
async def affiliate_kreator(page_token: str = Query("", max_length=2048), page_size: int = Query(12, ge=1, le=20), search_key: str = Query("", max_length=2048), db: AsyncSession = Depends(get_db)):
    if page_size not in (12, 20):
        raise HTTPException(status_code=422, detail="page_size harus 12 atau 20")
    if page_token and not search_key:
        raise HTTPException(status_code=422, detail="search_key wajib untuk halaman berikutnya")
    from services.tiktok_affiliate import cari
    return await cari(db, "kreator", page_token, page_size, search_key)


@router.post("/affiliate/undangan/kirim",
             dependencies=[Depends(tolak_tulis_marketplace_di_staging)])
async def affiliate_undangan_kirim(
    request: Request,
    maks_kreator: int = Query(1, ge=1, le=10),
    konfirmasi: bool = Query(False),
    kontak_email: str | None = Query(None),
    kontak_wa: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """MENULIS KE TIKTOK — kirim satu undangan Target Collaboration ke kreator
    teratas rencana hari ini (bawaan 1 kreator). `konfirmasi=true` wajib."""
    if not konfirmasi:
        raise HTTPException(status_code=400, detail="konfirmasi=false. Lihat /affiliate/undangan/rencana dulu.")
    from services.kreator_undangan import kirim, kontak_penjual
    kontak = kontak_penjual(kontak_email or "", kontak_wa or "") if (kontak_email or kontak_wa) else None
    rencana = await affiliate_undangan_rencana(db=db)
    hasil = await kirim(db, rencana, maks_kreator=maks_kreator, user=user,
                        ip=get_client_ip(request), kontak=kontak)
    return hasil


@router.get("/sync/probe-status-undangan")
async def probe_status_undangan(db: AsyncSession = Depends(get_db)):
    from sqlalchemy import text as _t
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids
    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terhubung"}
    kid = (await db.execute(_t(
        "select collaboration_id from kreator_undangan where collaboration_id is not null "
        "order by diundang_at limit 1"))).scalar()
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()
    uji = [("cari_post", "POST", "/affiliate_seller/202508/target_collaborations/search", {}, {"page_size": 5})]
    if kid:
        uji.append(("detail_get", "GET", f"/affiliate_seller/202508/target_collaborations/{kid}", {}, None))
    uji.append(("daftar_get", "GET", "/affiliate_seller/202508/target_collaborations", {"page_size": 5}, None))
    hasil = {}
    async with client:
        for nama, metode, path, isi, query in uji:
            try:
                d = await (client._get(path, isi) if metode == "GET" else client._post(path, isi, query))
                hasil[nama] = {"status": "ok", "kunci": sorted((d or {}).keys())[:15],
                               "contoh": str(d)[:700]}
            except Exception as e:  # noqa: BLE001 — probe: catat apa pun balasannya
                hasil[nama] = {"status": "galat", "pesan": pesan_galat(e)[:300]}
    return {"collaboration_id": kid, "hasil": hasil}


@router.get("/affiliate/undangan/status")
async def affiliate_undangan_status(db: AsyncSession = Depends(get_db)):
    """HANYA-BACA — status tiap undangan yang pernah dikirim, dibaca langsung dari TikTok
    (`GET target_collaborations/{id}`). ID buram & foto kreator tidak diteruskan."""
    from sqlalchemy import text as _t
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids
    try:
        rows = (await db.execute(_t(
            "select collaboration_id, min(diundang_at) at, count(*) n from kreator_undangan "
            "where collaboration_id is not null group by collaboration_id order by min(diundang_at)"))).all()
    except Exception:  # noqa: BLE001 — migrasi 061 belum diterapkan
        await db.rollback()
        return {"status": "migrasi_belum"}
    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids or not rows:
        return {"status": "kosong", "kolaborasi": [], "ringkas": {}}
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()
    kolab, ringkas = [], {}
    async with client:
        for r in rows:
            try:
                d = ((await client._get(f"/affiliate_seller/202508/target_collaborations/{r.collaboration_id}", {}))
                     or {}).get("target_collaboration") or {}
            except Exception as e:  # noqa: BLE001
                kolab.append({"id": r.collaboration_id, "dikirim": r.at.isoformat(), "galat": pesan_galat(e)[:200]})
                continue
            kreator = []
            for c in d.get("creators") or []:
                st = c.get("collaboration_status") or "?"
                ringkas[st] = ringkas.get(st, 0) + 1
                kreator.append({
                    "username": c.get("username"), "nama": c.get("nickname"), "status": st,
                    "produk_efektif": c.get("product_effective_status"),
                    "produk_dipajang": c.get("showcase_product_count"),
                    "produk_konten": c.get("content_product_count"),
                })
            kolab.append({
                "id": r.collaboration_id, "dikirim": r.at.isoformat(),
                "diundang": d.get("creator_invited_count"), "membuat_konten": d.get("content_creator_count"),
                "status": d.get("status"), "kreator": kreator,
            })
    return {"status": "ok", "kolaborasi": kolab, "ringkas": ringkas}


@router.get("/affiliate/undangan/rencana")
async def affiliate_undangan_rencana_api(db: AsyncSession = Depends(get_db)):
    hasil = await affiliate_undangan_rencana(db=db)
    hasil.pop("_open_id", None)   # ID kreator hanya untuk pengirim di server
    return hasil


async def affiliate_undangan_rencana(db: AsyncSession):
    """SIMULASI — kreator yang akan diundang hari ini + produk & komisi yang
    ditawarkan. Tidak mengirim apa pun ke TikTok."""
    from sqlalchemy import text as _text
    from services import kreator_undangan as ku
    from services.kreator_kandidat import daftar
    from services.tiktok_affiliate import cari
    from services.tiktok_affiliate_pesanan import muat as muat_penjualan

    kandidat = (await daftar(db, 0, 500)).get("items") or []
    try:
        profil = {r.username.lower(): r for r in (await db.execute(_text(
            "select username, nickname, follower_count, creator_level, gmv, creator_open_id "
            "from kreator_kandidat where creator_open_id is not null"))).all()}
        diundang = {r.username.lower() for r in (await db.execute(_text(
            "select username from kreator_undangan"))).all()}
    except Exception:  # noqa: BLE001 — migrasi 061 belum diterapkan
        await db.rollback()
        return {"status": "migrasi_belum", "pesan": "Terapkan migrasi 061_kreator_undangan.sql."}
    penjualan = await muat_penjualan(db, 60)
    terbukti = ku.saring_terbukti(penjualan.get("kreator") or [], diundang, profil)
    pilih_terbukti = []
    for k in terbukti["pilih"]:
        p = profil[k["username"].lower()]
        live = (k.get("jenis") or {}).get("LIVE", 0)
        pilih_terbukti.append({
            "username": p.username, "nickname": p.nickname, "follower_count": p.follower_count,
            "creator_level": p.creator_level, "gmv": float(p.gmv) if p.gmv is not None else None, "skor": None,
            "sumber": "terbukti", "pesanan": k["pesanan"], "qty": k["qty"], "omzet": k["omzet"],
            "live_pct": round(live / k["qty"] * 100) if k["qty"] else 0})
    for k in kandidat:
        k["punya_id"] = k["username"].lower() in profil
        k["sumber"] = "pencarian"
    sisa = max(0, ku.UNDANGAN_PER_HARI - len(pilih_terbukti))
    saring = ku.saring_kreator(kandidat, diundang | {k["username"].lower() for k in pilih_terbukti}, sisa)

    kolab = await cari(db, "kolaborasi", "", 20)
    per, fee, sumber_fee = await ku.ekonomi_produk(db)
    produk = []
    for c in kolab.get("data") or []:
        p = c.get("product") or {}
        d = per.get(str(p.get("id")), {})
        mentah = ((c.get("current_commission") or {}).get("rate")) or 0
        terbuka = mentah / 100 if mentah > 100 else float(mentah)
        komisi = ku.komisi_produk(d.get("harga"), d.get("hpp"), fee, terbuka)
        produk.append({"product_id": p.get("id"), "nama": (p.get("title") or "")[:60],
                       "stok": d.get("stok"), "harga": d.get("harga"), "hpp": d.get("hpp"),
                       "komisi_terbuka_pct": terbuka, "komisi_undangan_pct": komisi,
                       "layak": bool(komisi) and (d.get("stok") or 0) >= ku.MIN_STOK_PRODUK})
    return {
        "status": "ok", "simulasi": True,
        "batas": {"maks_pengikut": ku.MAKS_PENGIKUT, "maks_gmv_usd": saring["gmv_maks"],
                  "per_hari": ku.UNDANGAN_PER_HARI, "biaya_marketplace_pct": round(fee * 100, 1),
                  "sumber_biaya": sumber_fee},
        "kandidat_lolos_syarat": len(kandidat), "dilewati": saring["dilewati"],
        "terbukti": {"jumlah": len(penjualan.get("kreator") or []), "dilewati": terbukti["dilewati"],
                     "status": penjualan.get("status")},
        "kreator": pilih_terbukti + [{k2: k.get(k2) for k2 in ("username", "nickname", "follower_count",
                                                              "creator_level", "gmv", "skor", "sumber")}
                                     for k in saring["pilih"]],
        "_open_id": {r.username: r.creator_open_id for r in (await db.execute(_text(
            "select username, creator_open_id from kreator_kandidat where creator_open_id is not null"
        ))).all()},
        "produk": produk,
        "produk_status": kolab.get("status"),
    }


@router.get("/affiliate/kandidat")
async def affiliate_kandidat(offset: int = Query(0, ge=0), limit: int = Query(12, ge=1, le=50), db: AsyncSession = Depends(get_db)):
    from services.kreator_kandidat import daftar
    return await daftar(db, offset, limit)


@router.post("/affiliate/{jenis}/uji-filter")
async def affiliate_uji_filter(jenis: str, body: dict, db: AsyncSession = Depends(get_db)):
    """Baca saja: kirim kriteria ke pencarian kreator/sampel TikTok untuk melihat apakah dipakai.
    Satu panggilan; batas laju TikTok ketat."""
    if jenis not in ("kreator", "sampel"):
        raise HTTPException(status_code=404)
    from services.tiktok_affiliate import cari
    hasil = await cari(db, jenis, "", 20, filter_body=body)
    if jenis == "sampel":
        hasil["ringkas"] = [s.get("status") for s in hasil.get("data") or []]
        hasil.pop("data", None)
        return hasil
    hasil["ringkas"] = [{
        "u": k.get("username"), "kat": (k.get("kategori") or [])[:3], "ids": (k.get("category_ids") or [])[:3],
        "g": (k.get("top_follower_demographics") or {}).get("major_gender"),
        "f": k.get("follower_count"), "gmv": (k.get("gmv") or {}).get("amount"),
    } for k in hasil.get("data") or []]
    hasil.pop("data", None)
    return hasil


_STATUS_SAMPEL = {"PENDING", "COMPLETED", "OVERDUE_CANCELLED", "WITHDRAW_CANCELLED", "REJECT_CANCELLED",
                  "UNFULFILL_CANCELLED", "SELLER_NOT_SHIP_CANCELLED"}


@router.get("/affiliate/sampel")
async def affiliate_sampel(page_token: str = Query("", max_length=2048), page_size: int = Query(12, ge=1, le=20),
                           status: str = Query(""), db: AsyncSession = Depends(get_db)):
    """status = filter TikTok (terbukti 2026-11-15: PENDING 453 → 2). Kosong = semua."""
    if status and status not in _STATUS_SAMPEL:
        raise HTTPException(status_code=422, detail="status tidak dikenal")
    from services.tiktok_affiliate import cari
    return await cari(db, "sampel", page_token, page_size, filter_body={"status": status} if status else None)
