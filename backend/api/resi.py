"""Resi semua marketplace dalam satu jalur: daftar, cetak (PDF gabungan), catatan cetak, atur pengiriman.

Baca & cetak: staff. Atur pengiriman (MENULIS ke marketplace): pratinjau staff, eksekusi superadmin
dengan token konfirmasi dari pratinjau.
"""
from __future__ import annotations

import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from config.logging_config import get_logger
from deps.auth import get_client_ip, get_current_user, require_role
from models.models import User
from services import resi_multi
from services.galat import pesan_galat

logger = get_logger(__name__)
router = APIRouter(prefix="/api/resi", tags=["resi"])

Marketplace = Literal["tiktok", "shopee", "lazada"]


@router.get("/siap-cetak")
async def siap_cetak(hari: int = Query(14, ge=1, le=30), db: AsyncSession = Depends(get_db)):
    from api.tiktok_sync import resi_siap_cetak

    daftar, belum, gagal = [], [], []
    try:
        tt = await resi_siap_cetak(hari=hari, db=db)
        if tt.get("status") == "ok":
            daftar += [{**r, "marketplace": "tiktok"} for r in tt["daftar"]]
            belum += [{**r, "marketplace": "tiktok"} for r in tt["daftar_belum_diatur"]]
            gagal += [{**g, "toko": f"TikTok {g['toko']}"} for g in tt.get("toko_gagal") or []]
    except HTTPException as e:
        await db.rollback()
        gagal.append({"shop_id": "-", "toko": "TikTok", "galat": str(e.detail)[:200]})

    for fn in (resi_multi.daftar_shopee, resi_multi.daftar_lazada):
        s, b, g = await fn(db, hari)
        daftar += s
        belum += b
        gagal += g

    catatan = await resi_multi.baca_catatan(db, [(r["marketplace"], r["package_id"]) for r in daftar if r.get("package_id")])
    for r in daftar:
        r["cetak"] = catatan.get((r["marketplace"], r.get("package_id")))

    per_mp = {mp: {"siap_cetak": sum(r["marketplace"] == mp for r in daftar),
                   "belum_diatur": sum(r["marketplace"] == mp for r in belum)}
              for mp in ("tiktok", "shopee", "lazada")}
    return {"status": "ok", "siap_cetak": len(daftar), "belum_diatur": len(belum),
            "sudah_dicetak": sum(1 for r in daftar if r["cetak"]),
            "per_marketplace": per_mp, "daftar": daftar, "daftar_belum_diatur": belum,
            "toko_gagal": gagal}


class PaketIn(BaseModel):
    marketplace: Marketplace
    package_id: str = Field(..., min_length=1)
    shop_id: str | None = None
    order_id: str | None = None


class CetakIn(BaseModel):
    paket: list[PaketIn] = Field(..., min_length=1, max_length=50)


def _pesan_galat(e: Exception) -> HTTPException:
    pesan = str(e)
    if "21042104" in pesan:
        return HTTPException(409, "Pengiriman paket belum diatur, jadi resinya belum terbit. Atur pengiriman dulu.")
    if "21042102" in pesan:
        return HTTPException(409, "Paket sudah dijemput kurir, resi tidak bisa dicetak lagi lewat API.")
    if isinstance(e, ValueError):
        return HTTPException(409, pesan[:300])
    return HTTPException(502, pesan[:300])


@router.post("/cetak")
async def cetak(body: CetakIn, db: AsyncSession = Depends(get_db),
                user: User = Depends(get_current_user)):
    paket = [p.model_dump() for p in body.paket]
    try:
        pdf = await resi_multi.dokumen(db, paket)
    except Exception as e:
        await db.rollback()
        logger.warning("Cetak resi gagal: %s", e)
        raise _pesan_galat(e)
    await resi_multi.catat_cetak(db, paket, user.username)
    nama = f"resi-{time.strftime('%Y%m%d-%H%M')}.pdf"
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{nama}"'})


class BatalIn(BaseModel):
    marketplace: Marketplace
    package_id: str = Field(..., min_length=1)


@router.post("/cetak/batal")
async def batal(body: BatalIn, db: AsyncSession = Depends(get_db)):
    await resi_multi.batal_cetak(db, body.marketplace, body.package_id)
    return {"status": "ok"}


@router.get("/atur/pratinjau")
async def atur_pratinjau(marketplace: Marketplace, package_id: str, shop_id: str | None = None,
                         db: AsyncSession = Depends(get_db),
                         user: User = Depends(require_role("superadmin", "staff"))):
    if marketplace == "tiktok":
        from api.tiktok_write import atur_kirim_pratinjau
        return {"marketplace": "tiktok", **await atur_kirim_pratinjau(package_id=package_id, shop_id=shop_id,
                                                                     db=db, user=user)}
    if not shop_id:
        raise HTTPException(400, "shop_id wajib untuk Shopee/Lazada.")
    fn = resi_multi.atur_shopee_pratinjau if marketplace == "shopee" else resi_multi.atur_lazada_pratinjau
    try:
        d = await fn(db, package_id, shop_id)
    except Exception as e:
        await db.rollback()
        raise _pesan_galat(e)
    batas = d.get("batas_kirim")
    return {"marketplace": marketplace, "package_id": package_id, "shop_id": shop_id,
            "sub_status": None, "berat_gram": None,
            "metode": resi_multi.METODE_SHOPEE if marketplace == "shopee" else resi_multi.METODE_LAZADA,
            "preorder_dugaan": False,
            "hari_ke_batas_kirim": round((batas - time.time()) / 86400, 1) if batas else None,
            **d}


class AturIn(BaseModel):
    marketplace: Marketplace
    package_id: str = Field(..., min_length=1)
    shop_id: str | None = None
    konfirmasi: str = Field(..., min_length=1)
    paksa_preorder: bool = False


@router.post("/atur/execute")
async def atur_execute(body: AturIn, request: Request, db: AsyncSession = Depends(get_db),
                       user: User = Depends(require_role("superadmin"))):
    """MENULIS ke marketplace: atur pengiriman satu pesanan/paket. Menolak bila kondisi berubah
    sejak pratinjau; membaca ulang hasilnya."""
    from services.audit_service import log_action

    if body.marketplace == "tiktok":
        from api.tiktok_write import AturKirimIn, atur_kirim_execute
        return await atur_kirim_execute(
            AturKirimIn(package_id=body.package_id, shop_id=body.shop_id, konfirmasi=body.konfirmasi,
                        paksa_preorder=body.paksa_preorder),
            request=request, db=db, user=user)
    if not body.shop_id:
        raise HTTPException(400, "shop_id wajib untuk Shopee/Lazada.")
    fn = resi_multi.atur_shopee_eksekusi if body.marketplace == "shopee" else resi_multi.atur_lazada_eksekusi
    try:
        hasil = await fn(db, body.package_id, body.shop_id, body.konfirmasi)
    except PermissionError as e:
        await db.rollback()
        raise HTTPException(409, pesan_galat(e))
    except Exception as e:
        await db.rollback()
        raise _pesan_galat(e)
    await log_action(db, user=user, action=f"{body.marketplace.upper()}_ATUR_KIRIM",
                     resource_type=f"{body.marketplace}_order", resource_id=body.package_id,
                     detail=hasil, ip_address=get_client_ip(request))
    await db.commit()
    return {"status": "ok", **hasil}
