from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import select, desc, func
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from deps.auth import require_role, get_client_ip
from models.models import User, AuditLog
from schemas.auth import (
    UserOut, UserCreate, UserUpdate,
    ResetPasswordRequest, AuditLogOut,
)
from services.auth_service import hash_password
from services.audit_service import log_action
from services.area_akses import AREA

router = APIRouter(tags=["users"])

_superadmin = Depends(require_role("superadmin"))


def _rapikan_akses(akses, role: str) -> list[str]:
    """Urutan tetap & tanpa duplikat. Superadmin selalu kedua area supaya
    tidak ada yang terkunci dari pengaturan."""
    if role == "superadmin":
        return list(AREA)
    pilih = [a for a in AREA if a in set(akses or [])]
    if not pilih:
        raise HTTPException(status_code=422, detail="Pilih minimal satu area akses")
    return pilih


@router.get("/users", response_model=list[UserOut])
async def list_users(
    db: AsyncSession = Depends(get_db),
    _: User = _superadmin,
):
    result = await db.execute(select(User).order_by(User.created_at))
    return [UserOut.model_validate(u) for u in result.scalars().all()]


@router.post("/users", response_model=UserOut, status_code=201)
async def create_user(
    body: UserCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin")),
):
    exists = (await db.execute(select(User).where(User.username == body.username))).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=400, detail=f"Username '{body.username}' sudah digunakan")

    user = User(
        username=body.username,
        email=body.email,
        password_hash=hash_password(body.password),
        role=body.role,
        akses=_rapikan_akses(body.akses, body.role),
        is_active=True,
    )
    db.add(user)
    await db.flush()

    await log_action(
        db,
        user=current_user,
        action="CREATE_USER",
        resource_type="user",
        resource_id=str(user.id),
        detail={"username": user.username, "role": user.role, "akses": user.akses},
        ip_address=get_client_ip(request),
    )
    await db.commit()
    await db.refresh(user)
    return UserOut.model_validate(user)


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: int,
    body: UserUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin")),
):
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User tidak ditemukan")

    old = {"role": user.role, "email": user.email, "is_active": user.is_active,
           "akses": list(user.akses or [])}

    if body.email is not None:
        user.email = body.email
    if body.role is not None:
        if user_id == current_user.id and body.role != "superadmin":
            raise HTTPException(status_code=400, detail="Tidak bisa menurunkan role diri sendiri")
        user.role = body.role
    if body.akses is not None or body.role is not None:
        user.akses = _rapikan_akses(body.akses if body.akses is not None else user.akses,
                                    user.role)
    if body.is_active is not None:
        if user_id == current_user.id and not body.is_active:
            raise HTTPException(status_code=400, detail="Tidak bisa menonaktifkan akun sendiri")
        user.is_active = body.is_active

    await log_action(
        db,
        user=current_user,
        action="UPDATE_USER",
        resource_type="user",
        resource_id=str(user_id),
        detail={"old": old, "new": {"role": user.role, "email": user.email,
                                    "is_active": user.is_active, "akses": list(user.akses)}},
        ip_address=get_client_ip(request),
    )
    await db.commit()
    await db.refresh(user)
    return UserOut.model_validate(user)


@router.post("/users/{user_id}/reset-password")
async def reset_password(
    user_id: int,
    body: ResetPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin")),
):
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User tidak ditemukan")

    user.password_hash = hash_password(body.new_password)

    await log_action(
        db,
        user=current_user,
        action="RESET_PASSWORD",
        resource_type="user",
        resource_id=str(user_id),
        detail={"target_username": user.username},
        ip_address=get_client_ip(request),
    )
    await db.commit()

    return {"message": f"Password {user.username} berhasil direset"}


@router.delete("/users/{user_id}")
async def delete_user(
    user_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin")),
):
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Tidak bisa menghapus akun sendiri")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User tidak ditemukan")

    username = user.username
    await db.delete(user)

    await log_action(
        db,
        user=current_user,
        action="DELETE_USER",
        resource_type="user",
        resource_id=str(user_id),
        detail={"deleted_username": username},
        ip_address=get_client_ip(request),
    )
    await db.commit()

    return {"message": f"User {username} berhasil dihapus"}


@router.get("/users/izin/matriks")
async def matriks_izin(request: Request, _: User = _superadmin):
    """What each role can open (baca) or change (ubah) per feature group, read from the role guards in force."""
    from services import izin
    return izin.matriks(request.app)


class IzinIn(BaseModel):
    izin: dict[str, str]


@router.put("/users/{user_id}/izin", response_model=UserOut)
async def ubah_izin(user_id: int, body: IzinIn, request: Request, db: AsyncSession = Depends(get_db),
                    current_user: User = Depends(require_role("superadmin"))):
    """Per-user switches: 'tidak' or 'baca' per group narrow what the role allows; a missing group = the role."""
    from services import izin
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(404, "User tidak ditemukan")
    if user.role == "superadmin":
        raise HTTPException(422, "Superadmin selalu punya akses penuh supaya pengaturan tidak terkunci")
    lama, user.izin = dict(user.izin or {}), izin.rapikan(body.izin)
    await log_action(db, user=current_user, action="UBAH_IZIN", resource_type="user", resource_id=str(user.id),
                     detail={"sebelum": lama, "sesudah": user.izin}, ip_address=get_client_ip(request))
    await db.commit()
    await db.refresh(user)
    return UserOut.model_validate(user)


@router.get("/audit-logs")
async def get_audit_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=10, le=200),
    action: str | None = Query(None),
    resource_type: str | None = Query(None),
    username: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    _: User = _superadmin,
):
    filters = []
    if action:
        filters.append(AuditLog.action.ilike(f"%{action}%"))
    if resource_type:
        filters.append(AuditLog.resource_type == resource_type)
    if username:
        filters.append(AuditLog.username_snapshot.ilike(f"%{username}%"))

    count_q = select(func.count(AuditLog.id))
    list_q = select(AuditLog).order_by(desc(AuditLog.created_at))
    if filters:
        count_q = count_q.where(*filters)
        list_q = list_q.where(*filters)

    total = (await db.execute(count_q)).scalar_one()
    list_q = list_q.offset((page - 1) * page_size).limit(page_size)
    rows = (await db.execute(list_q)).scalars().all()

    return {
        "total": int(total or 0),
        "page": page,
        "page_size": page_size,
        "items": [AuditLogOut.model_validate(row) for row in rows],
    }
