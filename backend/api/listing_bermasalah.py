from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from services.listing_health import STATUS_BERMASALAH, bermasalah

router = APIRouter(tags=["listing"])


@router.get("/report/listing-bermasalah")
async def listing_bermasalah(db: AsyncSession = Depends(get_db)):
    rows = []
    for mp in STATUS_BERMASALAH:
        rows += await bermasalah(db, mp)
    return {"total": len(rows), "items": sorted(rows, key=lambda r: (r["marketplace"], r["status"], r["nama"] or ""))}
