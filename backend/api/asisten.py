from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from services import asisten
from deps.auth import require_role

router = APIRouter(prefix="/asisten", tags=["asisten"])


class Tanya(BaseModel):
    pertanyaan: str = Field(..., min_length=2, max_length=500)


@router.post("/tanya")
async def tanya(body: Tanya, db: AsyncSession = Depends(get_db),
                _=Depends(require_role("superadmin", "staff"))):
    return await asisten.tanya(db, body.pertanyaan.strip())


class Setujui(BaseModel):
    marketplace: str = Field(..., pattern="^(shopee|tiktok|lazada)$")
    seller_sku: str = Field(..., min_length=1, max_length=120)
    sidik: str = Field(..., min_length=32, max_length=32)


@router.post("/setujui")
async def setujui(body: Setujui, db: AsyncSession = Depends(get_db),
                  user=Depends(require_role("superadmin"))):
    """MENULIS KE TOKO — satu usulan yang dilihat pemilik; gerbang dihitung ulang di eksekutor."""
    return await asisten.setujui(db, body.marketplace, body.seller_sku, body.sidik,
                                 oleh=f"web:{getattr(user, 'username', None) or user.id}")
