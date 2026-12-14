from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Numeric, case, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from deps.auth import get_current_user
from services.area_akses import punya_bisnis
from models.models import CleanSales, OAuthToken, ReturnRequest
from services.hpp_lookup import hpp_per_item, tanggal_hpp
from services.status_pesanan import BUCKETS, STATUS_BUCKET

MENUNGGU_TINDAKAN = ("belum_bayar", "diproses")

router = APIRouter(prefix="/report", tags=["report"])

WIB = timezone(timedelta(hours=7))
PAGE_SIZE = 100
PRE_ORDER_SETELAH = timedelta(days=7)

RASIO_CAIR_CADANGAN = {"tiktok": 0.65, "shopee": 0.70, "lazada": 0.80}
RASIO_MIN_PESANAN = 5


async def _rasio_cair(db: AsyncSession) -> tuple[dict[tuple[str, str], float], dict[str, float]]:
    produk = func.lower(func.split_part(CleanSales.seller_sku, "-", 1))
    tiktok = CleanSales.marketplace == "tiktok"
    nilai = case((tiktok, CleanSales.rincian_biaya["pendapatan"].astext.cast(Numeric)),
                 else_=CleanSales.net_sales)
    dasar = [CleanSales.settlement_status == "lunas", CleanSales.net_sales > 0,
             CleanSales.settlement_amount > 0, CleanSales.is_fake_order.is_not(True),
             CleanSales.paid_time >= func.now() - text("interval '90 days'"),
             or_(~tiktok, CleanSales.rincian_biaya.is_not(None))]
    per_produk = {
        (r.marketplace, r.produk): float(r.rasio)
        for r in (await db.execute(
            select(CleanSales.marketplace, produk.label("produk"),
                   (func.sum(CleanSales.settlement_amount) / func.sum(nilai)).label("rasio"))
            .where(*dasar).group_by(CleanSales.marketplace, produk)
            .having(func.count(func.distinct(CleanSales.order_id)) >= RASIO_MIN_PESANAN)
        )).all()
    }
    per_mp = {
        r.marketplace: float(r.rasio)
        for r in (await db.execute(
            select(CleanSales.marketplace,
                   (func.sum(CleanSales.settlement_amount) / func.sum(nilai)).label("rasio"))
            .where(*dasar).group_by(CleanSales.marketplace)
        )).all()
    }
    return per_produk, per_mp


def _dasar_tiktok(it) -> float:
    return float(it.net_sales or 0) + float(it.platform_discounts or 0)


async def _laba_per_pesanan(db: AsyncSession, rows) -> dict[tuple[str, str], dict]:
    if not rows:
        return {}
    order_ids = [r.order_id for r in rows]
    items = (await db.execute(
        select(CleanSales.marketplace, CleanSales.order_id, CleanSales.seller_sku,
               CleanSales.quantity, CleanSales.net_sales, CleanSales.settlement_amount,
               CleanSales.settlement_status, CleanSales.platform_discounts, CleanSales.paid_time)
        .where(CleanSales.order_id.in_(order_ids))
    )).all()
    hpp = await hpp_per_item(db, items)
    rasio_produk, rasio_mp = await _rasio_cair(db)
    per: dict[tuple[str, str], dict] = {}
    for it in items:
        g = per.setdefault((it.marketplace, it.order_id),
                           {"hpp": 0.0, "lengkap": True, "settle": 0.0, "net": 0.0, "est": 0.0, "lunas": True})
        h = hpp.get((it.marketplace, str(it.seller_sku or "").strip(), tanggal_hpp(it.paid_time)))
        if h is None:
            g["lengkap"] = False
        else:
            g["hpp"] += h * int(it.quantity or 0)
        g["net"] += float(it.net_sales or 0)
        produk = str(it.seller_sku or "").split("-", 1)[0].lower()
        rasio = rasio_produk.get((it.marketplace, produk)) or rasio_mp.get(it.marketplace) \
            or RASIO_CAIR_CADANGAN.get(it.marketplace, 0.7)
        g["est"] += _dasar_tiktok(it) * rasio if it.marketplace == "tiktok" \
            else float(it.net_sales or 0) * rasio
        g["settle"] += float(it.settlement_amount or 0)
        if it.settlement_status != "lunas" or float(it.settlement_amount or 0) <= 0:
            g["lunas"] = False
    hasil = {}
    for k, g in per.items():
        if not g["lengkap"]:
            hasil[k] = {"laba": None, "dasar": None, "settle": g["settle"]}
        elif g["lunas"]:
            hasil[k] = {"laba": round(g["settle"] - g["hpp"]), "dasar": "settlement", "settle": g["settle"]}
        else:
            hasil[k] = {"laba": round(g["est"] - g["hpp"]),
                        "dasar": "estimasi", "settle": g["settle"]}
    return hasil


def laba_tampil(status: str | None, info: dict | None) -> dict:
    """Profit shown on one order. A returned order never earns the estimate (13 Dec 2026: a failed COD delivery
    on Lazada showed 'laba ≈ Rp42.057'): the goods come back, so HPP is not lost, and the only figure is what the
    marketplace kept (a negative settlement). Cancelled orders show nothing."""
    if status == "dibatalkan" or not info:
        return {"laba": None, "laba_dasar": None}
    if status == "retur":
        s = float(info.get("settle") or 0)
        return {"laba": round(s), "laba_dasar": "retur"} if s < 0 else {"laba": None, "laba_dasar": None}
    return {"laba": info.get("laba"), "laba_dasar": info.get("dasar")}


async def _foto_sku(db: AsyncSession, skus) -> dict[str, int]:
    kunci = {str(s or "").lower() for s in skus if s}
    if not kunci:
        return {}
    prod = (await db.execute(text(
        "select slug, kombinasi from catalog_products where aktif and kombinasi is not null"
    ))).all()
    peta: dict[str, tuple[str, str | None]] = {}
    for slug, kombinasi in prod:
        for k in (kombinasi or []):
            sku = str(k.get("sku") or "").lower()
            if sku in kunci and sku not in peta:
                atribut = k.get("atribut") or {}
                warna = atribut.get("Warna") or atribut.get("Color") or atribut.get("Colour")
                peta[sku] = (slug, warna)
    if not peta:
        return {}
    slugs = list({v[0] for v in peta.values()})
    gambar = (await db.execute(text(
        "select id, slug, varian from catalog_images where slug = any(:s) order by urutan, id"
    ), {"s": slugs})).all()
    utama: dict[str, int] = {}
    per_warna: dict[tuple[str, str], int] = {}
    for gid, slug, varian in gambar:
        if varian is None:
            utama.setdefault(slug, gid)
        else:
            per_warna.setdefault((slug, varian.lower()), gid)
    hasil = {}
    for sku, (slug, warna) in peta.items():
        gid = (per_warna.get((slug, warna.lower())) if warna else None) or utama.get(slug)
        if gid:
            hasil[sku] = gid
    return hasil


def _rentang_utc(dari: date | None, sampai: date | None):
    awal = datetime.combine(dari, time.min, WIB).astimezone(timezone.utc) if dari else None
    akhir = (datetime.combine(sampai + timedelta(days=1), time.min, WIB)
             .astimezone(timezone.utc) if sampai else None)
    return awal, akhir


@router.get("/pesanan/baru")
async def pesanan_baru(
    sejak: datetime = Query(..., description="ISO; hanya pesanan yang MASUK ke sistem setelah ini"),
    db: AsyncSession = Depends(get_db),
):
    if sejak.tzinfo is None:
        sejak = sejak.replace(tzinfo=timezone.utc)
    rows = (await db.execute(
        select(CleanSales.marketplace, CleanSales.order_id,
               func.max(CleanSales.product_name).label("produk"),
               func.sum(CleanSales.quantity).label("qty"),
               func.sum(CleanSales.net_sales).label("nilai"))
        .where(CleanSales.created_at > sejak,
               CleanSales.is_fake_order.is_not(True),
               STATUS_BUCKET.in_(("diproses", "dikirim", "selesai")))
        .group_by(CleanSales.marketplace, CleanSales.order_id)
        .limit(50)
    )).all()
    return {
        "sekarang": datetime.now(timezone.utc).isoformat(),
        "jumlah": len(rows),
        "nilai": round(sum(float(r.nilai or 0) for r in rows)),
        "contoh": [{"marketplace": r.marketplace, "order_id": r.order_id, "produk": r.produk,
                    "qty": int(r.qty or 0), "nilai": float(r.nilai or 0)} for r in rows[:3]],
    }


@router.get("/pesanan/detail")
async def detail_pesanan(
    marketplace: str = Query(...),
    order_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    rows = (await db.execute(
        select(CleanSales).where(CleanSales.marketplace == marketplace,
                                 CleanSales.order_id == order_id)
        .order_by(CleanSales.seller_sku)
    )).scalars().all()
    if not rows:
        raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan")
    foto = await _foto_sku(db, [r.seller_sku for r in rows])
    r0 = rows[0]
    return {
        "order_id": order_id,
        "marketplace": marketplace,
        "penerima": r0.recipient_name,
        "telepon": r0.recipient_phone,
        "kota": r0.city,
        "pembayaran": r0.payment_method,
        "kurir": r0.shipping_provider_name,
        "resi": r0.tracking_id,
        "items": [{
            "sku": r.seller_sku,
            "produk": r.product_name,
            "variasi": r.variation,
            "qty": int(r.quantity or 0),
            "net_sales": float(r.net_sales or 0),
            "foto": foto.get(str(r.seller_sku or "").lower()),
        } for r in rows],
    }


@router.get("/pesanan")
async def get_pesanan(
    marketplace: str | None = Query(None, description="tiktok | shopee | lazada"),
    shop_id: str | None = Query(None),
    status: str | None = Query(None, description="|".join(BUCKETS)),
    q: str | None = Query(None, description="order id / no. resi / penerima / pembeli / SKU"),
    dari: date | None = Query(None, description="YYYY-MM-DD (WIB)"),
    sampai: date | None = Query(None, description="YYYY-MM-DD (WIB)"),
    kurir: str | None = Query(None, description="nama ekspedisi persis, mis. 'J&T Express'"),
    pembayaran: str | None = Query(None, description="cod | non_cod"),
    tahap: str | None = Query(None, description="khusus status diproses: belum_diatur | menunggu_pickup"),
    jenis: str | None = Query(None, description="ready | preorder (batas kirim > 7 hari dari bayar)"),
    batal: str | None = Query(None, description="khusus status dibatalkan: gagal_kirim | telat_bayar | penjual | pembeli | lainnya"),
    page: int = Query(1, ge=1),
    db: AsyncSession = Depends(get_db),
    user=Depends(get_current_user),
):
    if jenis and jenis not in ("ready", "preorder"):
        raise HTTPException(status_code=422, detail="jenis harus ready atau preorder")
    if batal and batal not in ("gagal_kirim", "telat_bayar", "penjual", "pembeli", "lainnya"):
        raise HTTPException(status_code=422, detail="batal tidak dikenal")
    if tahap and tahap not in ("belum_diatur", "menunggu_pickup"):
        raise HTTPException(status_code=422, detail="tahap harus belum_diatur atau menunggu_pickup")
    if pembayaran and pembayaran not in ("cod", "non_cod"):
        raise HTTPException(status_code=422, detail="pembayaran harus cod atau non_cod")
    if status and status not in BUCKETS:
        raise HTTPException(status_code=422, detail=f"status harus salah satu: {', '.join(BUCKETS)}")
    if dari and sampai and dari > sampai:
        raise HTTPException(status_code=422, detail="Tanggal 'dari' setelah 'sampai'.")

    filters_dasar = []
    if marketplace:
        filters_dasar.append(CleanSales.marketplace == marketplace)
    if shop_id:
        filters_dasar.append(CleanSales.shop_id == shop_id)
    if kurir:
        filters_dasar.append(CleanSales.shipping_provider_name == kurir)
    if jenis:
        po = (CleanSales.shipping_due_time - CleanSales.paid_time) > PRE_ORDER_SETELAH
        filters_dasar.append(po if jenis == "preorder" else ~func.coalesce(po, False))
    if pembayaran:
        cod = func.coalesce(CleanSales.payment_method, "").ilike("%cash on delivery%") | \
              func.coalesce(CleanSales.payment_method, "").ilike("%cod%")
        filters_dasar.append(cod if pembayaran == "cod" else ~cod)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        retur_cocok = select(ReturnRequest.order_id).where(or_(
            ReturnRequest.raw["return_tracking_number"].astext.ilike(kw),
            ReturnRequest.raw["tracking_number"].astext.ilike(kw)))
        filters_dasar.append(or_(
            CleanSales.order_id.in_(retur_cocok),
            CleanSales.order_id.ilike(kw),
            CleanSales.tracking_id.ilike(kw),
            CleanSales.recipient_name.ilike(kw),
            CleanSales.buyer_username.ilike(kw),
            CleanSales.seller_sku.ilike(kw),
        ))

    filters = list(filters_dasar)
    awal, akhir = _rentang_utc(dari, sampai)
    if awal:
        filters.append(CleanSales.paid_time >= awal)
    if akhir:
        filters.append(CleanSales.paid_time < akhir)

    ringkas_rows = (await db.execute(
        select(STATUS_BUCKET.label("b"),
               func.count(func.distinct(CleanSales.order_id)).label("n"),
               func.sum(CleanSales.net_sales).label("nilai"),
               func.sum(CleanSales.quantity).label("qty"))
        .where(*filters)
        .group_by(STATUS_BUCKET)
    )).all()
    per_status = {b: 0 for b in BUCKETS}
    nilai_per_status = {b: 0.0 for b in BUCKETS}
    qty_per_status = {b: 0 for b in BUCKETS}
    for r in ringkas_rows:
        per_status[r.b] = int(r.n)
        nilai_per_status[r.b] = float(r.nilai or 0)
        qty_per_status[r.b] = int(r.qty or 0)

    tertunda: dict[str, int] = {}
    tertunda_lama = None
    if awal is not None or akhir is not None:
        diluar = [CleanSales.paid_time.is_(None)]
        if awal is not None:
            diluar.append(CleanSales.paid_time < awal)
        if akhir is not None:
            diluar.append(CleanSales.paid_time >= akhir)
        baris = (await db.execute(
            select(STATUS_BUCKET.label("b"),
                   func.count(func.distinct(CleanSales.order_id)).label("n"),
                   func.min(CleanSales.paid_time).label("lama"))
            .where(*filters_dasar, or_(*diluar),
                   STATUS_BUCKET.in_(MENUNGGU_TINDAKAN))
            .group_by(STATUS_BUCKET)
        )).all()
        for r in baris:
            if r.n:
                tertunda[r.b] = int(r.n)
                if r.lama and (tertunda_lama is None or r.lama < tertunda_lama):
                    tertunda_lama = r.lama

    sudah_resi = func.coalesce(CleanSales.tracking_id, "") != ""
    tahap_rows = (await db.execute(
        select(sudah_resi.label("ada"), func.count(func.distinct(CleanSales.order_id)).label("n"))
        .where(*filters, STATUS_BUCKET == "diproses")
        .group_by(sudah_resi)
    )).all()
    per_tahap = {"belum_diatur": 0, "menunggu_pickup": 0}
    for r in tahap_rows:
        per_tahap["menunggu_pickup" if r.ada else "belum_diatur"] = int(r.n)

    alasan = func.lower(func.coalesce(CleanSales.cancel_reason, ""))
    gagal_kirim = or_(alasan.like("%pengiriman paket gagal%"), alasan.like("%delivery failed%"))
    telat_bayar = or_(alasan.like("%terlambat membayar%"), alasan.like("%overdue%"))
    oleh = func.upper(func.coalesce(CleanSales.cancel_by, ""))
    penjual = oleh.like("SELLER%")
    pembeli = or_(oleh.like("BUYER%"), oleh == "USER")
    ember_batal = case(
        (gagal_kirim, "gagal_kirim"), (telat_bayar, "telat_bayar"), (penjual, "penjual"),
        (pembeli, "pembeli"), else_="lainnya")
    batal_rows = (await db.execute(
        select(ember_batal.label("e"), func.count(func.distinct(CleanSales.order_id)).label("n"))
        .where(*filters, STATUS_BUCKET == "dibatalkan")
        .group_by(ember_batal)
    )).all()
    per_batal = {"gagal_kirim": 0, "telat_bayar": 0, "penjual": 0, "pembeli": 0, "lainnya": 0}
    for r in batal_rows:
        per_batal[r.e] = int(r.n)

    if status:
        filters.append(STATUS_BUCKET == status)
    if batal:
        filters.append(STATUS_BUCKET == "dibatalkan")
        filters.append(ember_batal == batal)
    if tahap:
        filters.append(STATUS_BUCKET == "diproses")
        filters.append(sudah_resi if tahap == "menunggu_pickup" else ~sudah_resi)

    waktu = func.min(CleanSales.paid_time).label("waktu")
    grup = (
        select(
            CleanSales.marketplace,
            CleanSales.order_id,
            func.max(CleanSales.shop_id).label("shop_id"),
            waktu,
            func.max(STATUS_BUCKET).label("status"),
            func.max(CleanSales.order_status).label("status_asli"),
            func.max(CleanSales.settlement_status).label("settlement_status"),
            func.sum(CleanSales.quantity).label("qty"),
            func.count().label("baris"),
            func.max(CleanSales.product_name).label("produk"),
            func.max(CleanSales.seller_sku).label("sku"),
            func.sum(CleanSales.net_sales).label("net_sales"),
            func.max(CleanSales.tracking_id).label("resi"),
            func.max(CleanSales.shipping_provider_name).label("kurir"),
            func.max(CleanSales.recipient_name).label("penerima"),
            func.max(CleanSales.city).label("kota"),
            func.max(CleanSales.payment_method).label("pembayaran"),
            func.max(CleanSales.shipped_time).label("dikirim_at"),
            func.max(CleanSales.delivered_time).label("sampai_at"),
            func.min(CleanSales.shipping_due_time).label("batas_kirim"),
            func.bool_or(CleanSales.is_fake_order).label("fake"),
        )
        .where(*filters)
        .group_by(CleanSales.marketplace, CleanSales.order_id)
    )

    total = (await db.execute(
        select(func.count()).select_from(grup.subquery())
    )).scalar_one()

    urut = ([func.min(CleanSales.shipping_due_time).asc().nulls_last()]
            if status in MENUNGGU_TINDAKAN else []) + [waktu.desc().nulls_last()]
    rows = (await db.execute(
        grup.order_by(*urut, CleanSales.order_id.desc())
        .limit(PAGE_SIZE).offset((page - 1) * PAGE_SIZE)
    )).all()

    opsi_kurir = [r[0] for r in (await db.execute(
        select(CleanSales.shipping_provider_name).where(CleanSales.shipping_provider_name.is_not(None))
        .distinct().order_by(CleanSales.shipping_provider_name).limit(30)
    )).all()]

    laba = await _laba_per_pesanan(db, rows) if punya_bisnis(user) else {}
    resi_retur = {}
    if rows:
        for oid, raw in (await db.execute(
            select(ReturnRequest.order_id, ReturnRequest.raw)
            .where(ReturnRequest.order_id.in_([r.order_id for r in rows]))
        )).all():
            from services.stok_gudang import resi_retur as _resi_retur
            no = _resi_retur(raw)
            if no:
                resi_retur[oid] = no

    foto = await _foto_sku(db, [r.sku for r in rows])

    nama_toko = {
        (r.marketplace, r.shop_id): r.shop_name
        for r in (await db.execute(
            select(OAuthToken.marketplace, OAuthToken.shop_id, OAuthToken.shop_name)
        )).all()
    }

    def _iso(dt):
        return dt.astimezone(WIB).isoformat() if dt else None

    return {
        "total": int(total or 0),
        "opsi": {"kurir": opsi_kurir},
        "per_tahap": per_tahap,
        "per_batal": per_batal,
        "page": page,
        "page_size": PAGE_SIZE,
        "per_status": per_status,
        "nilai_per_status": nilai_per_status,
        "qty_per_status": qty_per_status,
        "tertunda_luar_rentang": {
            "per_status": tertunda,
            "total": sum(tertunda.values()),
            "paling_lama": _iso(tertunda_lama),
        },
        "ringkas": {
            "order_aktif": sum(v for k, v in per_status.items() if k != "dibatalkan"),
            "nilai_aktif": round(sum(v for k, v in nilai_per_status.items()
                                     if k != "dibatalkan"), 2),
            "qty_aktif": sum(v for k, v in qty_per_status.items() if k != "dibatalkan"),
            "order_batal": per_status.get("dibatalkan", 0),
            "nilai_batal": round(nilai_per_status.get("dibatalkan", 0.0), 2),
        },
        "items": [{
            "order_id": r.order_id,
            "marketplace": r.marketplace,
            "shop_id": r.shop_id,
            "toko": nama_toko.get((r.marketplace, r.shop_id)) or None,
            "waktu": _iso(r.waktu),
            "status": r.status,
            "status_asli": r.status_asli,
            "settlement_status": r.settlement_status,
            "qty": int(r.qty or 0),
            "jumlah_produk": int(r.baris or 0),
            "produk": r.produk,
            "sku": r.sku,
            "foto": foto.get(str(r.sku or "").lower()),
            "net_sales": float(r.net_sales or 0),
            "resi": r.resi,
            "kurir": r.kurir,
            "penerima": r.penerima,
            "kota": r.kota,
            "pembayaran": r.pembayaran,
            "dikirim_at": _iso(r.dikirim_at),
            "sampai_at": _iso(r.sampai_at),
            "batas_kirim": _iso(r.batas_kirim),
            "fake": bool(r.fake),
            "resi_retur": resi_retur.get(r.order_id),
            "pre_order": bool(r.batas_kirim and r.waktu and (r.batas_kirim - r.waktu) > PRE_ORDER_SETELAH),
            **laba_tampil(r.status, laba.get((r.marketplace, r.order_id))),
        } for r in rows],
    }


@router.get("/pesanan/pembatalan")
async def ringkasan_pembatalan(
    marketplace: str | None = Query(None, description="tiktok | shopee | lazada"),
    dari: date | None = Query(None, description="YYYY-MM-DD (WIB)"),
    sampai: date | None = Query(None, description="YYYY-MM-DD (WIB)"),
    db: AsyncSession = Depends(get_db),
):
    filters = [STATUS_BUCKET == "dibatalkan", CleanSales.is_fake_order.is_(False)]
    if marketplace:
        filters.append(CleanSales.marketplace == marketplace)
    awal, akhir = _rentang_utc(dari, sampai)
    if awal:
        filters.append(CleanSales.paid_time >= awal)
    if akhir:
        filters.append(CleanSales.paid_time < akhir)
    pesanan = func.count(func.distinct(CleanSales.order_id))
    alasan = (await db.execute(
        select(CleanSales.cancel_by, CleanSales.cancel_reason, pesanan.label("n"))
        .where(*filters).group_by(CleanSales.cancel_by, CleanSales.cancel_reason)
        .order_by(pesanan.desc())
    )).all()
    produk = func.split_part(CleanSales.seller_sku, "-", 1)
    per_produk = (await db.execute(
        select(produk.label("produk"), CleanSales.cancel_reason, pesanan.label("n"))
        .where(*filters).group_by(produk, CleanSales.cancel_reason)
        .order_by(produk, pesanan.desc())
    )).all()
    return {
        "per_alasan": [{"oleh": r.cancel_by, "alasan": r.cancel_reason, "pesanan": int(r.n)} for r in alasan],
        "per_produk": [{"produk": r.produk, "alasan": r.cancel_reason, "pesanan": int(r.n)} for r in per_produk],
    }
