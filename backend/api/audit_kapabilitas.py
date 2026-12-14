from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from deps.auth import require_role
from models.models import User
from services.audit_mingguan import jalankan_audit, rincian_audit
from services.kapabilitas_api import pindai
from services.galat import pesan_galat

router = APIRouter(tags=["audit-kapabilitas"])


@router.get("/report/audit-mingguan")
async def get_audit_mingguan(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("superadmin")),
) -> dict:
    return await jalankan_audit(db)


@router.get("/report/audit-mingguan/rincian")
async def get_audit_rincian(
    kunci: str = Query(..., pattern="^(fee_positif|settlement_status_tidak_lunas|order_batal_status_salah)$"),
    contoh: int = Query(8, ge=1, le=30),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("superadmin")),
) -> dict:
    try:
        return await rincian_audit(db, kunci, contoh)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=pesan_galat(e))


@router.get("/api/kapabilitas/scan")
async def scan_kapabilitas_api(
    marketplace: str = Query(..., pattern="^(shopee|tiktok|lazada)$"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("superadmin")),
) -> dict:
    return await pindai(db, marketplace)
