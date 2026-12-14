"""Mode bayangan: membandingkan hitungan Stok Gudang dengan stok yang dipajang di tiap kanal (yang
saat ini diurus BigSeller), tanpa menulis ke marketplace. Selisih per putaran disimpan supaya
akurasi alat bisa diukur selama 1-2 minggu sebelum BigSeller dimatikan."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from services.stock_sync import kumpulkan_stok
from services.stok_gudang import _bandingkan, hitung_gudang


async def catat(db: AsyncSession) -> dict:
    kanal, _ = await kumpulkan_stok(db)
    gudang, _ = await hitung_gudang(db)
    beda, dinilai = [], 0
    for k, g in gudang.items():
        if not g["dihitung"]:
            continue
        per = {kk: kanal[kk][k] for kk in kanal if k in kanal[kk]}
        if not any(e["aktif"] for e in per.values()):
            continue
        dinilai += 1
        for kk, sel in _bandingkan(g, per).items():
            beda.append({"s": k, "k": kk, "g": g["tersedia"], "t": g["tersedia"] + sel})
    run_id = (await db.execute(
        text("INSERT INTO stok_bayangan_run (sku_dinilai, sku_beda) VALUES (:a, :b) RETURNING id"),
        {"a": dinilai, "b": len({b["s"] for b in beda})})).scalar_one()
    if beda:
        await db.execute(
            text("INSERT INTO stok_bayangan_beda (run_id, seller_sku, kanal, gudang, kanal_stok) "
                 "VALUES (:r, :s, :k, :g, :t)"),
            [{"r": run_id, **b} for b in beda])
    await db.commit()
    return {"run": run_id, "sku_dinilai": dinilai, "sku_beda": len({b["s"] for b in beda})}


async def ringkasan(db: AsyncSession, hari: int = 14) -> dict:
    harian = (await db.execute(text("""
        SELECT (dibuat_at AT TIME ZONE 'Asia/Jakarta')::date AS hari, COUNT(*) AS putaran,
               ROUND(AVG(sku_dinilai)) AS dinilai, ROUND(AVG(sku_beda)) AS beda,
               ROUND(100.0 * SUM(sku_beda) / NULLIF(SUM(sku_dinilai), 0), 1) AS persen
        FROM stok_bayangan_run WHERE dibuat_at > now() - make_interval(days => :h)
        GROUP BY 1 ORDER BY 1 DESC"""), {"h": hari})).all()
    sering = (await db.execute(text("""
        SELECT b.seller_sku, b.kanal, COUNT(*) AS kali, ROUND(AVG(ABS(b.kanal_stok - b.gudang)), 1) AS rata_selisih
        FROM stok_bayangan_beda b JOIN stok_bayangan_run r ON r.id = b.run_id
        WHERE r.dibuat_at > now() - make_interval(days => :h)
        GROUP BY 1, 2 ORDER BY kali DESC, rata_selisih DESC LIMIT 20"""), {"h": hari})).all()
    return {"harian": [{"hari": str(r.hari), "putaran": r.putaran, "dinilai": int(r.dinilai or 0),
                        "beda": int(r.beda or 0), "persen": float(r.persen or 0)} for r in harian],
            "sering_beda": [{"seller_sku": r.seller_sku, "kanal": r.kanal, "kali": r.kali,
                             "rata_selisih": float(r.rata_selisih)} for r in sering]}
