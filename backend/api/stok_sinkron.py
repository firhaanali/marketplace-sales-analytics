"""Sinkron Stok per produk — tampilan gaya BigSeller + rencana stok.

TIDAK ADA ENDPOINT YANG MENULIS KE MARKETPLACE. Perubahan dari halaman
disimpan sebagai rencana (`stok_rencana`) dan bisa dipratinjau: apa yang
akan dikirim ke tiap kanal, mana yang ditolak, mana yang basi. Pengiriman
sungguhan baru dibuat saat BigSeller dimatikan.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from deps.auth import get_client_ip, require_role
from models.models import User
from services.audit_service import log_action
from services.stock_sync import (
    SARINGAN, RencanaTidakValid, hapus_rencana, muat_produk,
    pratinjau_rencana, simpan_rencana,
)
from services.galat import pesan_galat

router = APIRouter(prefix="/report/sinkron-stok", tags=["sinkron-stok"])

_staff = Depends(require_role("superadmin", "staff"))


class ItemRencana(BaseModel):
    seller_sku: str = Field(..., min_length=1, max_length=200)
    stok_target: int = Field(..., ge=0, le=1_000_000)


class BodyRencana(BaseModel):
    items: list[ItemRencana] = Field(..., min_length=1, max_length=2000)


class BodyHapus(BaseModel):
    # None = hapus SEMUA rencana
    seller_skus: list[str] | None = None


@router.get("/produk")
async def get_produk(
    q: str | None = Query(None, description="nama produk / SKU"),
    saring: str = Query("semua", description="|".join(SARINGAN)),
    page: int = Query(1, ge=1),
    db: AsyncSession = Depends(get_db),
):
    if saring not in SARINGAN:
        raise HTTPException(422, f"saring harus salah satu: {', '.join(SARINGAN)}")
    try:
        return await muat_produk(db, q=q, saring=saring, page=page)
    except (ProgrammingError, OperationalError):
        await db.rollback()
        return {"status": "snapshot_belum_ada",
                "catatan": "Jalankan refresh inventory lebih dulu."}


@router.get("/rencana/pratinjau")
async def get_pratinjau(db: AsyncSession = Depends(get_db)):
    return await pratinjau_rencana(db)


@router.put("/rencana")
async def put_rencana(
    body: BodyRencana,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = _staff,
):
    try:
        hasil = await simpan_rencana(db, [i.model_dump() for i in body.items],
                                     oleh=user.username)
    except RencanaTidakValid as e:
        await db.rollback()
        raise HTTPException(422, pesan_galat(e))
    await log_action(db, user=user, action="SIMPAN_RENCANA_STOK",
                     resource_type="stok_rencana",
                     resource_id=",".join(h["seller_sku"] for h in hasil)[:200],
                     detail={"items": hasil[:200], "jumlah": len(hasil)},
                     ip_address=get_client_ip(request))
    await db.commit()
    return {"status": "ok", "disimpan": len(hasil)}


@router.delete("/rencana")
async def delete_rencana(
    body: BodyHapus,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = _staff,
):
    n = await hapus_rencana(db, body.seller_skus)
    await log_action(db, user=user, action="HAPUS_RENCANA_STOK",
                     resource_type="stok_rencana",
                     resource_id="SEMUA" if body.seller_skus is None
                     else ",".join(body.seller_skus)[:200],
                     detail={"jumlah": n}, ip_address=get_client_ip(request))
    await db.commit()
    return {"status": "ok", "dihapus": n}
