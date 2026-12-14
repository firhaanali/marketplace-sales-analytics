"""
Upsert & pembersihan tabel `promotions` — dipakai sync TikTok maupun Shopee.

Dipisah supaya kedua marketplace memakai aturan yang SAMA: kustomisasi manual
user tidak boleh tertimpa sync, dan promo buatan tangan (source='manual') tidak
boleh ikut terhapus saat pembersihan.
"""
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import Promotion

# Promo yang sudah lama berakhir cuma jadi noise di daftar. Tiap marketplace
# punya jendelanya sendiri: TikTok mengembalikan promo lama jauh lebih berisik
# sehingga dibersihkan lebih cepat.
STALE_WINDOW_DAYS = 30

# Field yang pernah diedit user — sync tidak boleh menimpanya.
# is_active ikut dilindungi supaya promo yang user nonaktifkan manual tidak
# hidup lagi di sync berikutnya. Satu pengecualian di upsert_promotion: promo
# yang TikTok sendiri sebut tidak berlaku (DEACTIVATED dst.) dimatikan.
SKIP_FIELDS = {"komisi_pct", "notif_hari_sebelum", "is_active"}


async def upsert_promotion(db: AsyncSession, data: dict[str, Any]) -> str:
    existing = (await db.execute(
        select(Promotion).where(
            Promotion.marketplace == data["marketplace"],
            Promotion.external_id == data["external_id"],
        )
    )).scalar_one_or_none()

    if existing is None:
        # Promo yang user catat tangan sebelum sync menemukannya: adopsi baris
        # itu (produk & kustomisasinya ikut) alih-alih membuat kembarannya.
        existing = (await db.execute(
            select(Promotion).where(
                Promotion.source == "manual",
                Promotion.external_id.is_(None),
                Promotion.marketplace == data["marketplace"],
                Promotion.tipe == data["tipe"],
                Promotion.nama == data["nama"],
                # Nama voucher berulang tiap periode — kembaran harus mulai di hari yang sama.
                Promotion.mulai_at.between(data["mulai_at"] - timedelta(days=1),
                                           data["mulai_at"] + timedelta(days=1)),
            ).order_by(Promotion.id).limit(1)
        )).scalar_one_or_none()

    if existing is None:
        db.add(Promotion(**data))
        return "inserted"

    payload = {k: v for k, v in data.items() if k not in SKIP_FIELDS}
    if data.get("is_active") is False:
        payload["is_active"] = False
    payload["updated_at"] = datetime.now(timezone.utc)
    await db.execute(update(Promotion).where(Promotion.id == existing.id).values(**payload))
    return "updated"


async def cleanup_stale(db: AsyncSession, source: str,
                        window_days: int = STALE_WINDOW_DAYS) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=window_days)
    res = await db.execute(
        delete(Promotion).where(Promotion.source == source, Promotion.berakhir_at < cutoff)
    )
    return res.rowcount or 0
