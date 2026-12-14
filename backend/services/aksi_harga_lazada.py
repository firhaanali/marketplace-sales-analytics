"""Proposal: set a Lazada SALE price (what buyers see) for all SKUs of one product, after one approval tap.

Sources (opportunity_engine): `price_uncompetitive` (Lazada clearly dearer than another marketplace today →
sale price at the cheaper marketplace's displayed price) and `no_promo` (selling product without any discount
→ ~10% intro discount). Only the sale price is written; the normal (strike-through) price stays.

Gates, recomputed at execution from today's snapshot (never trusting the payload):
  1. exactly one ACTIVE listing for the seller_sku, same sku_id & shop as proposed (17 Nov 2026: duplicate
     listings made a price land on an old listing);
  2. displayed price still within ±5% of what it was when proposed;
  3. sale price < normal price, cut at most MAKS_TURUN_PCT;
  4. HPP known, sale price ≥ breakeven (`shopee_promo.titik_impas`) AND ≥ 10% margin after fee (Lazada's
     fee is still an assumed constant: no settled Lazada orders yet);
  5. stock on Lazada > 0 (a price on an empty listing moves nothing).
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import LazadaStockSnapshot
from services import aksi_usulan as au

logger = get_logger(__name__)

JENIS = "harga_lazada"
MAKS_TURUN_PCT = 40.0
TOLERANSI_BASI_PCT = 5.0
MASA_DISKON_HARI = 365
MARGIN_MIN = 0.10


def bulatkan_turun(x: float) -> int:
    return int(math.floor((x + 100) / 1000.0) * 1000 - 100)


def evaluasi(harga_diskon: float, harga_normal: float | None, harga_tampil: float | None, hpp: float | None,
             stok: int | None, *, harga_tampil_usul: float | None = None) -> tuple[bool, str]:
    from services.shopee_promo import fee_rate, titik_impas
    if not harga_diskon or harga_diskon <= 0:
        return False, "harga diskon tidak valid"
    if not harga_normal or not harga_tampil:
        return False, "harga listing tidak terbaca"
    if harga_tampil_usul:
        geser = abs(harga_tampil - harga_tampil_usul) / harga_tampil_usul * 100
        if geser > TOLERANSI_BASI_PCT:
            return False, f"data basi: harga tampil {harga_tampil_usul:,.0f} saat diusulkan, sekarang {harga_tampil:,.0f}"
    if harga_diskon >= harga_tampil:
        return False, "harga diskon tidak lebih rendah dari harga tampil sekarang"
    if harga_diskon >= harga_normal:
        return False, "harga diskon harus di bawah harga normal"
    turun = (harga_tampil - harga_diskon) / harga_tampil * 100
    if turun > MAKS_TURUN_PCT:
        return False, f"turun {turun:.0f}% melebihi batas {MAKS_TURUN_PCT:.0f}%"
    if not hpp:
        return False, "HPP belum diisi"
    impas = titik_impas(float(hpp), "lazada")
    if impas and harga_diskon < impas:
        return False, f"di bawah titik impas ±{impas:,.0f}"
    # Lazada has no settled orders yet (26 Nov 2026), so its fee is an assumed constant: keep a margin buffer.
    margin = (harga_diskon * (1 - fee_rate("lazada")) - float(hpp)) / harga_diskon
    if margin < MARGIN_MIN:
        return False, f"margin {margin * 100:.0f}% setelah fee di bawah {MARGIN_MIN * 100:.0f}%"
    if not stok or stok <= 0:
        return False, "stok Lazada 0"
    return True, ""


async def _listing(db: AsyncSession, seller_sku: str) -> tuple[LazadaStockSnapshot | None, str]:
    rows = [r for r in (await db.execute(select(LazadaStockSnapshot).where(
        LazadaStockSnapshot.seller_sku == seller_sku))).scalars().all() if str(r.status or "").lower() == "active"]
    if len(rows) != 1:
        return None, ("listing Lazada aktif tidak ditemukan" if not rows
                      else f"ada di {len(rows)} listing aktif, ambigu")
    return rows[0], ""


async def _hpp(db: AsyncSession, seller_sku: str) -> float | None:
    from services.hpp_lookup import get_hpp_bulk
    hari = date.today()
    h = (await get_hpp_bulk(db, [(seller_sku, hari)], marketplace="lazada")).get((seller_sku, hari))
    return float(h) if h else None


async def siapkan_payload(db: AsyncSession, seller_sku: str, harga_usul: float) -> tuple[dict | None, str]:
    snap, alasan = await _listing(db, seller_sku)
    if snap is None:
        return None, alasan
    normal = float(snap.price) if snap.price else None
    tampil = float(snap.original_price) if snap.original_price else normal
    diskon = bulatkan_turun(harga_usul)
    hpp = await _hpp(db, seller_sku)
    ok, alasan = evaluasi(diskon, normal, tampil, hpp, snap.stock_available)
    if not ok:
        return None, alasan
    return {"seller_sku": seller_sku, "sku_id": snap.lazada_sku_id, "shop_id": snap.shop_id,
            "harga_diskon": diskon, "harga_normal_usul": normal, "harga_tampil_usul": tampil, "hpp_usul": hpp}, ""


def produk_dari(sku: str | None) -> str:
    return (sku or "").split("-")[0].strip().lower()


def susun_ringkasan(nama: str, payload: dict, alasan: str) -> str:
    from services.shopee_promo import fee_rate
    rp = lambda x: f"Rp{x or 0:,.0f}".replace(",", ".")  # noqa: E731
    fee = fee_rate("lazada")
    items = payload["items"]

    def rentang(k: str) -> str:
        v = sorted({it[k] or 0 for it in items})
        return rp(v[0]) if len(v) == 1 else f"{rp(v[0])}–{rp(v[-1])}"
    sisa = min(it["harga_diskon"] * (1 - fee) - (it["hpp_usul"] or 0) for it in items)
    varian = [it["seller_sku"].split("-", 1)[1] if "-" in it["seller_sku"] else it["seller_sku"] for it in items]
    daftar = ", ".join(varian[:6]) + (f" +{len(varian) - 6} lagi" if len(varian) > 6 else "")
    return (f"Harga diskon Lazada {nama} ({len(items)} SKU: {daftar}): tampil {rentang('harga_tampil_usul')} → "
            f"{rentang('harga_diskon')}, harga normal tetap. HPP {rentang('hpp_usul')}, sisa terendah ±{rp(sisa)}/pcs "
            f"setelah fee ±{fee * 100:.0f}%. {alasan} Gerbang dicek ulang per SKU saat dijalankan.")


async def eksekutor(db: AsyncSession, usulan: dict) -> dict:
    """All SKUs of the product pass the gates, or nothing is written."""
    from services.audit_service import log_action
    from services.lazada_client import LazadaClient
    from services.lazada_inventory import sync_lazada_inventory

    p = usulan["payload"]
    shop_id, items = p.get("shop_id"), p.get("items") or []
    if not shop_id or not items or any(not it.get("seller_sku") or not it.get("sku_id") or not it.get("harga_diskon")
                                       for it in items):
        raise RuntimeError("payload tanpa shop_id/items lengkap, usulan tidak sah")
    if len(items) > 50:
        raise RuntimeError("lebih dari 50 SKU dalam satu usulan")
    hari = datetime.now(timezone.utc).date()
    kirim, audit = [], []
    for it in items:
        sku = it["seller_sku"]
        snap, alasan = await _listing(db, sku)
        if snap is None:
            raise RuntimeError(f"gerbang ditolak ({sku}): {alasan}")
        if snap.lazada_sku_id != it["sku_id"] or (snap.shop_id and snap.shop_id != shop_id):
            raise RuntimeError(f"gerbang ditolak ({sku}): listing berbeda dari saat diusulkan")
        normal = float(snap.price) if snap.price else None
        tampil = float(snap.original_price) if snap.original_price else normal
        ok, alasan = evaluasi(float(it["harga_diskon"]), normal, tampil, await _hpp(db, sku), snap.stock_available,
                              harga_tampil_usul=it.get("harga_tampil_usul"))
        if not ok:
            raise RuntimeError(f"gerbang ditolak ({sku}): {alasan}")
        kirim.append({"sku_id": it["sku_id"], "sale_price": int(it["harga_diskon"]),
                      "sale_start": hari.strftime("%Y-%m-%d"),
                      "sale_end": (hari + timedelta(days=MASA_DISKON_HARI)).strftime("%Y-%m-%d")})
        audit.append({"seller_sku": sku, "old_price": tampil, "new_price": None,
                      "new_sale_price": int(it["harga_diskon"])})

    client = await LazadaClient.from_db(db, shop_id)
    async with client:
        res = await client.update_price_quantity(kirim)
    detail = (res.get("detail") or (res.get("data") or {}).get("detail")) if isinstance(res, dict) else None
    await log_action(db, user=None, action="LAZADA_PRICE_UPDATE", resource_type="lazada_price", resource_id=shop_id,
                     detail={"via": f"telegram:usulan-{usulan['id']}", "items": audit, "ditolak_sebagian": bool(detail)},
                     ip_address=f"telegram:usulan-{usulan['id']}")
    await db.commit()
    if detail:
        raise RuntimeError("Lazada menolak sebagian: " + str(detail)[:150])
    terbaca: dict[str, float | None] = {}
    try:
        await sync_lazada_inventory(db, shop_id)
        rows = (await db.execute(select(LazadaStockSnapshot.lazada_sku_id, LazadaStockSnapshot.original_price).where(
            LazadaStockSnapshot.lazada_sku_id.in_([it["sku_id"] for it in items])))).all()
        terbaca = {r[0]: float(r[1]) if r[1] is not None else None for r in rows}
    except Exception as e:  # noqa: BLE001
        logger.warning("Baca ulang harga Lazada gagal: %s", type(e).__name__)
    cocok = [terbaca.get(it["sku_id"]) is not None and abs(terbaca[it["sku_id"]] - float(it["harga_diskon"])) <= 1
             for it in items]
    return {"produk": p.get("produk"), "sku": len(items), "terverifikasi": all(cocok),
            "terbaca": {k: v for k, v in terbaca.items()}}


async def usulkan_dari_peluang(db: AsyncSession, *, maks: int = 3, ttl_menit: int = 240,
                               pratinjau: bool = False, hanya_sku: str | None = None) -> dict:
    from services.opportunity_engine import compute_opportunities
    peluang = (await compute_opportunities(db, limit=200)).get("opportunities") or []
    cari = (hanya_sku or "").lower()
    kandidat = [o for o in peluang if o.get("executable") and (o.get("exec") or {}).get("marketplace") == "lazada"
                and o["exec"].get("kind") in ("set_sale_price", "discount")
                and (not cari or cari in (o["exec"]["seller_sku"].lower(), produk_dari(o["exec"]["seller_sku"])))]
    grup: dict[str, list[dict]] = {}
    for o in kandidat:
        grup.setdefault(produk_dari(o["exec"]["seller_sku"]), []).append(o)
    dibuat, dilewati = [], []
    for produk, ops in sorted(grup.items(), key=lambda g: -sum(o.get("potensi_omzet_bulan") or 0 for o in g[1])):
        if len(dibuat) >= maks:
            break
        nama = ops[0].get("product_name") or produk
        if au.rugi_disengaja(nama, produk):
            dilewati.append({"produk": produk, "alasan": "harga produk ini diatur pemilik (HARGA_RUGI_DISENGAJA)"})
            continue
        if await au.pernah_diusulkan(db, JENIS, "produk", produk, 1):
            dilewati.append({"produk": produk, "alasan": "sudah diusulkan dalam 24 jam terakhir"})
            continue
        items, shop_id = [], None
        for o in ops:
            sku = o["exec"]["seller_sku"]
            pay, alasan = await siapkan_payload(db, sku, float(o["exec"]["suggested_price"]))
            if pay is None:
                dilewati.append({"seller_sku": sku, "alasan": alasan})
                continue
            if shop_id and pay["shop_id"] != shop_id:
                dilewati.append({"seller_sku": sku, "alasan": "toko Lazada berbeda dari SKU lain produk ini"})
                continue
            shop_id = pay["shop_id"]
            items.append({k: pay[k] for k in ("seller_sku", "sku_id", "harga_diskon", "harga_normal_usul",
                                              "harga_tampil_usul", "hpp_usul")})
        if not items:
            continue
        payload = {"produk": produk, "shop_id": shop_id, "items": items[:50]}
        o0 = ops[0]
        sebab = (o0.get("detail") or "") if o0["type"] == "price_uncompetitive" else "Laku tanpa diskon; diskon perkenalan ±10%."
        ringkasan = susun_ringkasan(nama, payload, sebab)
        if pratinjau:
            dibuat.append({"id": None, "produk": produk, "seller_sku": items[0]["seller_sku"],
                           "ringkasan": ringkasan, "payload": payload})
            continue
        uid = await au.buat_usulan(db, jenis=JENIS, payload=payload, ringkasan=ringkasan,
                                   marketplace="lazada", shop_id=shop_id, ttl_menit=ttl_menit)
        if uid is None:
            dilewati.append({"produk": produk, "alasan": "usulan identik masih menunggu"})
            continue
        dibuat.append({"id": uid, "jenis": JENIS, "marketplace": "lazada", "produk": produk, "ringkasan": ringkasan,
                       "kedaluwarsa_at": datetime.now(timezone.utc) + timedelta(minutes=ttl_menit)})
    return {"pratinjau": pratinjau, "kandidat": len(kandidat), "dibuat": dibuat, "dilewati": dilewati}


au.EKSEKUTOR[JENIS] = eksekutor
