from __future__ import annotations


from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from config.logging_config import get_logger
from deps.auth import require_role, get_client_ip
from models.models import User
from services.tiktok_client import TikTokClient
from services.tiktok_writer import (
    TikTokWriter,
    SKUPriceChange,
)
from services.write_rate_limit import get_remaining_quota
from services.galat import pesan_galat

logger = get_logger(__name__)

router = APIRouter(prefix="/api/tiktok/write", tags=["tiktok-write"])


class SKUPriceChangeIn(BaseModel):
    seller_sku: str = Field(..., min_length=1)
    new_price:  float = Field(..., gt=0)


class PricePreviewIn(BaseModel):
    shop_id: str
    changes: list[SKUPriceChangeIn] = Field(..., min_length=1, max_length=10)


class ExecuteIn(BaseModel):
    shop_id: str
    confirmation_token: str = Field(..., min_length=20)


class PromoCreatePreviewIn(BaseModel):
    shop_id:      str
    nama:         str = Field(..., min_length=3, max_length=50)
    seller_skus:  list[str] = Field(..., min_length=1, max_length=50)
    discount_pct: float = Field(..., ge=1, le=99)
    begin_time:   int
    end_time:     int
    whole_product: bool = True   # promo ke semua varian se-produk (bukan cuma varian terpilih)


class PromoPriceChangeIn(BaseModel):
    seller_sku: str = Field(..., min_length=1)
    new_price:  float = Field(..., gt=0)


class PromoPriceUpdatePreviewIn(BaseModel):
    shop_id:     str
    activity_id: str = Field(..., min_length=1)
    changes:     list[PromoPriceChangeIn] = Field(..., min_length=1, max_length=50)


@router.post("/price/preview")
async def preview_price_update(
    body: PricePreviewIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin", "staff")),
):
    sku_changes = [
        SKUPriceChange(seller_sku=c.seller_sku, new_price=c.new_price)
        for c in body.changes
    ]

    try:
        client = await TikTokClient.from_db(db, body.shop_id)
        async with client:
            writer = TikTokWriter(db, user, client, body.shop_id)
            preview = await writer.preview_price_update(sku_changes)
    except ValueError as e:
        raise HTTPException(400, f"Init TikTok client gagal: {pesan_galat(e)}")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("preview_price_update unhandled error")
        raise HTTPException(500, f"Preview error: {type(e).__name__}: {str(e)[:300]}")

    return {
        "action":              preview.action,
        "items":               preview.items,
        "confirmation_token":  preview.confirmation_token,
        "valid_until_seconds": preview.valid_until_seconds,
        "warnings":            preview.warnings,
        "errors":              preview.errors,
        "ready_to_execute":    not preview.errors and bool(preview.confirmation_token),
    }


@router.post("/price/execute")
async def execute_price_update(
    body: ExecuteIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin", "staff")),
):
    """
    Execute price update setelah user confirm di preview.
    Memerlukan confirmation_token dari /preview.
    Kalau scope `seller.product.write` belum granted, TikTok API call akan
    return error code — kita capture + log + return ke user.
    """
    try:
        client = await TikTokClient.from_db(db, body.shop_id)
        async with client:
            writer = TikTokWriter(db, user, client, body.shop_id)
            result = await writer.execute_price_update(
                body.confirmation_token,
                ip_address=get_client_ip(request),
            )
    except ValueError as e:
        raise HTTPException(400, f"Execute price update gagal: {pesan_galat(e)}")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("execute_price_update unhandled error")
        raise HTTPException(500, f"Execute error: {type(e).__name__}: {str(e)[:300]}")

    return result


@router.post("/flash/duplicate")
async def duplicate_flash(
    shop_id: str = Query(...),
    hours: int = Query(3, ge=1, le=24),
    delay_min: int = Query(120, ge=60, le=1440),
    activity_type: str = Query("FLASHSALE"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin", "staff")),
):
    import time as _t
    from services.tiktok_flash import duplicate_last_flash_sale
    begin = int(_t.time()) + delay_min * 60
    res = await duplicate_last_flash_sale(db, shop_id, begin, begin + hours * 3600,
                                          activity_type=activity_type)
    return res


class BuildFlashIn(BaseModel):
    harga: dict[str, int] = Field(default_factory=dict,
                                  description="tiktok_product_id -> harga flash (menimpa flash sale terakhir)")


@router.post("/flash/build")
async def build_flash(
    body: BuildFlashIn | None = None,
    shop_id: str = Query(...),
    top_n: int = Query(200, ge=1, le=300),
    day_offset: int = Query(1, ge=0, le=6),
    start_hour: int = Query(6, ge=0, le=23),
    end_hour: int = Query(23, ge=0, le=23),
    pratinjau: bool = Query(False, description="True = hanya hitung, tidak menulis ke TikTok"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin", "staff")),
):
    from datetime import datetime, timezone, timedelta
    from services.tiktok_flash import build_tiktok_flash_sale
    WIB = timezone(timedelta(hours=7))
    now = datetime.now(WIB)
    target = now + timedelta(days=day_offset)
    begin = target.replace(hour=start_hour, minute=0, second=0, microsecond=0)
    end = target.replace(hour=end_hour, minute=59, second=0, microsecond=0)
    begin = max(begin, now + timedelta(hours=1))     # TikTok minta begin di masa depan
    if begin >= end:
        return {"status": "error", "error": "Jendela waktu tidak valid (begin >= end)"}
    return await build_tiktok_flash_sale(db, shop_id, int(begin.timestamp()),
                                         int(end.timestamp()), top_n=top_n,
                                         pratinjau=pratinjau,
                                         harga_timpa=(body.harga if body else None))


@router.get("/flash/pratinjau")
async def pratinjau_flash(
    shop_id: str = Query(...),
    day_offset: int = Query(1, ge=0, le=6),
    top_n: int = Query(200, ge=1, le=300),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin", "staff")),
):
    """HANYA-BACA — produk yang akan masuk flash sale otomatis beserta harganya
    (satu harga per produk), dan yang tidak ikut beserta alasannya. Tidak
    menulis apa pun ke TikTok."""
    from datetime import datetime, timezone, timedelta
    from services.tiktok_flash import build_tiktok_flash_sale
    WIB = timezone(timedelta(hours=7))
    target = datetime.now(WIB) + timedelta(days=day_offset)
    begin = target.replace(hour=6, minute=0, second=0, microsecond=0)
    return await build_tiktok_flash_sale(db, shop_id, int(begin.timestamp()),
                                         int(begin.timestamp()) + 3600, top_n=top_n,
                                         pratinjau=True)


@router.post("/flash/cleanup")
async def cleanup_flash(
    shop_id: str = Query(...),
    prefix: str = Query(r"^Flash Sale \d\d/\d\d"),
    only_type: str | None = Query(None, description="Batasi ke satu activity_type, mis. FIXED_PRICE"),
    termasuk_berjalan: bool = Query(False, description="True = ikut matikan promo yang SEDANG berjalan"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin", "staff")),
):
    """Nonaktifkan activity UPCOMING dgn nama cocok `prefix` (bersih-bersih test).

    `only_type` penting sejak otomasi pindah ke FLASHSALE: promo lama
    (FIXED_PRICE "Diskon produk") dan yang baru memakai pola nama YANG SAMA,
    jadi tanpa saringan tipe pembersihan ikut mematikan flash sale yang benar.
    """
    from services.tiktok_flash import deactivate_activities
    return await deactivate_activities(db, shop_id, prefix, only_type=only_type,
                                       termasuk_berjalan=termasuk_berjalan)


@router.get("/quota")
async def get_write_quota(
    shop_id: str = Query(...),
    user: User = Depends(require_role("superadmin", "staff")),
):
    return {
        "shop_id":     shop_id,
        "write_total": get_remaining_quota(shop_id, "write"),
        "write_price": get_remaining_quota(shop_id, "write_price"),
        "write_promo": get_remaining_quota(shop_id, "write_promo"),
    }


class PromoExpandIn(BaseModel):
    seller_skus: list[str] = Field(..., min_length=1, max_length=50)


@router.post("/promo/expand")
async def expand_promo_skus(
    body: PromoExpandIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin", "staff")),
):
    from services.tiktok_writer import expand_skus_to_products
    from models.models import TikTokStockSnapshot
    from sqlalchemy import select
    skus = await expand_skus_to_products(db, body.seller_skus)
    rows = (await db.execute(
        select(TikTokStockSnapshot.seller_sku, TikTokStockSnapshot.product_name)
        .where(TikTokStockSnapshot.seller_sku.in_(skus))
    )).all()
    name_by = {r.seller_sku: r.product_name for r in rows}
    items = [{"seller_sku": s, "nama_produk": name_by.get(s)} for s in skus]
    return {"seller_skus": skus, "items": items, "count": len(skus)}


@router.post("/promo/preview")
async def preview_promo_create(
    body: PromoCreatePreviewIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin", "staff")),
):
    try:
        client = await TikTokClient.from_db(db, body.shop_id)
        async with client:
            writer = TikTokWriter(db, user, client, body.shop_id)
            preview = await writer.preview_promo_create(
                nama=body.nama,
                seller_skus=body.seller_skus,
                discount_pct=body.discount_pct,
                begin_time=body.begin_time,
                end_time=body.end_time,
                whole_product=body.whole_product,
            )
    except ValueError as e:
        raise HTTPException(400, f"Init TikTok client gagal: {pesan_galat(e)}")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("preview_promo_create unhandled error")
        raise HTTPException(500, f"Preview error: {type(e).__name__}: {str(e)[:300]}")

    return {
        "action":              preview.action,
        "items":               preview.items,
        "confirmation_token":  preview.confirmation_token,
        "valid_until_seconds": preview.valid_until_seconds,
        "warnings":            preview.warnings,
        "errors":              preview.errors,
        "meta":                preview.meta,
        "ready_to_execute":    not preview.errors and bool(preview.confirmation_token),
    }


@router.post("/promo/execute")
async def execute_promo_create(
    body: ExecuteIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin", "staff")),
):
    try:
        client = await TikTokClient.from_db(db, body.shop_id)
        async with client:
            writer = TikTokWriter(db, user, client, body.shop_id)
            result = await writer.execute_promo_create(
                body.confirmation_token,
                ip_address=get_client_ip(request),
            )
    except ValueError as e:
        raise HTTPException(400, f"Execute promo create gagal: {pesan_galat(e)}")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("execute_promo_create unhandled error")
        raise HTTPException(500, f"Execute error: {type(e).__name__}: {str(e)[:300]}")

    if result.get("status") == "ok":
        import asyncio
        from config.database import AsyncSessionLocal
        from services.tiktok_promotion_sync import sync_tiktok_promotions

        async def _bg_sync():
            try:
                async with AsyncSessionLocal() as bg_db:
                    await sync_tiktok_promotions(bg_db, body.shop_id)
                logger.info("Auto promo sync OK after create, shop=%s", body.shop_id)
            except Exception as e:
                logger.warning("Auto promo sync after create gagal: %s", e)

        asyncio.create_task(_bg_sync())
        result["auto_sync_triggered"] = True
    else:
        result["auto_sync_triggered"] = False

    return result


@router.post("/promo/update-price/preview")
async def preview_promo_price_update(
    body: PromoPriceUpdatePreviewIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin", "staff")),
):
    try:
        client = await TikTokClient.from_db(db, body.shop_id)
        async with client:
            writer = TikTokWriter(db, user, client, body.shop_id)
            preview = await writer.preview_promo_price_update(
                activity_id=body.activity_id,
                changes=[c.model_dump() for c in body.changes],
            )
    except ValueError as e:
        raise HTTPException(400, f"Init TikTok client gagal: {pesan_galat(e)}")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("preview_promo_price_update unhandled error")
        raise HTTPException(500, f"Preview error: {type(e).__name__}: {str(e)[:300]}")

    return {
        "action":              preview.action,
        "items":               preview.items,
        "confirmation_token":  preview.confirmation_token,
        "valid_until_seconds": preview.valid_until_seconds,
        "warnings":            preview.warnings,
        "errors":              preview.errors,
        "meta":                preview.meta,
        "ready_to_execute":    not preview.errors and bool(preview.confirmation_token),
    }


@router.post("/promo/update-price/execute")
async def execute_promo_price_update(
    body: ExecuteIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin", "staff")),
):
    try:
        client = await TikTokClient.from_db(db, body.shop_id)
        async with client:
            writer = TikTokWriter(db, user, client, body.shop_id)
            result = await writer.execute_promo_price_update(
                body.confirmation_token,
                ip_address=get_client_ip(request),
            )
    except ValueError as e:
        raise HTTPException(400, f"Execute gagal: {pesan_galat(e)}")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("execute_promo_price_update unhandled error")
        raise HTTPException(500, f"Execute error: {type(e).__name__}: {str(e)[:300]}")

    if result.get("status") == "ok":
        import asyncio
        from config.database import AsyncSessionLocal
        from services.tiktok_promotion_sync import sync_tiktok_promotions

        async def _bg_sync():
            try:
                async with AsyncSessionLocal() as bg_db:
                    await sync_tiktok_promotions(bg_db, body.shop_id)
            except Exception as e:
                logger.warning("Auto promo sync after update gagal: %s", e)

        asyncio.create_task(_bg_sync())
        result["auto_sync_triggered"] = True

    return result


class TambahProdukPromo(BaseModel):
    activity_id: str = Field(..., description="Activity TikTok yang sudah ada")
    harga: dict[str, int] = Field(..., description="tiktok_product_id -> harga")


@router.post("/promo/tambah-produk")
async def tambah_produk_promo(
    body: TambahProdukPromo,
    shop_id: str = Query(...),
    terapkan: bool = Query(False, description="False = pratinjau saja"),
    ubah_harga: bool = Query(False, description="True = produk yang sudah ada ikut diberi harga baru"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin")),
):
    """Tambahkan produk ke activity yang SUDAH ADA, tanpa mengganggu isinya.

    Dipakai untuk memindahkan produk ke promo diskon milik seller yang sudah
    berjalan lama (mis. "DISKON TETAP") alih-alih membuat promo baru.

    KENAPA BACA-GABUNG-TULIS, bukan langsung kirim yang baru: belum diketahui
    apakah `PUT .../products` MENAMBAH atau MENGGANTI daftar produk. Kalau
    mengganti, mengirim hanya produk baru akan MENGHAPUS puluhan produk yang
    sudah ada di promo itu. Membaca seluruh isi lalu mengirim gabungannya aman
    pada kedua kemungkinan.

    Harga produk lama disalin APA ADANYA, kecuali `ubah_harga=true` dan produk
    itu disebut di `harga` — baru saat itulah harganya diganti.
    """
    from services.tiktok_client import TikTokClient

    client = await TikTokClient.from_db(db, shop_id)
    await db.commit()

    async with client:
        detail = await client._get(f"/promotion/202309/activities/{body.activity_id}")
        act = detail.get("activity") if isinstance(detail.get("activity"), dict) else detail
        lama = [p for p in (act.get("products") or []) if isinstance(p, dict)]
        id_lama = {str(p.get("id")) for p in lama}

        sudah_ada = [pid for pid in body.harga if pid in id_lama]
        baru = {pid: h for pid, h in body.harga.items() if pid not in id_lama}

        diubah = {}
        if ubah_harga:
            for p in lama:
                pid = str(p.get("id"))
                lama_h = str((p.get("activity_price") or {}).get("amount") or 0)
                if pid in body.harga and str(body.harga[pid]) != lama_h:
                    diubah[pid] = {"dari": lama_h, "ke": str(body.harga[pid])}

        gabungan = [
            {"id": str(p.get("id")),
             "activity_price_amount": (str(body.harga[str(p.get("id"))])
                                       if str(p.get("id")) in diubah else
                                       str((p.get("activity_price") or {}).get("amount") or 0)),
             "quantity_limit": p.get("quantity_limit", -1),
             "quantity_per_user": p.get("quantity_per_user", -1)}
            for p in lama
        ] + [
            {"id": str(pid), "activity_price_amount": str(h),
             "quantity_limit": -1, "quantity_per_user": -1}
            for pid, h in baru.items()
        ]

        pratinjau = {
            "activity_id": body.activity_id,
            "nama": act.get("title"),
            "produk_lama": len(lama),
            "akan_ditambah": len(baru),
            "sudah_ada_dilewati": [pid for pid in sudah_ada if pid not in diubah],
            "total_setelah": len(gabungan),
            "harga_baru": baru,
            "harga_diubah": diubah,
        }
        if not terapkan:
            return {"status": "pratinjau", **pratinjau,
                    "catatan": "Jalankan ulang dengan terapkan=true untuk menerapkan."}
        if not baru and not diubah:
            return {"status": "skip", **pratinjau, "error": "Tak ada produk baru atau harga yang berubah"}

        try:
            await client._put(f"/promotion/202309/activities/{body.activity_id}/products",
                              payload={"activity_id": str(body.activity_id),
                                       "products": gabungan})
        except Exception as e:
            return {"status": "error", **pratinjau, "error": pesan_galat(e)[:400]}

        # Verifikasi, bukan asumsi: baca ulang dan pastikan jumlahnya naik dan
        # produk lama tidak hilang.
        ulang = await client._get(f"/promotion/202309/activities/{body.activity_id}")
        a2 = ulang.get("activity") if isinstance(ulang.get("activity"), dict) else ulang
        sesudah = [p for p in (a2.get("products") or []) if isinstance(p, dict)]
        id_sesudah = {str(p.get("id")) for p in sesudah}
        hilang = sorted(id_lama - id_sesudah)
        harga_sesudah = {str(p.get("id")): str((p.get("activity_price") or {}).get("amount"))
                         for p in sesudah}
        tidak_berubah = sorted(pid for pid, d in diubah.items()
                               if harga_sesudah.get(pid) != d["ke"])

        return {
            "status": "ok" if not hilang else "peringatan",
            **pratinjau,
            "terbaca_setelah": len(sesudah),
            "produk_lama_hilang": hilang,
            "harga_diubah_gagal": tidak_berubah,
            "catatan": ("Produk lama HILANG: PUT ternyata mengganti, bukan menambah."
                        if hilang else "Produk lama utuh."),
        }


# ── Atur pengiriman (Ship Package) ──────────────────────────────────────────
# MENULIS ke TikTok. Urutan: pratinjau (baca, staff) → execute (superadmin, token konfirmasi).

class AturKirimIn(BaseModel):
    package_id: str = Field(..., min_length=1)
    shop_id: str | None = None
    konfirmasi: str = Field(..., min_length=1)
    paksa_preorder: bool = False


async def _baca_paket(client, package_id: str) -> tuple[dict, int | None]:
    detail = await client._get(f"/fulfillment/202309/packages/{package_id}", {})
    order_ids = [str(o.get("id")) for o in (detail.get("orders") or []) if o.get("id")]
    batas = None
    if order_ids:
        pesanan = await client.get_order_details(order_ids[:1])
        if pesanan:
            raw = pesanan[0].raw or {}
            batas = raw.get("shipping_due_time") or raw.get("rts_sla_time")
    return detail, batas


@router.get("/atur-kirim/pratinjau")
async def atur_kirim_pratinjau(
    package_id: str = Query(...),
    shop_id: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin", "staff")),
):
    import time
    from services.tiktok_atur_kirim import METODE, evaluasi, sidik
    from services.tiktok_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids or (shop_id and shop_id not in shop_ids):
        raise HTTPException(status_code=400, detail="Toko TikTok tidak terhubung.")
    client = await TikTokClient.from_db(db, shop_id or shop_ids[0])
    await db.commit()
    async with client:
        detail, batas = await _baca_paket(client, package_id)
    status = detail.get("package_status")
    ev = evaluasi(status, batas, int(time.time()))
    return {
        "package_id": package_id, "shop_id": shop_id or shop_ids[0],
        "status_paket": status, "sub_status": detail.get("package_sub_status"),
        "kurir": detail.get("shipping_provider_name"), "opsi": detail.get("delivery_option_name"),
        "pesanan": [o.get("id") for o in (detail.get("orders") or [])],
        "berat_gram": (detail.get("weight") or {}).get("value"),
        "batas_kirim": batas, "metode": METODE, **ev,
        "konfirmasi": sidik(package_id, status or "", METODE) if ev["dapat_diatur"] else None,
    }


@router.post("/atur-kirim/execute")
async def atur_kirim_execute(
    body: AturKirimIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin")),
):
    """MENULIS ke TikTok: atur pengiriman SATU paket (jemput). Hitung ulang kondisi, tolak bila
    berubah dari pratinjau, baca ulang paket setelahnya."""
    import hmac
    import time
    from services.audit_service import log_action
    from services.tiktok_atur_kirim import METODE, evaluasi, sidik
    from services.tiktok_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids or (body.shop_id and body.shop_id not in shop_ids):
        raise HTTPException(status_code=400, detail="Toko TikTok tidak terhubung.")
    shop = body.shop_id or shop_ids[0]
    client = await TikTokClient.from_db(db, shop)
    await db.commit()
    async with client:
        detail, batas = await _baca_paket(client, body.package_id)
        status = detail.get("package_status")
        ev = evaluasi(status, batas, int(time.time()))
        if not ev["dapat_diatur"]:
            raise HTTPException(status_code=409, detail=ev["alasan_tolak"])
        if not hmac.compare_digest(body.konfirmasi, sidik(body.package_id, status, METODE)):
            raise HTTPException(status_code=409, detail="Kondisi paket berubah sejak pratinjau, ulangi pratinjau.")
        if ev["preorder_dugaan"] and not body.paksa_preorder:
            raise HTTPException(
                status_code=409,
                detail=(f"Batas kirim {ev['hari_ke_batas_kirim']} hari lagi, tampak pre-order. "
                        "Atur hanya bila barang sudah siap (paksa_preorder=true)."))
        hasil = await client._post(f"/fulfillment/202309/packages/{body.package_id}/ship",
                                   {"handover_method": METODE})
        sesudah = await client._get(f"/fulfillment/202309/packages/{body.package_id}", {})
    await log_action(db, user=user, action="TIKTOK_ATUR_KIRIM", resource_type="tiktok_package",
                     resource_id=body.package_id,
                     detail={"sebelum": status, "sesudah": sesudah.get("package_status"),
                             "metode": METODE, "paksa_preorder": body.paksa_preorder},
                     ip_address=get_client_ip(request))
    await db.commit()
    return {"status": "ok", "sebelum": status, "sesudah": sesudah.get("package_status"),
            "sub_status": sesudah.get("package_sub_status"),
            "resi": sesudah.get("tracking_number") or sesudah.get("last_mile_tracking_number"),
            "balasan": str(hasil)[:300]}


@router.get("/voucher/pratinjau")
async def voucher_pratinjau(
    kode: str = Query(..., max_length=40),
    tier: str = Query(..., max_length=80),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin")),
):
    """Read-only: the exact TikTok coupon one Rekomendasi Voucher setting would create, plus a 5-minute
    confirmation token that carries that body."""
    from services import tiktok_voucher_tulis as tv
    from services.tiktok_sync import get_connected_shop_ids
    from services.write_token import sign_action_token

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=400, detail="Toko TikTok tidak terhubung.")
    try:
        p = await tv.pratinjau(db, kode, tier)
    except (ValueError, LookupError) as e:
        raise HTTPException(status_code=409, detail=str(e))
    p["konfirmasi"] = sign_action_token(action="tiktok_voucher_buat", params={"body": p["body"]},
                                        user_id=user.id, shop_id=shop_ids[0])
    return p


class VoucherBuatIn(BaseModel):
    konfirmasi: str = Field(..., min_length=20)


@router.post("/voucher/buat")
async def voucher_buat(
    body: VoucherBuatIn,
    request: Request,
    latar: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin")),
):
    """MENULIS ke TikTok: buat SATU voucher persis seperti pratinjau, lalu baca ulang dari TikTok."""
    import time

    import httpx

    from services import tiktok_voucher_tulis as tv
    from services.audit_service import log_action
    from services.tiktok_sync import get_connected_shop_ids
    from services.write_token import verify_action_token

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=400, detail="Toko TikTok tidak terhubung.")
    shop = shop_ids[0]
    kupon = verify_action_token(body.konfirmasi, expected_action="tiktok_voucher_buat",
                                user_id=user.id, shop_id=shop)["params"]["body"]
    if kupon["claim_duration"]["start_time"] <= time.time() + 60:
        raise HTTPException(status_code=409, detail="Waktu mulai voucher sudah lewat. Buka pratinjau lagi.")
    client = await TikTokClient.from_db(db, shop)
    await db.commit()
    try:
        async with client:
            hasil = await tv.buat(client, kupon)
    except Exception as e:  # noqa: BLE001 — every failure is logged, then reported as sure or unsure
        pesan = pesan_galat(e)
        ragu = isinstance(e, httpx.TransportError) or tv.tidak_pasti(pesan)
        await log_action(db, user=user, action="TIKTOK_VOUCHER_BUAT_GAGAL", resource_type="tiktok_coupon",
                         resource_id=kupon["title"],
                         detail={"body": kupon, "galat": pesan[:800], "tidak_pasti": ragu},
                         ip_address=get_client_ip(request))
        await db.commit()
        if ragu:
            raise HTTPException(status_code=502, detail=(
                "Hasilnya belum pasti. Cek daftar voucher di Seller Center sebelum mencoba lagi. " + pesan[:300]))
        raise HTTPException(status_code=409, detail="Ditolak TikTok: " + pesan[:400])
    await log_action(db, user=user, action="TIKTOK_VOUCHER_BUAT", resource_type="tiktok_coupon",
                     resource_id=hasil["coupon_id"], detail={"body": kupon, "baca_ulang": hasil["baca_ulang"]},
                     ip_address=get_client_ip(request))
    await db.commit()
    latar.add_task(_segarkan_promo_tiktok, shop)
    return {"status": "ok", "judul": kupon["title"], **hasil}


async def _segarkan_promo_tiktok(shop_id: str) -> None:
    """So the new voucher shows up as active on the recommendation page without waiting for the next sync."""
    from config.database import AsyncSessionLocal
    from services.tiktok_promotion_sync import sync_tiktok_promotions
    try:
        async with AsyncSessionLocal() as db:
            await sync_tiktok_promotions(db, shop_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("Sinkron promo setelah buat voucher gagal: %s", str(e)[:200])
