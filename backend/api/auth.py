from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from config.settings import settings
from deps.auth import get_current_user, get_client_ip
from models.models import User
from schemas.auth import LoginRequest, TokenResponse, UserOut, ChangePasswordRequest
from services.auth_service import verify_password, create_access_token, hash_password
from services.audit_service import log_action
from services.login_throttle import ip_klien, login_berhasil, mulai_percobaan
from services import kunjungan
from services.galat import pesan_galat

router = APIRouter(prefix="/auth", tags=["auth"])
_HASH_TIRUAN = hash_password("tidak-ada-akun-ini")


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    ip = ip_klien(request)
    tunggu = mulai_percobaan(body.username, ip)
    if tunggu:
        raise HTTPException(
            status_code=429,
            detail=f"Terlalu banyak percobaan gagal. Coba lagi dalam {tunggu // 60 + 1} menit.",
            headers={"Retry-After": str(tunggu)},
        )

    result = await db.execute(select(User).where(User.username == body.username))
    user = result.scalar_one_or_none()

    # An unknown username still pays one bcrypt check, so response time does not reveal which usernames exist.
    if not verify_password(body.password, user.password_hash if user else _HASH_TIRUAN) or not user:
        await log_action(
            db,
            user=None,
            action="LOGIN_FAILED",
            resource_type="user",
            resource_id=body.username,
            detail={"reason": "wrong credentials"},
            ip_address=get_client_ip(request),
        )
        await db.commit()
        raise HTTPException(status_code=401, detail="Username atau password salah")

    login_berhasil(body.username, ip)
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Akun dinonaktifkan. Hubungi superadmin.")

    user.last_login = datetime.now(timezone.utc)

    token = create_access_token(user.id, user.username, user.role, user.password_hash)

    await log_action(
        db,
        user=user,
        action="LOGIN",
        resource_type="user",
        resource_id=str(user.id),
        ip_address=get_client_ip(request),
    )
    await db.commit()

    return TokenResponse(
        access_token=token,
        expires_in=settings.JWT_EXPIRE_HOURS * 3600,
        user=UserOut.model_validate(user),
    )


@router.get("/me", response_model=UserOut)
async def me(current_user: User = Depends(get_current_user)):
    return UserOut.model_validate(current_user)


@router.post("/change-password")
async def change_password(
    body: ChangePasswordRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not verify_password(body.old_password, current_user.password_hash):
        raise HTTPException(status_code=400, detail="Password lama tidak cocok")

    current_user.password_hash = hash_password(body.new_password)

    await log_action(
        db,
        user=current_user,
        action="CHANGE_PASSWORD",
        resource_type="user",
        resource_id=str(current_user.id),
        ip_address=get_client_ip(request),
    )
    await db.commit()

    # Every other session ends with the old password; this device continues on a fresh token.
    return {"message": "Password berhasil diubah",
            "access_token": create_access_token(current_user.id, current_user.username, current_user.role,
                                                current_user.password_hash)}


class KunjunganIn(BaseModel):
    path: str = Field(max_length=120)


@router.post("/kunjungan")
async def catat_kunjungan(
    body: KunjunganIn,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return {"dicatat": await kunjungan.catat(db, body.path, current_user.username)}


@router.get("/kunjungan")
async def ringkasan_kunjungan(
    hari: int = 30,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "superadmin":
        raise HTTPException(status_code=403, detail="Hanya superadmin.")
    try:
        return await kunjungan.ringkasan(db, hari)
    except Exception as e:  # mis. migrasi 056 belum diterapkan
        await db.rollback()
        return {"tersedia": False, "error": pesan_galat(e)[:200]}
