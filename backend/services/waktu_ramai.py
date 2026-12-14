"""Kapan pembeli ramai: pesanan per hari dalam minggu x jam (WIB) — dasar jadwal iklan.

Hitungan per PESANAN (bukan per item), tanpa pesanan palsu, batal, dan belum bayar; waktu = jam bayar.
Organik vs affiliate hanya dari pesanan yang sudah cair (fee pasti): pesanan belum cair belum punya
komisi affiliate sehingga akan tersamar sebagai organik (sama dengan Kalender Iklan). Iklan menambah
penjualan nyata di jam ORGANIK; di jam ramai affiliate iklan sebagian besar membayari penjualan yang tetap terjadi.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import CleanSales
from services.status_pesanan import STATUS_BUCKET

HARI = ["Minggu", "Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu"]


def ringkas(baris: list[tuple], jumlah_minggu: float) -> dict:
    """baris: (dow 0=Minggu, jam, pesanan, omzet[, organik, affiliate]) -> grid 7x24 + total per hari/jam."""
    grid = [[0] * 24 for _ in range(7)]
    organik = [[0] * 24 for _ in range(7)]
    afiliasi = [[0] * 24 for _ in range(7)]
    omzet_hari = [0.0] * 7
    for dow, jam, n, omzet, *pisah in baris:
        grid[dow][jam] += n
        omzet_hari[dow] += omzet
        if pisah:
            organik[dow][jam] += pisah[0]
            afiliasi[dow][jam] += pisah[1]
    per_hari = [{"hari": HARI[d], "pesanan": sum(grid[d]), "omzet": round(omzet_hari[d]),
                 "rata_rata": round(sum(grid[d]) / jumlah_minggu, 1) if jumlah_minggu else 0}
                for d in range(7)]
    per_jam = [sum(grid[d][j] for d in range(7)) for j in range(24)]
    per_jam_organik = [sum(organik[d][j] for d in range(7)) for j in range(24)]
    per_jam_afiliasi = [sum(afiliasi[d][j] for d in range(7)) for j in range(24)]
    return {"hari": HARI, "grid": grid, "grid_organik": organik, "per_hari": per_hari, "per_jam": per_jam,
            "per_jam_organik": per_jam_organik, "per_jam_afiliasi": per_jam_afiliasi,
            "total": sum(per_jam), "total_cair": sum(per_jam_organik) + sum(per_jam_afiliasi)}


async def hitung(db: AsyncSession, marketplace: str, hari: int) -> dict:
    batas = datetime.now(timezone.utc) - timedelta(days=hari)
    pesanan = (
        select(func.min(CleanSales.paid_time).label("w"), func.sum(CleanSales.net_sales).label("ns"),
               func.bool_and(CleanSales.settlement_status == "lunas").label("cair"),
               func.bool_or(CleanSales.affiliate_commission < 0).label("aff"))
        .where(CleanSales.marketplace == marketplace,
               CleanSales.is_fake_order.is_not(True),
               CleanSales.paid_time >= batas,
               STATUS_BUCKET.not_in(("dibatalkan", "belum_bayar")))
        .group_by(CleanSales.order_id)
        .subquery()
    )
    lokal = func.timezone("Asia/Jakarta", pesanan.c.w)
    dow = func.extract("dow", lokal)
    jam = func.extract("hour", lokal)
    cair = func.coalesce(pesanan.c.cair, False)
    aff = func.coalesce(pesanan.c.aff, False)
    rows = (await db.execute(
        select(dow, jam, func.count(), func.coalesce(func.sum(pesanan.c.ns), 0),
               func.count().filter(cair & ~aff), func.count().filter(cair & aff)).group_by(dow, jam)
    )).all()
    hasil = ringkas([(int(d), int(j), int(n), float(o), int(org), int(af)) for d, j, n, o, org, af in rows],
                    hari / 7)
    hasil.update({"marketplace": marketplace, "hari_data": hari})
    return hasil
