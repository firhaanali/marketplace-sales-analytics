"""Optimasi listing TikTok — padanan "Akselerator Penjualan" Seller Center yang ADA API-nya.

TikTok memberi diagnosis per produk (GET /product/202405/products/diagnoses, terbukti 25 Nov 2026):
field (IMAGE/TITLE/DESCRIPTION/ATTRIBUTE/...) + kode + cara memperbaiki dalam Bahasa Indonesia.
Daftar tugas Akselerator (Smart Growth, flash sale platform, video AI) tidak ada API-nya.

Hanya membaca. Dibuka sesuai permintaan dan disimpan di memori beberapa jam (bukan tiap menit ke DB/API).
"""
from __future__ import annotations

import time

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger

logger = get_logger(__name__)

JALUR = "/product/202405/products/diagnoses"
PER_PANGGILAN = 10
UMUR_CACHE_DETIK = 6 * 3600
_cache: dict = {"waktu": 0.0, "isi": None}


def rapikan(produk: dict) -> list[dict]:
    masalah = []
    for d in produk.get("diagnoses") or []:
        saran = [t for t in ((d.get("suggestion") or {}).get("smart_texts") or []) if t]
        for r in d.get("diagnosis_results") or []:
            masalah.append({"bagian": d.get("field"), "kode": r.get("code"),
                            "cara": r.get("how_to_solve"), "saran": saran[:3]})
    return masalah


async def _produk_aktif(db: AsyncSession) -> list[dict]:
    rows = (await db.execute(text("""
        with p as (
          select tiktok_product_id pid, max(product_name) nama, sum(stock_qty) stok,
                 array_agg(distinct lower(seller_sku)) filter (where seller_sku is not null) skus
          from tiktok_stock_snapshot where status = 'ACTIVATE' group by tiktok_product_id)
        select p.pid, p.nama, p.stok,
               coalesce((select sum(c.quantity) from clean_sales c
                         where c.marketplace = 'tiktok' and not c.is_fake_order
                           and lower(c.seller_sku) = any(p.skus)
                           and coalesce(c.paid_time, c.created_at) >= now() - interval '30 days'), 0) terjual
        from p"""))).all()
    return [{"product_id": r.pid, "nama": r.nama, "stok": int(r.stok or 0), "terjual_30h": int(r.terjual or 0)}
            for r in rows]


async def _diagnosis(client, ids: list[str]) -> tuple[dict[str, list[dict]], list[str]]:
    hasil: dict[str, list[dict]] = {}
    galat: list[str] = []
    for i in range(0, len(ids), PER_PANGGILAN):
        potong = ids[i:i + PER_PANGGILAN]
        try:
            d = await client._get(JALUR, {"product_ids": ",".join(potong)})
        except Exception as e:  # noqa: BLE001 — satu potong gagal tidak menggagalkan halaman
            galat.append(f"{type(e).__name__}: {str(e)[:120]}")
            continue
        for p in (d or {}).get("products") or []:
            hasil[str(p.get("id"))] = rapikan(p)
    return hasil, galat


async def muat(db: AsyncSession, segar: bool = False) -> dict:
    if not segar and _cache["isi"] and time.time() - _cache["waktu"] < UMUR_CACHE_DETIK:
        return _cache["isi"]
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids
    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terhubung", "produk": []}
    produk = await _produk_aktif(db)
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()
    async with client:
        diag, galat = await _diagnosis(client, [p["product_id"] for p in produk])
    for p in produk:
        p["masalah"] = diag.get(p["product_id"])
    # Paling laku dulu: listing yang sudah ramai pengunjung paling cepat terasa hasil perbaikannya.
    produk.sort(key=lambda p: (not p["masalah"], -p["terjual_30h"]))
    isi = {"status": "ok", "diperiksa_pada": int(time.time()), "produk": produk, "galat": galat,
           "perlu_perbaikan": sum(1 for p in produk if p["masalah"]),
           "tanpa_data": sum(1 for p in produk if p["masalah"] is None)}
    _cache.update(waktu=time.time(), isi=isi)
    return isi
