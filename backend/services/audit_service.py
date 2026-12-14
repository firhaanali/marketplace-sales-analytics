from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from models.models import AuditLog, User


async def log_action(
    db: AsyncSession,
    *,
    user: User | None,
    action: str,
    resource_type: str | None = None,
    resource_id: str | None = None,
    detail: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> None:
    entry = AuditLog(
        user_id=user.id if user else None,
        username_snapshot=user.username if user else "system",
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        detail=detail,
        ip_address=ip_address,
    )
    db.add(entry)
    # Tidak commit di sini — biarkan caller commit bersama operasi utama
    # sehingga audit log dan perubahan data selalu atomic.
