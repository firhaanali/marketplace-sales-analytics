"""Buku hasil promo: apakah aksi promo yang kita buat benar-benar menggerakkan penjualan.

Hasil tidak disimpan. Tiap dibaca, unit & omzet SKU yang diukur dihitung dari
clean_sales untuk dua jendela sama panjang: selama promo vs tepat sebelum mulai.
Pesanan palsu dan yang dibatalkan tidak dihitung (sama dengan kecepatan jual).
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import CleanSales, PromoEksperimen
from services.status_pesanan import STATUS_BUCKET

MIN_HARI_VONIS = 7


def jendela(mulai: datetime, berakhir: datetime, sekarang: datetime):
    if sekarang <= mulai:
        return None
    akhir = min(berakhir, sekarang)
    return mulai, akhir, mulai - (akhir - mulai)


def vonis(unit_sebelum: int, unit_selama: int, hari: float, selesai: bool) -> str:
    """Perbandingan per hari, bukan total, supaya promo yang masih berjalan adil."""
    if hari < MIN_HARI_VONIS and not selesai:
        return "terlalu_dini"
    if unit_sebelum == 0 and unit_selama == 0:
        return "tidak_ada_penjualan"
    if unit_sebelum == 0:
        return "naik"
    rasio = unit_selama / unit_sebelum
    if rasio >= 1.2:
        return "naik"
    if rasio <= 0.8:
        return "turun"
    return "tetap"


async def _agregat(db: AsyncSession, marketplace: str, skus: list[str],
                   awal: datetime, akhir: datetime) -> dict:
    waktu = func.coalesce(CleanSales.paid_time, CleanSales.created_at)
    row = (await db.execute(
        select(func.coalesce(func.sum(CleanSales.quantity), 0),
               func.coalesce(func.sum(CleanSales.net_sales), 0))
        .where(CleanSales.marketplace == marketplace,
               func.lower(CleanSales.seller_sku).in_([s.lower() for s in skus]),
               waktu >= awal, waktu < akhir,
               CleanSales.is_fake_order.is_not(True),
               STATUS_BUCKET != "dibatalkan")
    )).one()
    return {"unit": int(row[0]), "omzet": float(row[1])}


async def ukur(db: AsyncSession, e: PromoEksperimen, semua: list[PromoEksperimen],
               sekarang: datetime | None = None) -> dict:
    sekarang = sekarang or datetime.now(timezone.utc)
    skus = list(e.skus or [])
    dasar = {
        "id": e.id, "jenis": e.jenis, "marketplace": e.marketplace, "nama": e.nama,
        "external_id": e.external_id, "tujuan": e.tujuan, "catatan": e.catatan,
        "mulai_at": e.mulai_at, "berakhir_at": e.berakhir_at, "skus": skus,
    }
    j = jendela(e.mulai_at, e.berakhir_at, sekarang)
    if j is None:
        return {**dasar, "status": "belum_mulai", "vonis": None}
    awal, akhir, awal_sebelum = j
    selesai = sekarang >= e.berakhir_at
    selama = await _agregat(db, e.marketplace, skus, awal, akhir)
    sebelum = await _agregat(db, e.marketplace, skus, awal_sebelum, awal)
    hari = (akhir - awal).total_seconds() / 86400
    # Promo lain pada SKU yang sama di jendela yang sama membuat hasil tak murni.
    mine = {s.lower() for s in skus}
    tumpang = [
        {"id": o.id, "nama": o.nama, "jenis": o.jenis}
        for o in semua
        if o.id != e.id and o.marketplace == e.marketplace
        and o.mulai_at < akhir and o.berakhir_at > awal_sebelum
        and mine & {s.lower() for s in (o.skus or [])}
    ]
    return {
        **dasar,
        "status": "selesai" if selesai else "berjalan",
        "hari_diukur": round(hari, 1),
        "sebelum": sebelum, "selama": selama,
        "vonis": vonis(sebelum["unit"], selama["unit"], hari, selesai),
        "tumpang_tindih": tumpang,
    }


async def daftar(db: AsyncSession, limit: int = 50) -> list[dict]:
    rows = (await db.execute(
        select(PromoEksperimen).order_by(PromoEksperimen.mulai_at.desc()).limit(limit)
    )).scalars().all()
    hasil = []
    for e in rows:
        try:
            hasil.append(await ukur(db, e, rows))
        except (OverflowError, ValueError):
            hasil.append({"id": e.id, "nama": e.nama, "jenis": e.jenis, "status": "data_tidak_valid", "vonis": None})
    return hasil


async def catat(db: AsyncSession, *, jenis: str, marketplace: str, shop_id: str | None,
                external_id: str | None, nama: str, mulai_at: datetime, berakhir_at: datetime,
                skus: list[str], oleh: str | None, tujuan: str | None = None,
                catatan: str | None = None) -> PromoEksperimen:
    """Tidak commit — caller commit bersama operasi utamanya."""
    e = PromoEksperimen(
        jenis=jenis, marketplace=marketplace, shop_id=shop_id, external_id=external_id,
        nama=nama, mulai_at=mulai_at, berakhir_at=berakhir_at, skus=sorted(set(skus)),
        dibuat_oleh=oleh, tujuan=tujuan, catatan=catatan,
    )
    db.add(e)
    return e

