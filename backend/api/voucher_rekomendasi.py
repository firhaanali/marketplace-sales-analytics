from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from deps.auth import require_role
from services.voucher_rekomendasi import laporan

router = APIRouter(tags=["voucher-rekomendasi"])


@router.get("/report/voucher-rekomendasi")
async def voucher_rekomendasi(marketplace: str = Query("tiktok", pattern="^(tiktok|shopee|lazada)$"),
                              db: AsyncSession = Depends(get_db)):
    return await laporan(db, marketplace)


@router.get("/report/voucher-rekomendasi/shopee-otomatis",
            dependencies=[Depends(require_role("superadmin", "staff"))])
async def pratinjau_voucher_otomatis_shopee(db: AsyncSession = Depends(get_db)):
    from config.settings import settings
    from services.shopee_promo import rencana_auto_voucher
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "tanpa_toko"}
    return {"aktif": settings.SHOPEE_VOUCHER_AUTO, **await rencana_auto_voucher(db, shop_ids[0])}
