"""Renew a store voucher as an exact copy starting when the old one ends (services/voucher_perpanjang.py).
WRITES TO THE STORE on /jalankan: superadmin, preview token carries the exact payload, one voucher per call."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from deps.auth import get_client_ip, require_role
from models.models import User
from services.galat import pesan_galat

router = APIRouter(prefix="/api/voucher-perpanjang", tags=["voucher-perpanjang"])
_AKSI = "voucher_perpanjang"


@router.get("/pratinjau")
async def pratinjau(promotion_id: int = Query(..., ge=1), db: AsyncSession = Depends(get_db),
                    user: User = Depends(require_role("superadmin"))):
    """Read only: the old voucher as the store has it, the copy that would be created, and a 5-minute token."""
    from services import voucher_perpanjang as vp
    from services.write_token import sign_action_token
    try:
        p = await vp.pratinjau(db, promotion_id)
    except vp.TidakBisaDiperpanjang as e:
        raise HTTPException(409, str(e))
    except Exception as e:  # noqa: BLE001 — a store read failed; say which
        raise HTTPException(502, f"Voucher lama tidak terbaca: {pesan_galat(e)[:300]}")
    p["konfirmasi"] = sign_action_token(action=_AKSI, params={k: p[k] for k in ("jenis", "payload", "promotion_id")},
                                        user_id=user.id, shop_id=p["shop_id"])
    p.pop("payload")
    return p


class JalankanIn(BaseModel):
    shop_id: str = Field(..., min_length=1, max_length=100)
    konfirmasi: str = Field(..., min_length=20)


@router.post("/jalankan")
async def jalankan(body: JalankanIn, request: Request, db: AsyncSession = Depends(get_db),
                   user: User = Depends(require_role("superadmin"))):
    from services import voucher_perpanjang as vp
    from services.audit_service import log_action
    from services.write_token import verify_action_token
    t = verify_action_token(body.konfirmasi, expected_action=_AKSI, user_id=user.id, shop_id=body.shop_id)["params"]
    try:
        hasil = await vp.jalankan(db, t["jenis"], body.shop_id, t["payload"])
    except Exception as e:  # noqa: BLE001 — logged, then reported as sure or unsure
        import httpx
        from services.tiktok_voucher_tulis import tidak_pasti
        pesan = pesan_galat(e)
        ragu = (isinstance(e, httpx.TransportError) or tidak_pasti(pesan)
                or not ("code=" in pesan or "error" in pesan.lower()))
        await log_action(db, user=user, action="VOUCHER_PERPANJANG_GAGAL", resource_type=t["jenis"],
                         resource_id=str(t["promotion_id"]),
                         detail={"payload": t["payload"], "galat": pesan[:800], "tidak_pasti": ragu},
                         ip_address=get_client_ip(request))
        await db.commit()
        if ragu:
            raise HTTPException(502, "Hasilnya belum pasti. Cek daftar voucher di Seller Center sebelum mencoba lagi. "
                                + pesan[:300])
        raise HTTPException(409, "Ditolak marketplace, tidak ada voucher yang dibuat: " + pesan[:400])
    await log_action(db, user=user, action="VOUCHER_PERPANJANG", resource_type=t["jenis"], resource_id=hasil["id"],
                     detail={"dari": t["promotion_id"], "payload": t["payload"], "status": hasil["status"]},
                     ip_address=get_client_ip(request))
    await db.commit()
    return {"status": hasil["status"], "id": hasil["id"]}
