from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from models.models import CleanSales, Promotion, TikTokStockSnapshot
from services.harga_berlaku import bangun_lapisan, catatan, nilai_produk, _aktif
from services.status_pesanan import STATUS_BUCKET

router = APIRouter(prefix="/report", tags=["report"])

# Promo yang sudah berakhir dibersihkan sync setelah 7 hari, jadi pesanan lebih
# lama dari itu tak punya pembanding.
HARI_PESANAN = 7
HARI_DEPAN = 2

URUTAN_KEPASTIAN = {"ada_lapisan_tersembunyi": 0, "harga_belum_berlaku": 1,
                    "campur": 2, "perkiraan": 3, "terkonfirmasi": 4}


def _iso(dt):
    return dt.isoformat() if dt else None


@router.get("/harga-berlaku")
async def harga_berlaku(db: AsyncSession = Depends(get_db)):
    now = datetime.now(timezone.utc)

    proms = (await db.execute(
        select(Promotion).where(
            Promotion.marketplace == "tiktok",
            Promotion.synced_products.isnot(None),
            Promotion.berakhir_at >= now - timedelta(days=HARI_PESANAN),
            Promotion.mulai_at <= now + timedelta(days=HARI_DEPAN),
        )
    )).scalars().all()
    lapisan_per_produk = bangun_lapisan([{
        "id": p.id, "nama": p.nama or "", "tipe": p.tipe, "mulai_at": p.mulai_at,
        "berakhir_at": p.berakhir_at, "diskon_pct": p.diskon_pct,
        "diskon_nominal": p.diskon_nominal, "min_belanja": p.min_belanja,
        "synced_products": p.synced_products, "nonaktif": not p.is_active,
    } for p in proms])

    snap = (await db.execute(
        select(TikTokStockSnapshot).where(TikTokStockSnapshot.status == "ACTIVATE")
    )).scalars().all()
    produk: dict[str, dict] = {}
    for r in snap:
        pid = str(r.tiktok_product_id or "")
        if not pid:
            continue
        d = produk.setdefault(pid, {"nama": r.product_name or pid, "sku_dasar": {},
                                    "coret": 0.0, "stok": 0})
        if r.tiktok_sku_id and r.price:
            d["sku_dasar"][str(r.tiktok_sku_id)] = float(r.price)
        d["coret"] = max(d["coret"], float(r.original_price or 0), float(r.price or 0))
        d["stok"] += int(r.stock_available or 0)

    waktu = func.coalesce(CleanSales.paid_time, CleanSales.created_at)
    baris = (await db.execute(
        select(CleanSales.tiktok_product_id, CleanSales.tiktok_sku_id,
               CleanSales.net_sales, CleanSales.quantity, waktu.label("waktu_pesanan"))
        .where(CleanSales.marketplace == "tiktok",
               CleanSales.is_fake_order == False,  # noqa: E712
               CleanSales.tiktok_product_id.in_(list(produk)) if produk else False,
               STATUS_BUCKET != "dibatalkan",
               CleanSales.net_sales > 0, CleanSales.quantity > 0,
               waktu >= now - timedelta(days=HARI_PESANAN))
    )).all() if produk else []
    pesanan: dict[str, list[dict]] = defaultdict(list)
    for r in baris:
        t = r.waktu_pesanan if r.waktu_pesanan.tzinfo else r.waktu_pesanan.replace(tzinfo=timezone.utc)
        pesanan[str(r.tiktok_product_id)].append(
            {"waktu": t, "sku_id": str(r.tiktok_sku_id or "") or None,
             "harga": float(r.net_sales) / int(r.quantity)})

    hasil = []
    for pid, d in produk.items():
        lap = lapisan_per_produk.get(pid, [])
        if not lap and not pesanan.get(pid) and d["stok"] <= 0:
            continue
        n = nilai_produk(lap, d["sku_dasar"], pesanan.get(pid, []), now)
        m = n["menang"]
        hasil.append({
            "produk_id": pid, "nama": d["nama"], "stok": d["stok"],
            "coret": d["coret"] or None,
            "harga_dasar": max(d["sku_dasar"].values(), default=None),
            "harga_min": n["harga_min"], "harga_max": n["harga_max"],
            "program": ({"nama": m["nama"], "jenis": m["jenis"], "berakhir": _iso(m["berakhir"])}
                        if m else None),
            "kepastian": n["kepastian"], "n_pesanan": n["n_pesanan"],
            "rincian_pesanan": n["rincian"], "median_dibayar": n["median_dibayar"],
            "pesanan_terakhir": _iso(n["pesanan_terakhir"]),
            "lapisan": [{
                "nama": l["nama"], "jenis": l["jenis"],
                "status": ("dimatikan" if l["nonaktif"] else "aktif" if _aktif(l, now)
                           else "akan_datang" if l["mulai"] and l["mulai"] > now else "berakhir"),
                "harga_min": min(([l["harga_produk"]] if l["harga_produk"] else []) + list(l["harga_sku"].values()), default=None),
                "harga_max": max(([l["harga_produk"]] if l["harga_produk"] else []) + list(l["harga_sku"].values()), default=None),
                "mulai": _iso(l["mulai"]), "berakhir": _iso(l["berakhir"]),
                **({"potongan": l.get("potongan"), "persen": l.get("persen"),
                    "min_belanja": l.get("min_belanja")} if l["jenis"] == "voucher" else {}),
            } for l in sorted(lap, key=lambda x: x["mulai"] or now)
                       if l["berakhir"] and l["berakhir"] >= now - timedelta(hours=24) and not l["nonaktif"]],
            "catatan": catatan(lap, now),
        })
    hasil.sort(key=lambda x: (URUTAN_KEPASTIAN[x["kepastian"]], x["nama"]))
    ringkas: dict[str, int] = defaultdict(int)
    for h in hasil:
        ringkas[h["kepastian"]] += 1
    return {"dihitung": _iso(now), "ringkas": dict(ringkas), "produk": hasil,
            "batasan": ["Smart Growth milik seller, kampanye resmi TikTok, dan koin tidak terbaca API.",
                        "Aturan potongan Beli Banyak Lebih Hemat belum diambil.",
                        "Bila dua lapisan aktif bersamaan, diasumsikan harga termurah yang dipakai."]}
