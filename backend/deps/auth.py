from fastapi import Depends, HTTPException, Query, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jwt import InvalidTokenError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from models.models import User
from services.area_akses import boleh
from services.izin import boleh as izin_boleh
from services.auth_service import decode_token, sidik_sesi

# auto_error=False agar kita bisa fallback ke query param ?token=
_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    token_param: str | None = Query(None, alias="token"),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Decode JWT dan kembalikan User yang sedang login.
    Mendukung dua cara pengiriman token:
    1. Header: Authorization: Bearer <token>  (endpoint biasa)
    2. Query param: ?token=<token>            (SSE/EventSource yang tidak bisa kirim header)
    """
    raw_token: str | None = None
    if credentials:
        raw_token = credentials.credentials
    elif token_param:
        raw_token = token_param

    if not raw_token:
        raise HTTPException(status_code=401, detail="Tidak terautentikasi. Harap login terlebih dahulu.")

    try:
        payload = decode_token(raw_token)
        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(status_code=401, detail="Token tidak valid")
    except InvalidTokenError:
        raise HTTPException(status_code=401, detail="Token tidak valid atau sudah kedaluwarsa")

    result = await db.execute(select(User).where(User.id == int(user_id)))
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=401, detail="Akun tidak ditemukan")
    # Tokens issued before the password changed (or before this check existed) carry another fingerprint.
    if payload.get("sv") != sidik_sesi(user.password_hash):
        raise HTTPException(status_code=401, detail="Sesi berakhir karena password berubah. Silakan login lagi.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Akun dinonaktifkan. Hubungi superadmin.")

    path = request.url.path
    root = request.scope.get("root_path") or ""
    if root and path.startswith(root):
        path = path[len(root):] or "/"
    if not boleh(user, path):
        raise HTTPException(
            status_code=403,
            detail="Akun ini tidak punya akses ke bagian ini. Hubungi superadmin.",
        )
    if not izin_boleh(user, path, request.method):
        from services.izin import LABEL, grup_path, level_perlu
        aksi = "mengubah" if level_perlu(request.method, path) == 2 else "membuka"
        raise HTTPException(
            status_code=403,
            detail=f"Akun ini tidak diizinkan {aksi} {LABEL.get(grup_path(path), 'bagian ini')}. Hubungi superadmin.",
        )

    return user


def require_role(*roles: str):
    async def checker(
        current_user: User = Depends(get_current_user),
    ) -> User:
        if current_user.role not in roles:
            raise HTTPException(
                status_code=403,
                detail=f"Akses ditolak. Halaman ini membutuhkan role: {', '.join(roles)}.",
            )
        return current_user

    checker.peran = roles   # read by services.izin.matriks to show what each role can do
    return checker


def get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
