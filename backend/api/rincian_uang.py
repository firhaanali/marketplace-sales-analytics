"""Rincian uang per pesanan TikTok — harga, potongan, dan fee dari API. Hanya membaca.

Fee per jenis (mis. biaya layanan pre-order) tidak disimpan di clean_sales: sinkron
menjumlahkannya ke platform_commission. Endpoint ini membacanya langsung dari TikTok.
Tidak mengembalikan data pembeli/alamat.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from models.models import CleanSales
from services.hpp_lookup import hpp_per_item, tanggal_hpp
from services.rincian_biaya import label as label_biaya
from services.tiktok_client import TikTokClient

router = APIRouter(prefix="/report", tags=["rincian-uang"])

PRE_ORDER_SETELAH = timedelta(days=7)
_LEWATI = ("id", "time", "currency", "rate")


def angka_datar(obj, awalan: str = "") -> dict[str, float]:
    hasil: dict[str, float] = defaultdict(float)
    if isinstance(obj, dict):
        for k, v in obj.items():
            jalur = f"{awalan}.{k}" if awalan else str(k)
            if isinstance(v, (dict, list)):
                for kk, vv in angka_datar(v, jalur).items():
                    hasil[kk] += vv
            elif not isinstance(v, bool) and not any(t in str(k).lower() for t in _LEWATI):
                try:
                    hasil[jalur] += float(v)
                except (TypeError, ValueError):
                    pass
    elif isinstance(obj, list):
        for v in obj:
            for kk, vv in angka_datar(v, awalan).items():
                hasil[kk] += vv
    return dict(hasil)


def _bukan_nol(d: dict[str, float]) -> dict[str, float]:
    return {k: round(v, 2) for k, v in sorted(d.items()) if abs(v) >= 0.005}


async def _shop_pesanan(db: AsyncSession, order_id: str) -> str:
    shop = (await db.execute(
        select(CleanSales.shop_id).where(CleanSales.marketplace == "tiktok",
                                         CleanSales.order_id == order_id).limit(1)
    )).scalar()
    if not shop:
        raise HTTPException(404, "Pesanan TikTok tidak ditemukan")
    return shop


_DIABAIKAN = {"affiliate_commission_amount_before_pit"}


def susun_rincian(keu: dict[str, float]) -> list[dict]:
    def g(k: str) -> float:
        return keu.get(f"sku_transactions.{k}", 0.0)

    baris = [
        {"label": "Harga awal", "nilai": g("revenue_breakdown.subtotal_before_discount_amount")},
        {"label": "Diskon dari Anda", "nilai": g("revenue_breakdown.seller_discount_amount")},
    ]
    lain = round(keu.get("revenue_amount", 0.0) - sum(b["nilai"] for b in baris), 2)
    if abs(lain) >= 1:
        baris.append({"label": "Penyesuaian pendapatan", "nilai": lain})
    baris.append({"label": "Pendapatan", "nilai": keu.get("revenue_amount", 0.0), "jenis": "subtotal"})
    awalan_fee = "sku_transactions.fee_tax_breakdown."
    for k, v in sorted(keu.items(), key=lambda kv: kv[1]):
        if not k.startswith(awalan_fee) or not v:
            continue
        nama = k.rsplit(".", 1)[-1]
        if nama in _DIABAIKAN:
            continue
        label, ket = label_biaya("tiktok", nama)
        baris.append({"label": label, "nilai": v, "keterangan": ket, "jenis": "biaya"})
    logistik = g("shipping_cost_breakdown.logistics_service_fee")
    if logistik:
        baris.append({"label": "Biaya layanan logistik", "nilai": logistik, "jenis": "biaya"})
    ongkir = round(keu.get("shipping_cost_amount", 0.0) - logistik, 2)
    if abs(ongkir) >= 1:
        baris.append({"label": "Ongkir ditanggung Anda", "nilai": ongkir, "jenis": "biaya"})
    biaya = sum(b["nilai"] for b in baris if b.get("jenis") == "biaya")
    sisa = round(keu.get("settlement_amount", 0.0) - keu.get("revenue_amount", 0.0) - biaya, 2)
    if abs(sisa) >= 1:
        baris.append({"label": "Penyesuaian lain", "nilai": sisa, "jenis": "biaya"})
    baris.append({"label": "Uang cair", "nilai": keu.get("settlement_amount", 0.0), "jenis": "total"})
    return [{**b, "nilai": round(b["nilai"])} for b in baris]


@router.get("/rincian-uang/pesanan")
async def rincian_uang(order_id: str = Query(..., pattern=r"^\d{6,30}$"),
                       db: AsyncSession = Depends(get_db)):
    shop = await _shop_pesanan(db, order_id)
    client = await TikTokClient.from_db(db, shop)
    async with client:
        orders = await client.get_order_details([order_id])
        try:
            keu = angka_datar(await client.get_order_statement(order_id))
            keu_err = None
        except ValueError as e:
            keu, keu_err = {}, str(e)[:200]
    raw = orders[0].raw if orders else {}
    diskon_platform = sum(float(li.get("platform_discount") or 0) for li in raw.get("line_items") or [])

    item_rows = (await db.execute(
        select(CleanSales.marketplace, CleanSales.seller_sku, CleanSales.quantity, CleanSales.paid_time)
        .where(CleanSales.marketplace == "tiktok", CleanSales.order_id == order_id)
    )).all()
    hpp_map = await hpp_per_item(db, item_rows)
    per_item = [hpp_map.get((r.marketplace, str(r.seller_sku or "").strip(), tanggal_hpp(r.paid_time)))
                for r in item_rows]
    hpp = None
    if item_rows and all(h is not None for h in per_item):
        hpp = round(sum(h * int(r.quantity or 0) for h, r in zip(per_item, item_rows)))

    cair = bool(keu.get("settlement_amount"))
    return {
        "order_id": order_id,
        "cair": cair,
        "rincian": susun_rincian(keu) if cair else [],
        "diskon_platform": round(diskon_platform),
        "hpp": hpp,
        "laba": round(keu["settlement_amount"] - hpp) if cair and hpp is not None else None,
        "keuangan_error": keu_err,
    }


@router.get("/rincian-uang/pre-order")
async def biaya_pre_order(hari: int = Query(180, ge=7, le=730),
                          maks: int = Query(100, ge=1, le=150),
                          lewati: int = Query(0, ge=0),
                          db: AsyncSession = Depends(get_db)):
    """Total fee pesanan pre-order TikTok yang sudah cair, per jenis fee, dari API.
    Satu panggilan API per pesanan → ambil bertahap dengan `lewati` (batas waktu proxy)."""
    sejak = datetime.now(timezone.utc) - timedelta(days=hari)
    po = (CleanSales.shipping_due_time - CleanSales.paid_time) > PRE_ORDER_SETELAH
    rows = (await db.execute(
        select(CleanSales.order_id, CleanSales.shop_id,
               func.sum(CleanSales.net_sales).label("net"),
               func.sum(CleanSales.settlement_amount).label("cair"))
        .where(CleanSales.marketplace == "tiktok", po, CleanSales.paid_time >= sejak,
               CleanSales.settlement_status == "lunas", CleanSales.is_fake_order.is_not(True))
        .group_by(CleanSales.order_id, CleanSales.shop_id)
        .order_by(CleanSales.order_id.desc()).offset(lewati).limit(maks)
    )).all()
    belum = (await db.execute(
        select(func.count(func.distinct(CleanSales.order_id)), func.coalesce(func.sum(CleanSales.net_sales), 0))
        .where(CleanSales.marketplace == "tiktok", po, CleanSales.paid_time >= sejak,
               CleanSales.settlement_status == "belum_turun", CleanSales.is_fake_order.is_not(True))
    )).one()

    total: dict[str, float] = defaultdict(float)
    gagal = 0
    per_shop: dict[str, list] = defaultdict(list)
    for r in rows:
        per_shop[r.shop_id].append(r.order_id)
    for shop, ids in per_shop.items():
        client = await TikTokClient.from_db(db, shop)
        async with client:
            for oid in ids:
                try:
                    for k, v in angka_datar(await client.get_order_statement(oid)).items():
                        total[k] += v
                except ValueError:
                    gagal += 1
    net = sum(float(r.net or 0) for r in rows)
    return {
        "pesanan": len(rows), "gagal_dibaca": gagal,
        "net_sales": round(net), "cair": round(sum(float(r.cair or 0) for r in rows)),
        "fee": _bukan_nol(total),
        "belum_cair": {"pesanan": int(belum[0]), "net_sales": round(float(belum[1]))},
    }
