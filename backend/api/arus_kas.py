from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from services.arus_kas import prakiraan

router = APIRouter(tags=["arus-kas"])


@router.get("/report/arus-kas")
async def arus_kas(db: AsyncSession = Depends(get_db)):
    return await prakiraan(db)
