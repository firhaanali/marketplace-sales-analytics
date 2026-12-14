import math
import statistics
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, or_

from api.report_util import _prev_month_str
from config.database import get_db
from models.models import (
    SalesProfitFact,
    CleanSales,
    Promotion,
    PromotionProduct,
    TikTokStockSnapshot,
)
from services.status_pesanan import STATUS_BUCKET
from config.profil import TANPA_NAIK_CAMPAIGN

router = APIRouter(prefix="/report", tags=["report"])

FLASH_MINGGU_MUNDUR = 6
FLASH_PEMBANDING_MAKS = 4


async def _active_promo_skus(db: AsyncSession, now: datetime, marketplace: str | None = None) -> dict[tuple[str, str], str]:
    q = select(Promotion.id, Promotion.nama, Promotion.marketplace, Promotion.synced_products).where(
        Promotion.is_active.is_(True), Promotion.berakhir_at > now)
    if marketplace:
        q = q.where(Promotion.marketplace == marketplace)
    promos = (await db.execute(q)).all()
    if not promos:
        return {}
    info = {p.id: (p.marketplace or "", p.nama) for p in promos}
    result: dict[tuple[str, str], str] = {}
    manual = (await db.execute(select(PromotionProduct.promotion_id, PromotionProduct.seller_sku)
                               .where(PromotionProduct.promotion_id.in_(list(info))))).all()
    for row in manual:
        if row.seller_sku and row.promotion_id in info:
            mp, nama = info[row.promotion_id]
            result[(row.seller_sku, mp)] = nama
    sku_ids: dict[str, set[int]] = {}
    product_ids: dict[str, set[int]] = {}
    for promo in promos:
        if promo.marketplace != "tiktok" or not isinstance(promo.synced_products, list):
            continue
        for product in promo.synced_products:
            if not isinstance(product, dict):
                continue
            ids = [str(s.get("tiktok_sku_id")) for s in (product.get("skus") or [])
                   if isinstance(s, dict) and s.get("tiktok_sku_id")]
            for sid in ids:
                sku_ids.setdefault(sid, set()).add(promo.id)
            if not ids and product.get("tiktok_product_id"):
                product_ids.setdefault(str(product["tiktok_product_id"]), set()).add(promo.id)
    if sku_ids or product_ids:
        for model in (TikTokStockSnapshot, CleanSales):
            rows = (await db.execute(select(model.tiktok_sku_id, model.tiktok_product_id, model.seller_sku)
                .where(model.seller_sku.isnot(None), or_(model.tiktok_sku_id.in_(list(sku_ids)),
                                                         model.tiktok_product_id.in_(list(product_ids))))
                .distinct())).all()
            for row in rows:
                ids = sku_ids.get(str(row.tiktok_sku_id), set()) | product_ids.get(str(row.tiktok_product_id), set())
                for promo_id in ids:
                    mp, nama = info[promo_id]
                    result[(row.seller_sku, mp)] = nama
    return result


def _utc(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


class _BarisMedian:
    def __init__(self, rows):
        for kolom in ("qty", "sales", "fees", "sku_count", "baris", "baris_lunas"):
            setattr(self, kolom, statistics.median(float(getattr(r, kolom) or 0) for r in rows))


def _suggest_promo_type(margin_pct: float, avg_qty: float) -> str:
    if margin_pct >= 25 and avg_qty < 30:
        return "flash_sale"
    if margin_pct >= 15:
        return "diskon"
    if margin_pct >= 8:
        return "campaign"
    return "voucher"

def _suggest_reason(tipe: str, margin_pct: float, avg_qty: float, max_disc: float) -> str:
    qty_label = "sangat rendah" if avg_qty < 10 else "rendah" if avg_qty < 30 else "sedang"
    if tipe == "flash_sale":
        return (f"Margin tinggi ({margin_pct:.1f}%), volume {qty_label}, "
                f"Flash Sale mendorong urgensi pembelian (estimasi ruang diskon ±{max_disc:.0f}%; periksa titik impas)")
    if tipe == "diskon":
        return (f"Margin {margin_pct:.1f}%, estimasi ruang diskon {max_disc:.0f}%, "
                f"periksa titik impas sebelum membuat Diskon Produk")
    if tipe == "campaign":
        return (f"Margin {margin_pct:.1f}% cukup untuk ikut Campaign marketplace "
                f"(komisi + diskon platform biasanya 10–20%)")
    return (f"Margin tipis ({margin_pct:.1f}%), lebih aman pakai Voucher Toko "
            f"(potongan dari sisi toko, bukan per-produk)")

@router.get("/promo-recommendations")
async def get_promo_recommendations(
    marketplace: str | None = Query(None),
    months:      int        = Query(3, ge=1, le=12),
    margin_min:  float      = Query(5.0),
    exclude_in_promo: bool  = Query(True),
    limit:       int        = Query(30, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await _get_promo_recommendations_impl(
            marketplace, months, margin_min, exclude_in_promo, limit, db,
        )
    except Exception as e:
        import traceback
        traceback.print_exc()
        from fastapi import HTTPException
        raise HTTPException(500, f"Promo rec error: {type(e).__name__}: {str(e)[:300]}")

async def _get_promo_recommendations_impl(
    marketplace, months, margin_min, exclude_in_promo, limit, db,
):
    now = datetime.now(timezone.utc)
    bulan_list: list[str] = []
    year, month = now.year, now.month
    for _ in range(months):
        bulan_list.append(f"{year}-{month:02d}")
        if month == 1:
            year -= 1
            month = 12
        else:
            month -= 1

    q = (
        select(
            SalesProfitFact.seller_sku,
            SalesProfitFact.marketplace,
            func.max(SalesProfitFact.nama_produk).label("nama_produk"),
            func.count(SalesProfitFact.bulan).label("months_with_data"),
            func.sum(SalesProfitFact.qty).label("total_qty"),
            func.sum(SalesProfitFact.net_sales).label("total_net_sales"),
            func.sum(SalesProfitFact.laba_bersih).label("total_laba_bersih"),
            func.avg(SalesProfitFact.hpp_per_unit).label("avg_hpp_per_unit"),
            (100.0 * func.sum(SalesProfitFact.laba_bersih) / func.nullif(func.sum(SalesProfitFact.net_sales), 0)).label("avg_margin_pct"),
        )
        .where(SalesProfitFact.bulan.in_(bulan_list))
        .where(SalesProfitFact.qty > 0)
        .where(SalesProfitFact.hpp_per_unit != None)  # noqa: E711
        .group_by(SalesProfitFact.seller_sku, SalesProfitFact.marketplace)
        .having(100.0 * func.sum(SalesProfitFact.laba_bersih) / func.nullif(func.sum(SalesProfitFact.net_sales), 0) >= margin_min)
    )
    if marketplace:
        q = q.where(SalesProfitFact.marketplace == marketplace)

    rows = (await db.execute(q)).all()
    if not rows:
        return []

    active_skus: set[tuple[str, str]] = set()
    active_promo_by_sku: dict[tuple[str, str], str] = {}
    if exclude_in_promo:
        active_promo_by_sku = await _active_promo_skus(db, datetime.now(timezone.utc), marketplace)
        active_skus = set(active_promo_by_sku)

    results = []
    for r in rows:
        months_with_data = int(r.months_with_data or 1)
        avg_monthly_qty  = float(r.total_qty or 0) / months_with_data
        total_ns         = float(r.total_net_sales or 0)
        total_qty        = float(r.total_qty or 1)
        avg_price        = total_ns / total_qty if total_qty > 0 else 0
        avg_laba_unit    = float(r.total_laba_bersih or 0) / total_qty if total_qty > 0 else 0
        avg_margin       = float(r.avg_margin_pct or 0)
        hpp              = float(r.avg_hpp_per_unit or 0)
        if math.isnan(hpp):
            hpp = 0.0
        if math.isnan(avg_margin):
            avg_margin = 0.0

        min_profit_floor = avg_price * 0.05
        max_disc_rp  = max(0.0, avg_laba_unit - min_profit_floor)
        max_disc_pct = round(max_disc_rp / avg_price * 100, 1) if avg_price > 0 else 0.0

        key = (r.seller_sku, r.marketplace or "")
        in_promo = key in active_skus
        if exclude_in_promo and in_promo:
            continue

        tipe    = _suggest_promo_type(avg_margin, avg_monthly_qty)
        reason  = _suggest_reason(tipe, avg_margin, avg_monthly_qty, max_disc_pct)

        score = avg_margin * (1.0 / math.sqrt(avg_monthly_qty + 1))

        results.append({
            "seller_sku":            r.seller_sku,
            "nama_produk":           r.nama_produk,
            "marketplace":           r.marketplace,
            "months_analyzed":       months_with_data,
            "avg_monthly_qty":       round(avg_monthly_qty, 1),
            "avg_net_sales_per_unit": round(avg_price, 0),
            "avg_laba_per_unit":     round(avg_laba_unit, 0),
            "hpp_per_unit":          round(hpp, 0),
            "avg_margin_pct":        round(avg_margin, 1),
            "max_safe_discount_pct": max_disc_pct,
            "in_active_promo":       in_promo,
            "active_promo_name":     active_promo_by_sku.get(key),
            "promo_type_suggestion": tipe,
            "reason":                reason,
            "_score":                score,
        })

    results.sort(key=lambda x: x["_score"], reverse=True)
    for r in results:
        del r["_score"]

    return results[:limit]

@router.get("/promo-effectiveness")
async def get_promo_effectiveness(
    promo_id: int | None = Query(None, description="Detail satu promo. Default: list all"),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await _promo_effectiveness_impl(promo_id, limit, db)
    except Exception as e:
        import traceback
        traceback.print_exc()
        from fastapi import HTTPException
        raise HTTPException(500, f"Effectiveness error: {type(e).__name__}: {str(e)[:300]}")

async def _promo_effectiveness_impl(
    promo_id: int | None,
    limit: int,
    db: AsyncSession,
):
    now = datetime.now(timezone.utc)
    baseline_window_days = 28

    q = select(Promotion).order_by(Promotion.mulai_at.desc())
    if promo_id is not None:
        q = q.where(Promotion.id == promo_id)
    else:
        q = q.where(Promotion.mulai_at <= now).limit(limit)

    promos = (await db.execute(q)).scalars().all()
    if not promos:
        return {"items": [], "total": 0}

    results: list[dict] = []
    for p in promos:
        analysis = await _analyze_promo(db, p, baseline_window_days, now)
        results.append(analysis)

    if promo_id is not None and results:
        return {"item": results[0]}

    return {"items": results, "total": len(results)}

async def _analyze_promo(
    db: AsyncSession,
    promo: Promotion,
    baseline_days: int,
    now: datetime,
) -> dict:
    target_skus: list[str] = []

    manual_rows = (await db.execute(
        select(PromotionProduct.seller_sku)
        .where(PromotionProduct.promotion_id == promo.id)
    )).scalars().all()
    target_skus.extend([s for s in manual_rows if s])

    if promo.synced_products and isinstance(promo.synced_products, list):
        synced_tt_skus = []
        for item in promo.synced_products:
            if not isinstance(item, dict):
                continue
            skus = item.get("skus") or []
            for s in skus:
                if isinstance(s, dict) and s.get("tiktok_sku_id"):
                    synced_tt_skus.append(s["tiktok_sku_id"])
            if not skus and item.get("tiktok_product_id"):
                synced_tt_skus.append(("product", item["tiktok_product_id"]))

        if synced_tt_skus:
            tt_sku_only = [s for s in synced_tt_skus if isinstance(s, str)]
            if tt_sku_only:
                resolve_rows = (await db.execute(
                    select(CleanSales.tiktok_sku_id, CleanSales.seller_sku)
                    .where(
                        CleanSales.tiktok_sku_id.in_(tt_sku_only),
                        CleanSales.seller_sku.isnot(None),
                    )
                    .distinct()
                )).all()
                target_skus.extend([r.seller_sku for r in resolve_rows])

            tt_product_only = [t[1] for t in synced_tt_skus if isinstance(t, tuple) and t[0] == "product"]
            if tt_product_only:
                resolve_rows = (await db.execute(
                    select(CleanSales.tiktok_product_id, CleanSales.seller_sku)
                    .where(
                        CleanSales.tiktok_product_id.in_(tt_product_only),
                        CleanSales.seller_sku.isnot(None),
                    )
                    .distinct()
                )).all()
                target_skus.extend([r.seller_sku for r in resolve_rows])

    target_skus = list(set(target_skus))

    base_result = {
        "promo_id":      promo.id,
        "nama":          promo.nama,
        "tipe":          promo.tipe,
        "source":        promo.source,
        "marketplace":   promo.marketplace,
        "mulai_at":      promo.mulai_at.isoformat(),
        "berakhir_at":   promo.berakhir_at.isoformat(),
        "target_skus_count": len(target_skus),
        "status":        _classify_promo_status(promo, now),
    }

    if not target_skus:
        base_result["lift"] = None
        base_result["note"] = "Tidak ada target SKU teridentifikasi"
        return base_result

    mulai = promo.mulai_at if promo.mulai_at.tzinfo else promo.mulai_at.replace(tzinfo=timezone.utc)
    berakhir = promo.berakhir_at if promo.berakhir_at.tzinfo else promo.berakhir_at.replace(tzinfo=timezone.utc)

    if min(berakhir, now) <= mulai:
        base_result["lift"] = None
        base_result["note"] = "Promo belum mulai berjalan"
        return base_result

    during_end = min(berakhir, now)
    during_days = max(1 / 24, (during_end - mulai).total_seconds() / 86400)

    def _agregat_q(awal: datetime, akhir: datetime):
        return select(
            func.coalesce(func.sum(CleanSales.quantity), 0).label("qty"),
            func.coalesce(func.sum(CleanSales.net_sales), 0).label("sales"),
            func.coalesce(func.sum(CleanSales.total_fees), 0).label("fees"),
            func.count(func.distinct(CleanSales.seller_sku)).label("sku_count"),
            func.count().label("baris"),
            func.count().filter(CleanSales.settlement_status == "lunas").label("baris_lunas"),
        ).where(
            CleanSales.seller_sku.in_(target_skus),
            CleanSales.marketplace == promo.marketplace,
            CleanSales.is_fake_order == False,  # noqa: E712
            STATUS_BUCKET != "dibatalkan",
            CleanSales.net_sales > 0,
            CleanSales.paid_time >= awal,
            CleanSales.paid_time < akhir,
        )

    d = (await db.execute(_agregat_q(mulai, during_end))).first()

    if promo.tipe == "flash_sale":
        jendela = [(mulai - timedelta(weeks=k), during_end - timedelta(weeks=k))
                   for k in range(1, FLASH_MINGGU_MUNDUR + 1)]
        sibuk = (await db.execute(
            select(Promotion.mulai_at, Promotion.berakhir_at).where(
                Promotion.id != promo.id,
                Promotion.tipe == "flash_sale",
                Promotion.marketplace == promo.marketplace,
                Promotion.mulai_at < jendela[0][1],
                Promotion.berakhir_at > jendela[-1][0],
            )
        )).all()
        bersih = [
            (a, z) for a, z in jendela
            if not any(_utc(m) < z and _utc(e) > a for m, e in sibuk)
        ][:FLASH_PEMBANDING_MAKS]
        if not bersih:
            base_result["lift"] = None
            base_result["note"] = "Tidak ada hari pembanding tanpa flash sale"
            return base_result
        rows = [(await db.execute(_agregat_q(a, z))).first() for a, z in bersih]
        b = _BarisMedian(rows)
        base_days = during_days
        base_result["pembanding"] = [a.isoformat() for a, _ in bersih]
    else:
        baseline_start = mulai - timedelta(days=baseline_days)
        b = (await db.execute(_agregat_q(baseline_start, mulai))).first()
        base_days = baseline_days

    base_qty   = float(b.qty or 0)
    base_sales = float(b.sales or 0)
    base_fees  = abs(float(b.fees or 0))
    base_skus_active = int(b.sku_count or 0)

    during_qty   = float(d.qty or 0)
    during_sales = float(d.sales or 0)
    during_fees  = abs(float(d.fees or 0))
    during_skus_active = int(d.sku_count or 0)

    def _fee_ternormalkan(fees: float, baris: int, baris_lunas: int) -> float:
        if baris_lunas <= 0 or baris <= 0:
            return fees
        return fees * (baris / baris_lunas)

    base_fees = _fee_ternormalkan(base_fees, int(b.baris or 0), int(b.baris_lunas or 0))
    during_fees = _fee_ternormalkan(during_fees, int(d.baris or 0), int(d.baris_lunas or 0))

    base_laba_proxy   = base_sales - base_fees
    during_laba_proxy = during_sales - during_fees

    base_qty_daily   = base_qty / base_days
    base_sales_daily = base_sales / base_days
    base_laba_daily  = base_laba_proxy / base_days

    during_qty_daily   = during_qty / during_days
    during_sales_daily = during_sales / during_days
    during_laba_daily  = during_laba_proxy / during_days

    def lift_pct(b_val: float, d_val: float) -> float | None:
        if b_val <= 0:
            return None
        return round((d_val - b_val) / b_val * 100, 2)

    qty_lift   = lift_pct(base_qty_daily,   during_qty_daily)
    sales_lift = lift_pct(base_sales_daily, during_sales_daily)
    laba_lift  = lift_pct(base_laba_daily,  during_laba_daily)

    net_incremental_sales = round((during_sales_daily - base_sales_daily) * during_days, 2)

    verdict = _classify_lift(sales_lift, laba_lift)

    cakupan = (int(d.baris_lunas or 0) / int(d.baris)) if d.baris else 0.0
    base_result["lift"] = {
        "qty_lift_pct":      qty_lift,
        "sales_lift_pct":    sales_lift,
        "laba_lift_pct":     laba_lift,
        "net_incremental_sales": net_incremental_sales,
        "verdict":           verdict,
        "cakupan_settle_pct": round(cakupan * 100),
        "sementara":          cakupan < 0.7,
    }
    base_result["baseline"] = {
        "qty":           round(base_qty, 0),
        "sales":         round(base_sales, 0),
        "laba":          round(base_laba_proxy, 0),
        "skus_active":   base_skus_active,
        "window_days":   base_days,
        "qty_per_day":   round(base_qty_daily, 2),
        "sales_per_day": round(base_sales_daily, 0),
    }
    base_result["during"] = {
        "qty":           round(during_qty, 0),
        "sales":         round(during_sales, 0),
        "laba":          round(during_laba_proxy, 0),
        "skus_active":   during_skus_active,
        "window_days":   during_days,
        "qty_per_day":   round(during_qty_daily, 2),
        "sales_per_day": round(during_sales_daily, 0),
    }
    return base_result

def _classify_promo_status(promo: Promotion, now: datetime) -> str:
    mulai = promo.mulai_at if promo.mulai_at.tzinfo else promo.mulai_at.replace(tzinfo=timezone.utc)
    berakhir = promo.berakhir_at if promo.berakhir_at.tzinfo else promo.berakhir_at.replace(tzinfo=timezone.utc)
    if not promo.is_active:
        return "inactive"
    if now < mulai:
        return "upcoming"
    if now < berakhir:
        return "running"
    return "ended"

def _classify_lift(sales_lift: float | None, laba_lift: float | None) -> str:
    if sales_lift is None:
        return "no_baseline"
    if sales_lift < 0 and (laba_lift or 0) < 0:
        return "harmful"
    if sales_lift < 5:
        return "no_impact"
    if sales_lift >= 5 and (laba_lift is None or laba_lift >= 0):
        return "effective"
    if sales_lift >= 30 and (laba_lift or 0) < -10:
        return "cannibalize"
    return "mixed"

@router.get("/campaign-preview")
async def get_campaign_preview(
    db                : AsyncSession = Depends(get_db),
    strategy          : str   = Query("balanced", pattern="^(aggressive|balanced|conservative)$"),
    min_margin_pct    : float = Query(10.0, ge=0, le=80),
    min_stock         : int   = Query(5, ge=0),
    platform_fee_pct  : float = Query(27.0, ge=0, le=50),
    affiliate_fee_pct : float = Query(15.0, ge=0, le=50),
    voucher_pct       : float = Query(6.0, ge=0, le=50),
    l30d_percentile   : float = Query(0.75, ge=0, le=1),
    require_l30d      : bool  = Query(True),
):
    from services.campaign_optimizer import generate_campaign_excel
    _, summary = await generate_campaign_excel(
        db, campaign_name="Preview", strategy=strategy,
        min_margin_pct=min_margin_pct, min_stock=min_stock,
        platform_fee_pct=platform_fee_pct, affiliate_fee_pct=affiliate_fee_pct,
        voucher_pct=voucher_pct, l30d_percentile=l30d_percentile,
        require_l30d=require_l30d,
    )
    return summary

@router.post("/campaign-isi-template")
async def isi_template_campaign(
    file: UploadFile = File(...),
    afiliasi_pct: float = Query(12.5, ge=0, le=50),
    naik: int = Query(10000, ge=0, le=100000),
    tanpa_naik: str = Query(TANPA_NAIK_CAMPAIGN, max_length=500),
    jenis: str = Query("voucher", pattern="^(voucher|flash)$"),
    kecualikan: str = Query("", max_length=500),
    ketat: bool = Query(False),
    db: AsyncSession = Depends(get_db),
):
    import base64
    from services.campaign_template import isi
    data = await file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "File terlalu besar (maks 10 MB)")
    try:
        hasil, hasil_semua, baris, fee = await isi(db, data, afiliasi_pct=afiliasi_pct, naik=naik,
                                              tanpa_naik=tanpa_naik.split(","), jenis=jenis,
                                              kecualikan=kecualikan.split(","), ketat=ketat)
    except Exception as e:  # noqa: BLE001 — file bukan xlsx / format tak dikenal
        raise HTTPException(422, f"Template tidak terbaca: {type(e).__name__}")
    if not baris:
        raise HTTPException(422, "Kolom 'Campaign price' dan 'SKU ID'/'Product ID' tidak ditemukan di template.")
    return {"baris": baris, "fee": fee, "file_b64": base64.b64encode(hasil).decode(),
            "file_semua_b64": base64.b64encode(hasil_semua).decode()}


@router.get("/campaign-excel")
async def download_campaign_excel(
    db                : AsyncSession = Depends(get_db),
    campaign_name     : str   = Query("Campaign Sale"),
    strategy          : str   = Query("balanced", pattern="^(aggressive|balanced|conservative)$"),
    min_margin_pct    : float = Query(10.0, ge=0, le=80),
    min_stock         : int   = Query(5, ge=0),
    platform_fee_pct  : float = Query(27.0, ge=0, le=50),
    affiliate_fee_pct : float = Query(15.0, ge=0, le=50),
    voucher_pct       : float = Query(6.0, ge=0, le=50),
    l30d_percentile   : float = Query(0.75, ge=0, le=1),
    only_eligible     : bool  = Query(True),
    require_l30d      : bool  = Query(True),
):
    from services.campaign_optimizer import generate_campaign_excel
    excel_bytes, _ = await generate_campaign_excel(
        db, campaign_name=campaign_name, strategy=strategy,
        min_margin_pct=min_margin_pct, min_stock=min_stock,
        platform_fee_pct=platform_fee_pct, affiliate_fee_pct=affiliate_fee_pct,
        voucher_pct=voucher_pct, l30d_percentile=l30d_percentile,
        only_eligible=only_eligible, require_l30d=require_l30d,
    )
    safe_name = "".join(c if c.isalnum() or c in " -_" else "_" for c in campaign_name)
    filename = f"{safe_name}_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
    return StreamingResponse(
        excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@router.get("/price-uplift")
async def get_price_uplift(
    db: AsyncSession = Depends(get_db),
    bulan: str | None = Query(None, description="Bulan acuan YYYY-MM. Default = bulan penuh terakhir"),
    marketplace: str | None = Query(None),
    target_margin_pct: float = Query(30.0, ge=0, le=90),
    voucher_pct: float = Query(6.0, ge=0, le=50, description="Cadangan voucher seller (set→net)"),
):
    from sqlalchemy import text

    periode = bulan or _prev_month_str()
    t = (target_margin_pct or 0) / 100.0
    v = max(0.0, min(0.9, (voucher_pct or 0) / 100.0))

    params: dict = {"bulan": periode}
    mp_clause = ""
    if marketplace:
        mp_clause = "AND cs.marketplace = :mp"
        params["mp"] = marketplace

    rows = (await db.execute(text(f"""
        WITH hpp AS (
            SELECT DISTINCT ON (seller_sku) seller_sku, hpp::numeric AS hpp_now
            FROM master_hpp_history ORDER BY seller_sku, berlaku_dari DESC
        )
        SELECT
            cs.seller_sku,
            MAX(cs.product_name)                       AS nama_produk,
            SUM(cs.quantity)::int                      AS qty,
            SUM(cs.net_sales)::numeric                 AS net_sales,
            SUM(ABS(LEAST(cs.total_fees,0)))::numeric  AS fees,
            h.hpp_now                                  AS hpp
        FROM clean_sales cs
        LEFT JOIN hpp h ON h.seller_sku = cs.seller_sku
        WHERE cs.bulan = :bulan
          AND cs.settlement_status = 'lunas'
          AND cs.is_fake_order = false
          AND cs.net_sales > 1000 AND cs.quantity > 0
          {mp_clause}
        GROUP BY cs.seller_sku, h.hpp_now
    """), params)).mappings().all()

    items = []
    for r in rows:
        qty   = int(r["qty"] or 0)
        net   = float(r["net_sales"] or 0)
        fees  = float(r["fees"] or 0)
        hpp   = float(r["hpp"]) if r["hpp"] is not None else None
        if qty <= 0 or net <= 0:
            continue
        avg_net   = net / qty
        current_set_est = avg_net / (1 - v) if v < 1 else avg_net
        fee_rate  = fees / net if net else 0.0
        hpp_unit  = (hpp or 0.0)
        margin_now = (net - fees - hpp_unit * qty) / net * 100 if net else 0.0

        suggested_set = None
        uplift_pct = None
        uplift_rp = None
        feasible = True
        denom = 1 - fee_rate - t
        if hpp is None or hpp <= 0:
            feasible = False
        elif denom <= 0:
            feasible = False
        else:
            net_target = hpp_unit / denom
            set_target = net_target / (1 - v) if v < 1 else net_target
            suggested_set = math.ceil(set_target / 100) * 100
            uplift_rp = suggested_set - current_set_est
            uplift_pct = (net_target - avg_net) / avg_net * 100 if avg_net else None

        items.append({
            "seller_sku":   r["seller_sku"],
            "nama_produk":  r["nama_produk"],
            "qty":          qty,
            "avg_net":      round(avg_net),
            "current_set_est": round(current_set_est),
            "hpp":          round(hpp_unit) if hpp is not None else None,
            "fee_rate_pct": round(fee_rate * 100, 1),
            "margin_now_pct": round(margin_now, 1),
            "suggested_set_price": suggested_set,
            "uplift_rp":    round(uplift_rp) if uplift_rp is not None else None,
            "uplift_pct":   round(uplift_pct, 1) if uplift_pct is not None else None,
            "feasible":     feasible,
            "no_hpp":       (hpp is None or hpp <= 0),
            "_net": net, "_fees": fees, "_avg_net": avg_net, "_cur_set": current_set_est,
        })

    g_acc: dict[tuple, dict] = {}
    for it in items:
        if it["no_hpp"]:
            continue
        key = (it["nama_produk"] or it["seller_sku"], it["hpp"])
        g = g_acc.setdefault(key, {"net": 0.0, "fees": 0.0, "hpp": it["hpp"]})
        g["net"] += it["_net"]; g["fees"] += it["_fees"]
    g_target: dict[tuple, tuple] = {}
    for key, g in g_acc.items():
        hpp_g = g["hpp"]; net_g = g["net"]; fee_rate_g = (g["fees"] / net_g) if net_g else 0.0
        denom_g = 1 - fee_rate_g - t
        if hpp_g and hpp_g > 0 and denom_g > 0:
            net_target_g = hpp_g / denom_g
            set_uniform = math.ceil((net_target_g / (1 - v) if v < 1 else net_target_g) / 100) * 100
            g_target[key] = (net_target_g, set_uniform)

    for it in items:
        key = (it["nama_produk"] or it["seller_sku"], it["hpp"])
        gt = g_target.get(key)
        if it["no_hpp"]:
            it["suggested_set_price"] = None; it["uplift_pct"] = None; it["uplift_rp"] = None
        elif gt is None:
            it["feasible"] = False
            it["suggested_set_price"] = None; it["uplift_pct"] = None; it["uplift_rp"] = None
        else:
            net_target_g, set_uniform = gt
            it["feasible"] = True
            it["suggested_set_price"] = set_uniform
            it["uplift_pct"] = round((net_target_g - it["_avg_net"]) / it["_avg_net"] * 100, 1) if it["_avg_net"] else None
            it["uplift_rp"] = round(set_uniform - it["_cur_set"])
        for k in ("_net", "_fees", "_avg_net", "_cur_set"):
            it.pop(k, None)

    items.sort(key=lambda x: x["margin_now_pct"])

    return {
        "bulan": periode,
        "target_margin_pct": target_margin_pct,
        "voucher_pct": voucher_pct,
        "total_sku": len(items),
        "perlu_naik": sum(1 for i in items if i["uplift_pct"] is not None and i["uplift_pct"] > 0),
        "items": items,
    }


@router.get("/broadcast-plan")
async def get_broadcast_plan(
    hari_data: int = Query(180, ge=30, le=365,
                           description="Rentang data penjualan utk hitung jam puncak"),
    db: AsyncSession = Depends(get_db),
):
    from services.broadcast_planner import susun_rencana
    return await susun_rencana(db, hari_data=hari_data)


@router.get("/ads-calendar")
async def get_ads_calendar(
    bulan: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"),
    budget_bulanan: int = Query(1_500_000, ge=100_000, le=100_000_000),
    hari_aktif: int = Query(8, ge=1, le=31),
    hari_data: int = Query(180, ge=30, le=365),
    marketplace: str = Query("tiktok", pattern="^(tiktok|shopee|lazada|all)$"),
    db: AsyncSession = Depends(get_db),
):
    from services.ads_calendar import susun_kalender
    return await susun_kalender(db, bulan=bulan, budget_bulanan=budget_bulanan,
                                hari_aktif=hari_aktif, hari_data=hari_data,
                                marketplace=marketplace)


@router.get("/shop-health")
async def get_shop_health(db: AsyncSession = Depends(get_db)):
    from services.shop_health import ringkas
    return await ringkas(db)
