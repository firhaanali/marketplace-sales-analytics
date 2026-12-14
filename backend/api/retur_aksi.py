from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from deps.auth import get_client_ip, require_role
from services import retur_aksi
from services.audit_service import log_action
from services.galat import pesan_galat

router = APIRouter(prefix="/report/retur-aksi", tags=["retur-aksi"])
_superadmin = Depends(require_role("superadmin"))


class BodyAksi(BaseModel):
    marketplace: str = Field(..., pattern="^(tiktok|shopee)$")
    return_sn: str = Field(..., min_length=5, max_length=64)
    setuju: bool
    alasan: str | None = Field(None, max_length=120)
    catatan: str | None = Field(None, max_length=500)
    email: str | None = Field(None, max_length=120)
    gambar: list[dict] | None = Field(None, max_length=5)


@router.get("/pilihan")
async def get_pilihan(marketplace: str = Query(..., pattern="^(tiktok|shopee)$"),
                      return_sn: str = Query(..., min_length=5, max_length=64),
                      db: AsyncSession = Depends(get_db), user=_superadmin):
    try:
        return await retur_aksi.pilihan(db, marketplace, return_sn)
    except retur_aksi.AksiDitolak as e:
        raise HTTPException(409, pesan_galat(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Marketplace: {pesan_galat(e)[:250]}")


@router.post("/unggah-bukti")
async def post_unggah_bukti(return_sn: str = Form(..., min_length=5, max_length=64), file: UploadFile = File(...),
                            marketplace: str = Form("tiktok", pattern="^(tiktok|shopee)$"),
                            db: AsyncSession = Depends(get_db), user=_superadmin):
    data = await file.read(retur_aksi.MAKS_BUKTI + 1)
    nama, mime = file.filename or "bukti.jpg", file.content_type or ""
    try:
        if marketplace == "shopee":
            return await retur_aksi.unggah_bukti_shopee(db, data, nama, mime)
        return await retur_aksi.unggah_bukti_tiktok(db, return_sn, data, nama, mime)
    except retur_aksi.AksiDitolak as e:
        raise HTTPException(422, pesan_galat(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Marketplace: {pesan_galat(e)[:250]}")


@router.post("/jalankan")
async def post_jalankan(body: BodyAksi, request: Request, db: AsyncSession = Depends(get_db), user=_superadmin):
    """MENULIS KE MARKETPLACE: setujui refund atau sanggah retur. Dipicu manual dengan konfirmasi di layar."""
    from services.telegram_notify import notify_write_execute
    try:
        hasil = await retur_aksi.jalankan(db, body.marketplace, body.return_sn, body.setuju,
                                          body.alasan, body.catatan, body.email, body.gambar)
        status, galat = "ok", None
    except retur_aksi.AksiDitolak as e:
        raise HTTPException(409, pesan_galat(e))
    except Exception as e:  # noqa: BLE001
        hasil, status, galat = None, "gagal", str(e)[:300]
    aksi = "SETUJUI_RETUR" if body.setuju else "SANGGAH_RETUR"
    await log_action(db, user=user, action=aksi, resource_type="return_requests",
                     resource_id=f"{body.marketplace}:{body.return_sn}",
                     detail={"alasan": body.alasan, "catatan": body.catatan, "foto": len(body.gambar or []),
                             "hasil": hasil, "galat": galat},
                     ip_address=get_client_ip(request))
    await db.commit()
    await notify_write_execute(action=aksi, user=user.username,
                               summary=f"{body.marketplace} {body.return_sn}: {'setujui' if body.setuju else 'sanggah'}"
                                       + (f" ({galat})" if galat else f", status {hasil and hasil.get('status')}"),
                               status=status)
    if galat:
        raise HTTPException(502, f"Marketplace menolak: {galat}")
    return hasil
