from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from config.settings import settings
from deps.auth import get_current_user, require_role
from services import push_notif
from config import profil

router = APIRouter(prefix="/push", tags=["push"])


class Kunci(BaseModel):
    p256dh: str
    auth: str


class Langganan(BaseModel):
    endpoint: str
    keys: Kunci


class Hapus(BaseModel):
    endpoint: str


@router.get("/kunci")
async def kunci():
    return {"aktif": push_notif.aktif(), "kunci": settings.VAPID_PUBLIC_KEY if push_notif.aktif() else None}


@router.post("/langganan")
async def simpan(body: Langganan, request: Request, db: AsyncSession = Depends(get_db),
                 user=Depends(get_current_user)):
    if not push_notif.aktif():
        raise HTTPException(status_code=503, detail="Web Push belum dikonfigurasi di server.")
    if not body.endpoint.startswith("https://"):
        raise HTTPException(status_code=422, detail="Endpoint tidak valid.")
    await db.execute(text(
        "INSERT INTO push_langganan (user_id, endpoint, p256dh, auth, user_agent) "
        "VALUES (:u, :e, :p, :a, :ua) ON CONFLICT (endpoint) DO UPDATE "
        "SET user_id = EXCLUDED.user_id, p256dh = EXCLUDED.p256dh, auth = EXCLUDED.auth"),
        {"u": user.id, "e": body.endpoint, "p": body.keys.p256dh, "a": body.keys.auth,
         "ua": (request.headers.get("user-agent") or "")[:200]})
    await db.commit()
    return {"status": "ok"}


@router.delete("/langganan")
async def hapus(body: Hapus, db: AsyncSession = Depends(get_db), user=Depends(get_current_user)):
    await db.execute(text("DELETE FROM push_langganan WHERE endpoint = :e AND user_id = :u"),
                     {"e": body.endpoint, "u": user.id})
    await db.commit()
    return {"status": "ok"}


@router.get("/status", dependencies=[Depends(require_role("superadmin", "staff"))])
async def status(db: AsyncSession = Depends(get_db)):
    from services.pesanan_masuk import STATUS
    dikabari = await push_notif.ambil_dikabari(db)
    return {"aktif": push_notif.aktif(), "dikabari": len(dikabari or ()), **STATUS}


@router.post("/uji", dependencies=[Depends(require_role("superadmin", "staff"))])
async def uji(db: AsyncSession = Depends(get_db), user=Depends(get_current_user)):
    return await push_notif.kirim(db, "Tes notifikasi", f"Notifikasi {profil.NAMA_TOKO} berfungsi.",
                                  url="/pesanan", tag="tes", user_id=user.id)
