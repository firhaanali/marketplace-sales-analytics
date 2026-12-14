from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update, delete, func
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import Promotion


async def get_all(db: AsyncSession) -> list[Promotion]:
    q = select(Promotion).order_by(
        Promotion.mulai_at.desc(),
        Promotion.id.desc(),
    )
    return (await db.execute(q)).scalars().all()


async def get_by_id(db: AsyncSession, promo_id: int) -> Promotion | None:
    return (
        await db.execute(select(Promotion).where(Promotion.id == promo_id))
    ).scalar_one_or_none()


async def get_expiring(db: AsyncSession) -> list[Promotion]:
    sisa_hari = func.extract("epoch", Promotion.berakhir_at - func.now()) / 86400

    q = (
        select(Promotion)
        .where(
            Promotion.is_active == True,
            Promotion.tipe != "flash_sale",   # flash sale dikelola otomasi, bukan pengingat manual
            Promotion.berakhir_at >= func.now(),
            sisa_hari <= Promotion.notif_hari_sebelum,
        )
        .order_by(Promotion.berakhir_at.asc())
    )
    return (await db.execute(q)).scalars().all()


async def get_expired(db: AsyncSession) -> list[Promotion]:
    """Promo yang baru saja lewat tanggal berakhir (3 hari terakhir).

    Yang sudah lama lewat bukan pengingat lagi: pasar sudah menghentikannya sendiri,
    dan flag is_active di tabel ini tidak ikut turun — dulu 13 promo berusia
    berminggu-minggu muncul di popup setiap login tanpa ada yang bisa dilakukan.
    """
    now = datetime.now(timezone.utc)
    return (
        await db.execute(
            select(Promotion)
            .where(Promotion.is_active == True, Promotion.tipe != "flash_sale",
                   Promotion.berakhir_at < now, Promotion.berakhir_at >= now - timedelta(days=3))
            .order_by(Promotion.berakhir_at.desc())
            .limit(20)
        )
    ).scalars().all()


async def create(db: AsyncSession, data: dict) -> Promotion:
    obj = Promotion(**data)
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj


async def update_(db: AsyncSession, promo_id: int, data: dict) -> Promotion | None:
    data["updated_at"] = datetime.now(timezone.utc)
    await db.execute(
        update(Promotion).where(Promotion.id == promo_id).values(**data)
    )
    await db.commit()
    return await get_by_id(db, promo_id)


async def delete_(db: AsyncSession, promo_id: int) -> None:
    await db.execute(delete(Promotion).where(Promotion.id == promo_id))
    await db.commit()
