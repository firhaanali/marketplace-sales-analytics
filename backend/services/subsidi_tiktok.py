"""Pola subsidi TikTok (diskon yang ditanggung TikTok) per jam, hari, tanggal, produk.

Subsidi = clean_sales.platform_discounts. Dasar = harga dibayar pembeli + subsidi (pendapatan
seller, dasar semua potongan TikTok). Pesanan palsu & dibatalkan tidak dihitung.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import CleanSales
from services.status_pesanan import STATUS_BUCKET

NAMA_HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]


def _kosong() -> dict:
    return {"pesanan": 0, "bersubsidi": 0, "dasar": 0.0, "subsidi": 0.0, "dasar_bersubsidi": 0.0}


def _tambah(g: dict, dasar: float, sub: float) -> None:
    g["pesanan"] += 1
    g["dasar"] += dasar
    g["subsidi"] += sub
    if sub > 0:
        g["bersubsidi"] += 1
        g["dasar_bersubsidi"] += dasar


def _akhiri(g: dict) -> dict:
    n, b = g["pesanan"], g["bersubsidi"]
    return {
        "pesanan": n,
        "bersubsidi": b,
        "persen_pesanan": round(b / n * 100, 1) if n else 0.0,
        # Rata-rata potongan TikTok pada pesanan yang memang disubsidi (persen dari dasar).
        "persen_subsidi": round(g["subsidi"] / g["dasar_bersubsidi"] * 100, 1) if g["dasar_bersubsidi"] else 0.0,
        "rata_rp": round(g["subsidi"] / b) if b else 0,
        "total_subsidi": round(g["subsidi"]),
    }


def ringkas_pesanan(pesanan: list[dict]) -> dict:
    total = _kosong()
    jam: dict[int, dict] = defaultdict(_kosong)
    hari: dict[int, dict] = defaultdict(_kosong)
    tanggal: dict[str, dict] = defaultdict(_kosong)
    produk: dict[str, dict] = defaultdict(_kosong)
    jalur: dict[str, dict] = defaultdict(_kosong)
    tingkat: dict[int, int] = defaultdict(int)
    for p in pesanan:
        sub = max(0.0, float(p["subsidi"] or 0))
        dasar = float(p["net"] or 0) + sub
        if dasar <= 0:
            continue
        w: datetime = p["waktu"]
        for g in (total, jam[w.hour], hari[w.weekday()], tanggal[w.date().isoformat()], produk[p["produk"]]):
            _tambah(g, dasar, sub)
        if p.get("affiliate") is not None:
            _tambah(jalur["affiliate" if p["affiliate"] else "tanpa_affiliate"], dasar, sub)
        if sub > 0:
            tingkat[round(sub / dasar * 100)] += 1
    return {
        **_akhiri(total),
        "per_jam": [{"jam": h, **_akhiri(jam[h])} for h in range(24) if jam[h]["pesanan"]],
        "per_hari": [{"hari": NAMA_HARI[d], **_akhiri(hari[d])} for d in range(7) if hari[d]["pesanan"]],
        "per_tanggal": [{"tanggal": t, **_akhiri(tanggal[t])} for t in sorted(tanggal)],
        "per_produk": sorted(({"produk": k, **_akhiri(v)} for k, v in produk.items()),
                             key=lambda x: -x["pesanan"]),
        "per_jalur": {k: _akhiri(v) for k, v in jalur.items()},
        "tingkat_persen": [{"persen": k, "pesanan": v} for k, v in sorted(tingkat.items())],
    }


async def pola(db: AsyncSession, hari: int, produk: str | None = None) -> dict:
    waktu = func.timezone("Asia/Jakarta", CleanSales.paid_time)
    kunci = func.lower(func.split_part(CleanSales.seller_sku, "-", 1))
    syarat = [
        CleanSales.marketplace == "tiktok",
        CleanSales.is_fake_order.is_not(True),
        CleanSales.net_sales > 0,
        CleanSales.paid_time >= datetime.now(timezone.utc) - timedelta(days=hari),
        STATUS_BUCKET != "dibatalkan",
    ]
    if produk:
        syarat.append(kunci == produk.strip().lower())
    rows = (await db.execute(
        select(CleanSales.order_id,
               func.min(waktu).label("waktu"),
               func.min(kunci).label("produk"),
               func.sum(CleanSales.net_sales).label("net"),
               func.sum(func.coalesce(CleanSales.platform_discounts, 0)).label("subsidi"),
               # Komisi affiliate baru diketahui setelah cair.
               func.bool_and(CleanSales.settlement_status == "lunas").label("lunas"),
               func.bool_or(func.coalesce(CleanSales.affiliate_commission, 0) < 0).label("aff"))
        .where(*syarat).group_by(CleanSales.order_id)
    )).all()
    hasil = ringkas_pesanan([{
        "waktu": r.waktu, "produk": r.produk, "net": r.net, "subsidi": r.subsidi,
        "affiliate": bool(r.aff) if r.lunas else None,
    } for r in rows])
    return {"hari": hari, "produk": produk, **hasil}
