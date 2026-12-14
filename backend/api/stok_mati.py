from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from services.stok_mati import laporan

router = APIRouter(tags=["stok-mati"])


@router.get("/report/stok-mati")
async def get_stok_mati(limit: int = Query(100, ge=1, le=500), db: AsyncSession = Depends(get_db)):
    return await laporan(db, limit)
