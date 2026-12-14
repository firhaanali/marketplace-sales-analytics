from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from services.cod_risk import (
    get_cod_risk_summary,
    get_cod_risk_buyers,
    get_cod_risk_addresses,
    get_cod_risk_orders,
    get_cod_open_orders,
)

router = APIRouter(prefix="/cod-risk", tags=["cod-risk"])


@router.get("/health")
async def health():
    return {"status": "ok", "module": "cod-risk"}


@router.get("/summary")
async def summary(
    bulan: str | None = Query(None),
    marketplace: str | None = Query(None),
    include_fake: bool = Query(False),
    db: AsyncSession = Depends(get_db),
):
    return await get_cod_risk_summary(
        db=db,
        bulan=bulan,
        marketplace=marketplace,
        include_fake=include_fake,
    )


@router.get("/buyers")
async def buyers(
    bulan: str | None = Query(None),
    marketplace: str | None = Query(None),
    include_fake: bool = Query(False),
    min_score: int = Query(0, ge=0, le=100),
    limit: int = Query(50, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    return await get_cod_risk_buyers(
        db=db,
        bulan=bulan,
        marketplace=marketplace,
        include_fake=include_fake,
        min_score=min_score,
        limit=limit,
    )


@router.get("/addresses")
async def addresses(
    bulan: str | None = Query(None),
    marketplace: str | None = Query(None),
    include_fake: bool = Query(False),
    min_score: int = Query(0, ge=0, le=100),
    limit: int = Query(50, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    return await get_cod_risk_addresses(
        db=db,
        bulan=bulan,
        marketplace=marketplace,
        include_fake=include_fake,
        min_score=min_score,
        limit=limit,
    )


@router.get("/orders")
async def orders(
    bulan: str | None = Query(None),
    marketplace: str | None = Query(None),
    include_fake: bool = Query(False),
    limit: int = Query(100, ge=1, le=1000),
    buyer_username: str | None = Query(None),
    address_key: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    return await get_cod_risk_orders(
        db=db,
        bulan=bulan,
        marketplace=marketplace,
        include_fake=include_fake,
        limit=limit,
        buyer_username=buyer_username,
        address_key=address_key,
    )

@router.get("/open-orders")
async def open_orders(
    marketplace: str | None = Query(None),
    min_score: int = Query(60, ge=0, le=100),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    return await get_cod_open_orders(db=db, marketplace=marketplace, min_score=min_score, limit=limit)
