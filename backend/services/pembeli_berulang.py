"""Pembeli baru vs pembeli lama per bulan × marketplace, dihitung per PESANAN sah (bukan palsu/batal/belum bayar).

Pembeli dikenali per marketplace dari ID pembeli API (TikTok user_id, Lazada buyer_id) atau username Shopee.
Username bertanda bintang (unggahan manual TikTok, "d***aa_23") tidak dipakai: ejaan tersamar yang sama
milik banyak orang dan akan menggelembungkan pembeli lama. Pesanan tanpa identitas dilaporkan terpisah.
Satu orang di dua marketplace terhitung dua pembeli — ID-nya tidak bisa dicocokkan.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import CleanSales
from services.status_pesanan import STATUS_BUCKET


def ringkas(pesanan: list[tuple[str, str | None, datetime, float]], dari_bulan: str) -> list[dict]:
    """pesanan: (marketplace, pembeli|None, waktu WIB, omzet) seluruh riwayat. Pembeli 'lama' = sudah pernah
    punya pesanan sah sebelumnya di marketplace yang sama, kapan pun."""
    terlihat: dict[str, set[str]] = defaultdict(set)
    hasil: dict[tuple[str, str], dict] = {}
    for mp, pembeli, waktu, omzet in sorted(pesanan, key=lambda p: p[2]):
        bulan = waktu.strftime("%Y-%m")
        lama = pembeli is not None and pembeli in terlihat[mp]
        if pembeli is not None:
            terlihat[mp].add(pembeli)
        if bulan < dari_bulan:
            continue
        r = hasil.setdefault((bulan, mp), {
            "bulan": bulan, "marketplace": mp, "pesanan": 0, "omzet": 0.0, "tanpa_identitas": 0,
            "pesanan_lama": 0, "omzet_lama": 0.0, "_baru": set(), "_lama": set()})
        r["pesanan"] += 1
        r["omzet"] += omzet
        if pembeli is None:
            r["tanpa_identitas"] += 1
        elif lama:
            r["pesanan_lama"] += 1
            r["omzet_lama"] += omzet
            r["_lama"].add(pembeli)
        else:
            r["_baru"].add(pembeli)
    keluar = []
    for r in sorted(hasil.values(), key=lambda x: (x["bulan"], x["marketplace"])):
        dikenal = r["pesanan"] - r["tanpa_identitas"]
        r["pembeli_baru"] = len(r.pop("_baru"))
        r["pembeli_lama"] = len(r.pop("_lama"))
        r["omzet"] = round(r["omzet"])
        r["omzet_lama"] = round(r["omzet_lama"])
        r["pesanan_lama_pct"] = round(100 * r["pesanan_lama"] / dikenal, 1) if dikenal else None
        keluar.append(r)
    return keluar


async def hitung(db: AsyncSession, bulan: int) -> dict:
    pembeli = func.coalesce(
        func.nullif(CleanSales.buyer_user_id, ""),
        case((CleanSales.buyer_username.like("%*%"), None), else_=func.nullif(CleanSales.buyer_username, "")),
    )
    rows = (await db.execute(
        select(CleanSales.marketplace,
               func.max(pembeli).label("pembeli"),
               func.timezone("Asia/Jakarta", func.min(func.coalesce(CleanSales.paid_time, CleanSales.created_at))).label("w"),
               func.sum(CleanSales.net_sales).label("omzet"))
        .where(CleanSales.is_fake_order.is_not(True),
               STATUS_BUCKET.not_in(("dibatalkan", "belum_bayar")))
        .group_by(CleanSales.marketplace, CleanSales.order_id)
    )).all()
    pesanan = [(r.marketplace, r.pembeli, r.w, float(r.omzet or 0)) for r in rows if r.w is not None]
    akhir = max((p[2] for p in pesanan), default=None)
    if akhir is None:
        return {"bulan": []}
    y, m = akhir.year, akhir.month - (bulan - 1)
    while m <= 0:
        y, m = y - 1, m + 12
    return {"bulan": ringkas(pesanan, f"{y:04d}-{m:02d}")}
