from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from models.models import User
from deps.auth import require_role
from services.hasil_promo import catat, daftar

router = APIRouter(tags=["hasil-promo"])


class EksperimenIn(BaseModel):
    jenis: str = Field(..., pattern="^(addon|flash|voucher|bundle|diskon)$")
    marketplace: str = Field(..., pattern="^(tiktok|shopee|lazada)$")
    nama: str = Field(..., min_length=3, max_length=255)
    external_id: str | None = Field(None, max_length=100)
    mulai_at: datetime
    berakhir_at: datetime
    skus: list[str] = Field(..., min_length=1, max_length=100)
    tujuan: str | None = Field(None, max_length=255)
    catatan: str | None = Field(None, max_length=1000)

    @model_validator(mode="after")
    def _waktu_wajar(self):
        if self.mulai_at.tzinfo is None or self.berakhir_at.tzinfo is None:
            raise ValueError("waktu wajib menyertakan zona")
        if not (0 < (self.berakhir_at - self.mulai_at).days <= 366):
            raise ValueError("durasi promo harus 1–366 hari")
        sekarang = datetime.now(timezone.utc)
        if abs((self.mulai_at - sekarang).days) > 730:
            raise ValueError("mulai_at di luar rentang wajar")
        if any(not s.strip() or len(s) > 255 for s in self.skus):
            raise ValueError("seller_sku tidak valid")
        return self


@router.get("/report/hasil-promo")
async def get_hasil_promo(limit: int = Query(50, ge=1, le=200), db: AsyncSession = Depends(get_db)):
    return {"items": await daftar(db, limit)}


@router.post("/report/hasil-promo")
async def daftarkan(body: EksperimenIn, db: AsyncSession = Depends(get_db),
                    user: User = Depends(require_role("superadmin", "staff"))):
    e = await catat(db, shop_id=None, oleh=user.username, **body.model_dump())
    await db.commit()
    return {"id": e.id}
