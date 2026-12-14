import calendar
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, distinct, and_, or_

from api.report_util import bulanLabel_py
from config.database import get_db
from config.logging_config import get_logger
from models.models import (
    SalesProfitFact,
    CleanSales,
    AdsCost,
    ReturnLosses,
    Promotion,
    MasterSKU,
    MasterHPPHistory,
    OAuthToken,
    ApiSyncLog,
    TikTokStockSnapshot,
    ShopeeStockSnapshot,
    LazadaStockSnapshot,
)

_log = get_logger(__name__)

# Hasil pemindaian cakupan konten, disimpan sementara — lihat alasannya di
# detektor #11.
_KONTEN_CACHE: dict = {}

router = APIRouter(prefix="/report", tags=["report"])


def _periode_setara(now: datetime) -> tuple[datetime, datetime, datetime, datetime]:
    now = now.astimezone(timezone(timedelta(hours=7)))
    year, month = (now.year - 1, 12) if now.month == 1 else (now.year, now.month - 1)
    day = min(now.day, calendar.monthrange(year, month)[1])
    current_end = now.replace(day=day)
    previous_end = current_end.replace(year=year, month=month)
    return (current_end.replace(day=1, hour=0, minute=0, second=0, microsecond=0), current_end,
            previous_end.replace(day=1, hour=0, minute=0, second=0, microsecond=0), previous_end)


def _retur_spike(retur_now: float, retur_avg_prev: float, bulan_count: int) -> dict | None:
    if retur_now <= 100_000 or (retur_avg_prev > 0 and retur_now <= 2 * retur_avg_prev):
        return None
    title = (f"Retur naik {round(retur_now / retur_avg_prev, 1)}x dari rata-rata"
             if retur_avg_prev > 0 else "Retur naik dari rata-rata nol")
    return {"id": "retur_spike", "severity": "medium", "icon": "trending-up", "title": title,
            "subtitle": f"Bulan ini Rp {round(retur_now):,} vs rata-rata {bulan_count} bulan Rp {round(retur_avg_prev):,}".replace(",", "."),
            "action": "Lihat Retur", "link": "/analysis"}


@router.get("/marketplace-recommendations")
async def get_marketplace_recommendations(
    marketplace: str = Query(..., description="tiktok atau shopee"),
    months: int = Query(3, ge=1, le=12, description="rentang bulan untuk analisis"),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    bulan_list: list[str] = []
    year, month = now.year, now.month
    for _ in range(months):
        bulan_list.append(f"{year}-{month:02d}")
        if month == 1:
            year -= 1; month = 12
        else:
            month -= 1
    bulan_label = (
        f"{bulanLabel_py(bulan_list[-1])} – {bulanLabel_py(bulan_list[0])}"
        if len(bulan_list) > 1 else bulanLabel_py(bulan_list[0])
    )

    profit_q = (
        select(
            func.sum(SalesProfitFact.net_sales).label("net_sales"),
            func.sum(SalesProfitFact.hpp_total).label("hpp"),
            func.sum(SalesProfitFact.laba_bersih).label("laba_sku"),
            func.sum(SalesProfitFact.jumlah_order).label("orders"),
            func.count(SalesProfitFact.id).label("sku_count"),
        )
        .where(SalesProfitFact.marketplace == marketplace)
        .where(SalesProfitFact.bulan.in_(bulan_list))
    )
    p = (await db.execute(profit_q)).one()
    net_sales = float(p.net_sales or 0)
    hpp_total = float(p.hpp or 0)
    laba_sku = float(p.laba_sku or 0)
    orders = int(p.orders or 0)
    sku_count = int(p.sku_count or 0)

    status_q = (
        select(
            CleanSales.order_status,
            func.count(distinct(CleanSales.order_id)).label("n"),
        )
        .where(CleanSales.marketplace == marketplace)
        .where(CleanSales.bulan.in_(bulan_list))
        .where(CleanSales.is_fake_order == False)  # noqa: E712
        .group_by(CleanSales.order_status)
    )
    status_rows = (await db.execute(status_q)).all()
    status_mix = {r.order_status: int(r.n or 0) for r in status_rows if r.order_status}
    total_orders = sum(status_mix.values()) or 1
    cancelled_count = status_mix.get("dibatalkan", 0)
    selesai_count = status_mix.get("selesai", 0)
    cancel_rate = round(cancelled_count / total_orders * 100, 2)

    fake_q = (
        select(
            func.count(distinct(CleanSales.order_id)).label("n"),
            func.sum(CleanSales.total_fees).label("fees"),
        )
        .where(CleanSales.marketplace == marketplace)
        .where(CleanSales.bulan.in_(bulan_list))
        .where(CleanSales.is_fake_order == True)  # noqa: E712
    )
    f = (await db.execute(fake_q)).one()
    fake_orders = int(f.n or 0)
    fake_fee_cost = max(0.0, -float(f.fees or 0))
    fake_rate = round(fake_orders / total_orders * 100, 2) if total_orders else 0

    ret_q = (
        select(
            func.sum(ReturnLosses.kerugian_total).label("loss"),
            func.count(ReturnLosses.id).label("n"),
        )
        .where(ReturnLosses.marketplace == marketplace)
        .where(ReturnLosses.bulan.in_(bulan_list))
    )
    r = (await db.execute(ret_q)).one()
    retur_loss = float(r.loss or 0)
    retur_count = int(r.n or 0)
    retur_rate = round(retur_count / selesai_count * 100, 2) if selesai_count > 0 else 0

    ads_q = (
        select(func.sum(AdsCost.total_amount).label("ads"))
        .where(AdsCost.marketplace == marketplace)
        .where(AdsCost.bulan.in_(bulan_list))
    )
    ads_loss = abs(float((await db.execute(ads_q)).scalar_one() or 0))

    sku_q = (
        select(
            SalesProfitFact.seller_sku,
            func.max(SalesProfitFact.nama_produk).label("name"),
            func.sum(SalesProfitFact.qty).label("qty"),
            func.sum(SalesProfitFact.net_sales).label("ns"),
            func.sum(SalesProfitFact.laba_bersih).label("profit"),
            (100.0 * func.sum(SalesProfitFact.laba_bersih) / func.nullif(func.sum(SalesProfitFact.net_sales), 0)).label("margin_pct"),
        )
        .where(SalesProfitFact.marketplace == marketplace)
        .where(SalesProfitFact.bulan.in_(bulan_list))
        .group_by(SalesProfitFact.seller_sku)
    )
    sku_rows = (await db.execute(sku_q)).all()
    sku_list = [
        {
            "sku": s.seller_sku,
            "name": s.name,
            "qty": int(s.qty or 0),
            "net_sales": float(s.ns or 0),
            "profit": float(s.profit or 0),
            "margin_pct": float(s.margin_pct or 0),
        }
        for s in sku_rows
    ]
    top_profit = sorted(sku_list, key=lambda x: x["profit"], reverse=True)[:5]
    low_margin = sorted(
        [s for s in sku_list if s["qty"] >= 5],
        key=lambda x: x["margin_pct"],
    )[:5]
    high_volume_low_margin = [
        s for s in sku_list if s["qty"] >= 10 and s["margin_pct"] < 10
    ][:5]

    promo_q = (
        select(func.count(Promotion.id).label("n"))
        .where(
            (Promotion.marketplace == marketplace) | (Promotion.marketplace.is_(None))
        )
        .where(Promotion.is_active == True)  # noqa: E712
        .where(Promotion.berakhir_at >= datetime.now(timezone.utc))
    )
    active_promo_count = int((await db.execute(promo_q)).scalar_one() or 0)

    recommendations: list[dict] = []

    if cancel_rate >= 30:
        recommendations.append({
            "priority": "high",
            "category": "cancel",
            "title": f"Cancel rate sangat tinggi ({cancel_rate}%)",
            "action": (
                f"Dari {total_orders} order, {cancelled_count} di-cancel. "
                "Cek halaman COD Risk untuk identifikasi buyer/area dengan cancel pattern. "
                "Pertimbangkan minimum order amount untuk COD atau verifikasi nomor sebelum kirim."
            ),
            "metric": {"value": cancel_rate, "unit": "%"},
        })
    elif cancel_rate >= 15:
        recommendations.append({
            "priority": "medium",
            "category": "cancel",
            "title": f"Cancel rate cukup tinggi ({cancel_rate}%)",
            "action": "Cek pola cancel di COD Risk page, cari buyer / area dengan multiple cancel.",
            "metric": {"value": cancel_rate, "unit": "%"},
        })

    if retur_loss > 0 and laba_sku > 0:
        retur_ratio = retur_loss / laba_sku * 100
        if retur_ratio >= 30:
            recommendations.append({
                "priority": "high",
                "category": "retur",
                "title": f"Kerugian retur {retur_ratio:.0f}% dari laba SKU",
                "action": (
                    f"Total retur {retur_count} order, kerugian Rp {retur_loss:,.0f}. "
                    "Audit deskripsi produk, ukuran, foto, dan kualitas packing untuk SKU dengan retur terbanyak."
                ),
                "metric": {"value": retur_ratio, "unit": "%"},
            })
        elif retur_ratio >= 15:
            recommendations.append({
                "priority": "medium",
                "category": "retur",
                "title": f"Kerugian retur perlu monitoring ({retur_ratio:.0f}% dari laba SKU)",
                "action": "Periksa SKU dengan retur paling sering, biasanya masalah ukuran atau ekspektasi produk.",
                "metric": {"value": retur_ratio, "unit": "%"},
            })

    if fake_rate > 5:
        recommendations.append({
            "priority": "high" if fake_rate > 10 else "medium",
            "category": "fake_order",
            "title": f"Fake order rate {fake_rate}%",
            "action": (
                f"{fake_orders} fake order dari {total_orders} total, biaya komisi terbuang Rp {fake_fee_cost:,.0f}. "
                "Review fake account patterns di Master Data untuk pastikan tidak ada akun internal yang terlewat."
            ),
            "metric": {"value": fake_rate, "unit": "%"},
        })

    if ads_loss > 0 and laba_sku > 0:
        ads_ratio = ads_loss / laba_sku * 100
        if ads_ratio >= 40:
            recommendations.append({
                "priority": "high",
                "category": "ads",
                "title": f"Biaya iklan {ads_ratio:.0f}% dari laba SKU",
                "action": (
                    f"Iklan GMV Rp {ads_loss:,.0f}. Audit iklan: matikan iklan ke SKU margin tipis "
                    f"atau retur tinggi. Pertimbangkan retargeting fokus ke top profit SKU."
                ),
                "metric": {"value": ads_ratio, "unit": "%"},
            })

    if top_profit and top_profit[0]["profit"] > 0:
        names = ", ".join(f"{s['name'] or s['sku']} (Rp {s['profit']:,.0f})" for s in top_profit[:3])
        recommendations.append({
            "priority": "low",
            "category": "promote",
            "title": "Fokus marketing ke top profit SKU",
            "action": f"3 SKU profit tertinggi {bulan_label}: {names}. Pertimbangkan flash sale atau campaign khusus.",
            "metric": None,
        })

    if high_volume_low_margin:
        recommendations.append({
            "priority": "medium",
            "category": "pricing",
            "title": "Volume tinggi tapi margin tipis",
            "action": (
                f"{len(high_volume_low_margin)} SKU dengan qty >10 dan margin <10%. "
                "Kandidat kenaikan harga jual 5-10% atau audit komponen biaya (HPP, ads, komisi)."
            ),
            "metric": None,
            "skus": [
                {"sku": s["sku"], "name": s["name"], "qty": s["qty"], "margin_pct": round(s["margin_pct"], 1)}
                for s in high_volume_low_margin
            ],
        })

    if low_margin and low_margin[0]["margin_pct"] < 5:
        recommendations.append({
            "priority": "medium",
            "category": "margin",
            "title": "Beberapa SKU margin tipis (<5%)",
            "action": "Audit harga atau hentikan promosi pada SKU ini supaya tidak rugi.",
            "metric": None,
            "skus": [
                {"sku": s["sku"], "name": s["name"], "margin_pct": round(s["margin_pct"], 1)}
                for s in low_margin if s["margin_pct"] < 5
            ][:5],
        })

    if active_promo_count == 0:
        recommendations.append({
            "priority": "low",
            "category": "promo",
            "title": "Belum ada promo aktif",
            "action": "Pertimbangkan flash sale untuk SKU top profit atau campaign marketplace.",
            "metric": None,
        })

    if not recommendations:
        recommendations.append({
            "priority": "low",
            "category": "stable",
            "title": "Performa relatif stabil",
            "action": "Pertahankan monitoring rutin. Eksplorasi campaign baru untuk pertumbuhan.",
            "metric": None,
        })

    return {
        "marketplace": marketplace,
        "periode": bulan_label,
        "months_analyzed": months,
        "summary": {
            "net_sales": net_sales,
            "hpp": hpp_total,
            "laba_sku": laba_sku,
            "orders": orders,
            "sku_count": sku_count,
            "total_orders_clean_sales": total_orders,
            "cancelled_orders": cancelled_count,
            "cancel_rate_pct": cancel_rate,
            "fake_orders": fake_orders,
            "fake_fee_cost": fake_fee_cost,
            "fake_rate_pct": fake_rate,
            "retur_loss": retur_loss,
            "retur_count": retur_count,
            "retur_rate_pct": retur_rate,
            "ads_loss": ads_loss,
            "active_promo_count": active_promo_count,
        },
        "top_profit_sku": top_profit,
        "low_margin_sku": [s for s in low_margin if s["margin_pct"] < 5][:5],
        "high_volume_low_margin_sku": high_volume_low_margin,
        "recommendations": recommendations,
    }

@router.get("/anomalies")
async def get_transaction_anomalies(
    bulan: str | None = Query(None, description="Filter bulan; default 30 hari terakhir"),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await _get_transaction_anomalies_impl(bulan, db)
    except Exception as e:
        import traceback
        from fastapi import HTTPException
        traceback.print_exc()
        raise HTTPException(500, f"Anomalies error: {type(e).__name__}: {str(e)[:300]}")

async def _get_transaction_anomalies_impl(
    bulan: str | None,
    db: AsyncSession,
):
    now = datetime.now(timezone.utc)

    if bulan:
        ws = bulan
        bulan_filter = CleanSales.bulan == bulan
    else:
        cutoff = now - timedelta(days=30)
        ws = cutoff.date().isoformat()
        bulan_filter = CleanSales.paid_time >= cutoff

    base_filter = and_(
        bulan_filter,
        CleanSales.is_fake_order == False,  # noqa: E712
        CleanSales.order_status.in_(["Selesai", "selesai", "Completed", "completed"]),
        CleanSales.seller_sku.isnot(None),
        CleanSales.net_sales > 0,
        CleanSales.quantity > 0,
    )

    cutoff_90 = now - timedelta(days=90)

    all_rows = (await db.execute(
        select(
            CleanSales.seller_sku,
            CleanSales.quantity,
            CleanSales.net_sales,
        )
        .where(
            CleanSales.paid_time >= cutoff_90,
            CleanSales.is_fake_order == False,  # noqa: E712
            CleanSales.order_status.in_(["Selesai", "selesai", "Completed", "completed"]),
            CleanSales.seller_sku.isnot(None),
            CleanSales.net_sales > 0,
            CleanSales.quantity > 0,
        )
    )).all()

    from collections import defaultdict
    sku_prices: dict[str, list[float]] = defaultdict(list)
    for r in all_rows:
        unit = float(r.net_sales or 0) / max(1, int(r.quantity or 1))
        sku_prices[r.seller_sku].append(unit)

    def median(arr: list[float]) -> float:
        if not arr:
            return 0
        s = sorted(arr)
        n = len(s)
        return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2

    sku_median = {sku: median(prices) for sku, prices in sku_prices.items() if len(prices) >= 3}

    # Flag transaksi di window utama dgn unit_price > 3x atau < 0.3x median
    # Skip SKU dgn sample < 3 (median tidak reliable)
    price_outliers = []
    in_window_rows = (await db.execute(
        select(
            CleanSales.order_id,
            CleanSales.order_item_key,
            CleanSales.seller_sku,
            CleanSales.product_name,
            CleanSales.quantity,
            CleanSales.net_sales,
            CleanSales.paid_time,
            CleanSales.marketplace,
            CleanSales.buyer_username,
        )
        .where(base_filter)
    )).all()

    for r in in_window_rows:
        unit = float(r.net_sales or 0) / max(1, int(r.quantity or 1))
        med = sku_median.get(r.seller_sku)
        if not med:
            continue
        ratio = unit / med if med > 0 else 0
        if ratio >= 3.0 or ratio <= 0.33:
            price_outliers.append({
                "order_id":     r.order_id,
                "order_item_key": r.order_item_key,
                "seller_sku":   r.seller_sku,
                "product_name": r.product_name,
                "marketplace":  r.marketplace,
                "buyer_username": r.buyer_username,
                "quantity":     r.quantity,
                "unit_price":   round(unit, 0),
                "median_price": round(med, 0),
                "ratio":        round(ratio, 2),
                "paid_time":    r.paid_time.isoformat() if r.paid_time else None,
                "severity":     "high" if ratio >= 5 or ratio <= 0.2 else "medium",
            })

    price_outliers.sort(key=lambda x: (
        0 if x["severity"] == "high" else 1,
        -abs(x["ratio"] - 1),
    ))
    price_outliers = price_outliers[:50]

    burst_q = (
        select(
            CleanSales.buyer_username,
            func.count(distinct(CleanSales.order_id)).label("order_count"),
            func.min(CleanSales.paid_time).label("first_paid"),
            func.max(CleanSales.paid_time).label("last_paid"),
        )
        .where(
            base_filter,
            CleanSales.buyer_username.isnot(None),
        )
        .group_by(CleanSales.buyer_username)
        .having(func.count(distinct(CleanSales.order_id)) >= 4)
    )
    burst_rows = (await db.execute(burst_q)).all()

    buyer_bursts = []
    for r in burst_rows:
        if not r.first_paid or not r.last_paid:
            continue
        delta = (r.last_paid - r.first_paid).total_seconds() / 3600
        if delta <= 24:
            buyer_bursts.append({
                "buyer_username": r.buyer_username,
                "order_count":    int(r.order_count),
                "first_paid":     r.first_paid.isoformat(),
                "last_paid":      r.last_paid.isoformat(),
                "duration_hours": round(delta, 1),
                "severity":       "high" if r.order_count >= 8 else "medium",
            })
    buyer_bursts.sort(key=lambda x: -x["order_count"])
    buyer_bursts = buyer_bursts[:30]

    neg_rows = (await db.execute(
        select(
            CleanSales.order_id,
            CleanSales.order_item_key,
            CleanSales.seller_sku,
            CleanSales.product_name,
            CleanSales.quantity,
            CleanSales.net_sales,
            CleanSales.paid_time,
            CleanSales.marketplace,
        )
        .where(
            bulan_filter,
            CleanSales.is_fake_order == False,  # noqa: E712
            CleanSales.net_sales < 0,
        )
        .order_by(CleanSales.net_sales.asc())
        .limit(30)
    )).all()
    negative_sales = [
        {
            "order_id":     r.order_id,
            "order_item_key": r.order_item_key,
            "seller_sku":   r.seller_sku,
            "product_name": r.product_name,
            "marketplace":  r.marketplace,
            "quantity":     r.quantity,
            "net_sales":    float(r.net_sales),
            "paid_time":    r.paid_time.isoformat() if r.paid_time else None,
            "severity":     "high",
        }
        for r in neg_rows
    ]

    return {
        "window_start":   ws,
        "total":          len(price_outliers) + len(buyer_bursts) + len(negative_sales),
        "price_outliers": price_outliers,
        "buyer_bursts":   buyer_bursts,
        "negative_sales": negative_sales,
    }

# Lazada belum punya jalur buat promo lewat API — usulannya hanya harga.
PROMO_BISA = ("tiktok", "shopee")


@router.get("/action-proposals")
async def get_action_proposals(db: AsyncSession = Depends(get_db)):
    proposals: list[dict] = []
    now = datetime.now(timezone.utc)

    curr_start, curr_end, prev_start, prev_end = _periode_setara(now)
    bulan_now = curr_start.strftime("%Y-%m")

    async def _usulan(mp: str) -> tuple[list[dict], dict]:
        proposals: list[dict] = []
        curr_rows = (await db.execute(
            select(
                SalesProfitFact.seller_sku,
                SalesProfitFact.marketplace,
                SalesProfitFact.nama_produk,
                SalesProfitFact.qty,
                SalesProfitFact.net_sales,
                SalesProfitFact.laba_bersih,
                SalesProfitFact.margin_pct,
                SalesProfitFact.hpp_per_unit,
            )
            .where(
                SalesProfitFact.bulan == bulan_now,
                SalesProfitFact.marketplace == mp,
                SalesProfitFact.qty > 0,
            )
        )).all()

        curr_by_sku: dict[str, dict] = {
            r.seller_sku: {
                "nama_produk": r.nama_produk,
                "qty":         int(r.qty or 0),
                "net_sales":   float(r.net_sales or 0),
                "laba_bersih": float(r.laba_bersih or 0),
                "margin_pct":  float(r.margin_pct or 0),
                "hpp_per_unit": float(r.hpp_per_unit or 0),
                "unit_price":  float(r.net_sales or 0) / max(1, int(r.qty or 1)),
            }
            for r in curr_rows
        }

        from services.status_pesanan import STATUS_BUCKET
        waktu = func.coalesce(CleanSales.paid_time, CleanSales.created_at)
        prev_rows = (await db.execute(
            select(
                CleanSales.seller_sku,
                func.sum(CleanSales.quantity).filter(and_(waktu >= prev_start, waktu < prev_end)).label("prev_qty"),
                func.sum(CleanSales.quantity).filter(and_(waktu >= curr_start, waktu < curr_end)).label("curr_qty"),
            )
            .where(
                CleanSales.marketplace == mp,
                CleanSales.is_fake_order.is_not(True),
                STATUS_BUCKET != "dibatalkan",
                or_(and_(waktu >= prev_start, waktu < prev_end), and_(waktu >= curr_start, waktu < curr_end)),
            )
            .group_by(CleanSales.seller_sku)
        )).all()

        prev_by_sku: dict[str, dict] = {
            r.seller_sku: {
                "qty": int(r.prev_qty or 0),
                "curr_qty": int(r.curr_qty or 0),
            }
            for r in prev_rows
        }

        from api.report_promo import _active_promo_skus
        active_promo_skus = {sku for (sku, _mp) in await _active_promo_skus(db, now, mp)}

        low_margin: list[dict] = []
        for sku, c in curr_by_sku.items():
            if c["margin_pct"] < 5 and c["qty"] >= 3 and c["unit_price"] > 0:
                new_price = round(c["unit_price"] * 1.1, 0)
                low_margin.append({
                    "seller_sku":   sku,
                    "nama_produk":  c["nama_produk"],
                    "current_price": round(c["unit_price"], 0),
                    "suggested_price": new_price,
                    "current_margin": round(c["margin_pct"], 1),
                    "qty":           c["qty"],
                })

        if low_margin:
            low_margin.sort(key=lambda x: x["qty"], reverse=True)
            proposals.append({
                "id":         "low_margin_price_increase",
                "severity":   "high" if any(s["current_margin"] < 0 for s in low_margin) else "medium",
                "type":       "price_increase",
                "title":      f"{len(low_margin)} SKU margin <5%, naikkan harga 10%",
                "rationale":  f"Bulan ini {len(low_margin)} SKU jual rugi atau margin sangat tipis. "
                              f"Kenaikan harga 10% akan kembalikan margin ke level sehat tanpa risk kehilangan banyak buyer.",
                "target_skus": [s["seller_sku"] for s in low_margin[:10]],
                "suggested_action": {
                    "kind":    "price_update",
                    "changes": [
                        {"seller_sku": s["seller_sku"], "new_price": s["suggested_price"]}
                        for s in low_margin[:10]
                    ],
                },
                "preview_table": low_margin[:10],
            })

        stagnant: list[dict] = []
        for sku, c in curr_by_sku.items():
            if sku in active_promo_skus:
                continue
            p = prev_by_sku.get(sku)
            if not p or p["qty"] < 5:
                continue   # baseline terlalu kecil — bukan stagnant, mungkin SKU baru/intermiten
            drop_pct = (p["qty"] - p["curr_qty"]) / p["qty"] * 100
            if drop_pct >= 60 and c["margin_pct"] >= 15:
                stagnant.append({
                    "seller_sku":   sku,
                    "nama_produk":  c["nama_produk"],
                    "prev_qty":     p["qty"],
                    "curr_qty":     p["curr_qty"],
                    "drop_pct":     round(drop_pct, 1),
                    "current_margin": round(c["margin_pct"], 1),
                })

        if stagnant and mp in PROMO_BISA:
            stagnant.sort(key=lambda x: x["drop_pct"], reverse=True)
            target = stagnant[:20]
            proposals.append({
                "id":         "sales_stagnant_promo",
                "severity":   "medium",
                "type":       "promo_create",
                "title":      f"{len(target)} SKU sales drop >60%, buat promo 15% 7 hari",
                "rationale":  "SKU ini punya history penjualan stabil bulan lalu tapi turun drastis bulan ini. "
                              "Diskon 15% perlu diperiksa terhadap HPP dan biaya sebelum diterapkan.",
                "target_skus": [s["seller_sku"] for s in target],
                "suggested_action": {
                    "kind":         "promo_create",
                    "discount_pct": 15,
                    "duration_days": 7,
                    "nama_prefix":  "Boost Promo",
                },
                "preview_table": target,
            })

        high_margin_no_promo: list[dict] = []
        for sku, c in curr_by_sku.items():
            if sku in active_promo_skus:
                continue
            if c["margin_pct"] >= 40 and c["qty"] >= 2:
                high_margin_no_promo.append({
                    "seller_sku":   sku,
                    "nama_produk":  c["nama_produk"],
                    "qty":          c["qty"],
                    "current_margin": round(c["margin_pct"], 1),
                    "laba_per_unit": round(c["laba_bersih"] / max(1, c["qty"]), 0),
                })

        if high_margin_no_promo and mp in PROMO_BISA:
            high_margin_no_promo.sort(key=lambda x: x["current_margin"], reverse=True)
            target = high_margin_no_promo[:20]
            proposals.append({
                "id":         "high_margin_promo_opportunity",
                "severity":   "low",
                "type":       "promo_create",
                "title":      f"{len(target)} SKU margin >40% tanpa promo, opportunity",
                "rationale":  "SKU dengan margin sangat tinggi punya headroom besar untuk diskon. "
                              "Promo 15% 7 hari perlu diperiksa terhadap HPP dan biaya marketplace.",
                "target_skus": [s["seller_sku"] for s in target],
                "suggested_action": {
                    "kind":         "promo_create",
                    "discount_pct": 15,
                    "duration_days": 7,
                    "nama_prefix":  "Highlight",
                },
                "preview_table": target,
            })

        sku_to_tt_sku_map: dict[str, str] = {}
        if curr_by_sku and mp == "tiktok":
            tt_rows = (await db.execute(
                select(CleanSales.seller_sku, CleanSales.tiktok_sku_id)
                .where(
                    CleanSales.seller_sku.in_(list(curr_by_sku.keys())),
                    CleanSales.tiktok_sku_id.isnot(None),
                    CleanSales.marketplace == "tiktok",
                )
                .order_by(CleanSales.paid_time.desc().nullslast())
            )).all()
            for r in tt_rows:
                if r.seller_sku not in sku_to_tt_sku_map and r.tiktok_sku_id:
                    sku_to_tt_sku_map[r.seller_sku] = r.tiktok_sku_id

        stock_by_tt_sku: dict[str, dict] = {}
        if sku_to_tt_sku_map:
            tt_sku_ids = list(sku_to_tt_sku_map.values())
            stock_rows = (await db.execute(
                select(
                    TikTokStockSnapshot.tiktok_sku_id,
                    TikTokStockSnapshot.stock_available,
                    TikTokStockSnapshot.fetched_at,
                )
                .where(TikTokStockSnapshot.tiktok_sku_id.in_(tt_sku_ids))
            )).all()
            for r in stock_rows:
                stock_by_tt_sku[r.tiktok_sku_id] = {
                    "stock": int(r.stock_available or 0),
                    "fetched_at": r.fetched_at,
                }

        # Shopee/Lazada: snapshot dicari lewat seller_sku (kunci = seller_sku itu sendiri).
        if curr_by_sku and mp in ("shopee", "lazada"):
            Snap = ShopeeStockSnapshot if mp == "shopee" else LazadaStockSnapshot
            for r in (await db.execute(
                select(Snap.seller_sku, func.sum(Snap.stock_available).label("stok"),
                       func.max(Snap.fetched_at).label("fetched_at"))
                .where(Snap.seller_sku.in_(list(curr_by_sku.keys())))
                .group_by(Snap.seller_sku)
            )).all():
                sku_to_tt_sku_map[r.seller_sku] = r.seller_sku
                stock_by_tt_sku[r.seller_sku] = {"stock": int(r.stok or 0), "fetched_at": r.fetched_at}

        high_stock_slow: list[dict] = []
        for sku, c in curr_by_sku.items():
            if sku in active_promo_skus:
                continue
            tt_sku = sku_to_tt_sku_map.get(sku)
            if not tt_sku:
                continue
            stock_info = stock_by_tt_sku.get(tt_sku)
            if not stock_info:
                continue
            stock = stock_info["stock"]
            if stock >= 30 and c["qty"] < 5 and c["margin_pct"] >= 20:
                high_stock_slow.append({
                    "seller_sku":     sku,
                    "nama_produk":    c["nama_produk"],
                    "stock":          stock,
                    "qty_this_month": c["qty"],
                    "current_margin": round(c["margin_pct"], 1),
                    "estimated_months_to_clear": round(stock / max(1, c["qty"]), 1),
                })

        if high_stock_slow and mp in PROMO_BISA:
            high_stock_slow.sort(key=lambda x: x["estimated_months_to_clear"], reverse=True)
            target = high_stock_slow[:20]
            proposals.append({
                "id":         "high_stock_slow_movement",
                "severity":   "medium",
                "type":       "promo_create",
                "title":      f"{len(target)} SKU stock tinggi + sales lambat, promo besar 25%",
                "rationale":  f"SKU ini punya stock ≥30 unit tapi sales <5/bulan. Tanpa promo, butuh "
                              f"{target[0]['estimated_months_to_clear']:.0f}+ bulan untuk clear. "
                              f"Diskon 25% selama 14 hari perlu diperiksa terhadap titik impas sebelum diterapkan.",
                "target_skus": [s["seller_sku"] for s in target],
                "suggested_action": {
                    "kind":         "promo_create",
                    "discount_pct": 25,
                    "duration_days": 14,
                    "nama_prefix":  "Stock Clearance",
                },
                "preview_table": target,
            })

        for p in proposals:
            p["marketplace"] = mp
            p["id"] = f"{p['id']}_{mp}" if mp != "tiktok" else p["id"]
        return proposals, stock_by_tt_sku

    stock_by_tt_sku: dict[str, dict] = {}
    for mp in ("tiktok", "shopee", "lazada"):
        usul, stok = await _usulan(mp)
        proposals += usul
        if mp == "tiktok":
            stock_by_tt_sku = stok

    severity_order = {"high": 0, "medium": 1, "low": 2}
    proposals.sort(key=lambda p: severity_order.get(p["severity"], 99))

    stock_meta = None
    if stock_by_tt_sku:
        last_fetched = max((v["fetched_at"] for v in stock_by_tt_sku.values()), default=None)
        if last_fetched:
            stock_meta = {
                "last_fetched": last_fetched.isoformat(),
                "skus_with_stock": len(stock_by_tt_sku),
            }

    return {
        "bulan":      bulan_now,
        "total":      len(proposals),
        "proposals":  proposals,
        "stock_meta": stock_meta,
    }

@router.get("/action-items")
async def get_action_items(db: AsyncSession = Depends(get_db)):
    now = datetime.now(timezone.utc)
    items: list[dict] = []

    bulans_3m = []
    for i in range(3):
        y = now.year
        m = now.month - i
        while m <= 0:
            m += 12
            y -= 1
        bulans_3m.append(f"{y:04d}-{m:02d}")

    sku_with_sales = set(
        (await db.execute(
            select(CleanSales.seller_sku.distinct())
            .where(
                CleanSales.bulan.in_(bulans_3m),
                CleanSales.is_fake_order == False,  # noqa: E712
                CleanSales.net_sales > 0,
                CleanSales.seller_sku.isnot(None),
            )
        )).scalars().all()
    )

    if sku_with_sales:
        sku_with_hpp = set(
            (await db.execute(
                select(MasterHPPHistory.seller_sku.distinct())
                .where(MasterHPPHistory.seller_sku.in_(list(sku_with_sales)))
            )).scalars().all()
        )
        # Alias-aware: SKU yg punya alias → canonical yg ada HPP juga dianggap tercover
        # (konsisten dgn get_hpp_bulk). Tanpa ini, SKU ber-alias salah ke-flag "tanpa HPP".
        from models.models import SKUAlias
        alias_pairs = (await db.execute(
            select(SKUAlias.alias_sku, SKUAlias.canonical_sku)
            .where(SKUAlias.alias_sku.in_(list(sku_with_sales)))
        )).all()
        if alias_pairs:
            canon = {c for _, c in alias_pairs}
            canon_with_hpp = set(
                (await db.execute(
                    select(MasterHPPHistory.seller_sku.distinct())
                    .where(MasterHPPHistory.seller_sku.in_(list(canon)))
                )).scalars().all()
            )
            for alias_sku, canonical_sku in alias_pairs:
                if canonical_sku in canon_with_hpp:
                    sku_with_hpp.add(alias_sku)
        gap_skus = sku_with_sales - sku_with_hpp
        hpp_gap_count = len(gap_skus)
        if hpp_gap_count > 0:
            det = (await db.execute(
                select(
                    CleanSales.seller_sku,
                    func.max(CleanSales.product_name).label("nama"),
                    func.sum(CleanSales.quantity).label("qty"),
                    func.string_agg(func.distinct(CleanSales.marketplace), ",").label("mp"),
                ).where(
                    CleanSales.seller_sku.in_(list(gap_skus)),
                    CleanSales.bulan.in_(bulans_3m),
                    CleanSales.net_sales > 0,
                ).group_by(CleanSales.seller_sku)
                .order_by(func.sum(CleanSales.quantity).desc())
            )).all()
            items.append({
                "id":       "hpp_gap",
                "severity": "high",
                "icon":     "alert-triangle",
                "title":    f"{hpp_gap_count} SKU tanpa HPP",
                "subtitle": "Profit calculation tidak akurat, SKU paling laku di atas",
                "action":   "Tambah HPP",
                "link":     "/master?tab=hpp",
                "details":  [{"seller_sku": r.seller_sku, "product_name": r.nama,
                              "qty": int(r.qty or 0), "marketplace": r.mp} for r in det],
            })

    new_sku_count = 0
    if sku_with_sales:
        sku_in_master = set(
            (await db.execute(
                select(MasterSKU.seller_sku).where(MasterSKU.seller_sku.in_(list(sku_with_sales)))
            )).scalars().all()
        )
        new_sku_count = len(sku_with_sales - sku_in_master)
        if new_sku_count > 0:
            items.append({
                "id":       "new_sku",
                "severity": "medium",
                "icon":     "package-plus",
                "title":    f"{new_sku_count} SKU belum di Master",
                "subtitle": "Daftarkan di Master SKU atau buat alias",
                "action":   "Lihat Master SKU",
                "link":     "/master?tab=sku",
            })

    promo_rows = (await db.execute(
        select(Promotion).where(
            Promotion.is_active == True,  # noqa: E712
            Promotion.tipe != "flash_sale",   # flash sale dikelola otomasi
            Promotion.berakhir_at > now,
            Promotion.berakhir_at < now + timedelta(days=7),
        )
    )).scalars().all()
    if promo_rows:
        items.append({
            "id":       "promo_expiring",
            "severity": "medium",
            "icon":     "clock",
            "title":    f"{len(promo_rows)} promo berakhir < 7 hari",
            "subtitle": ", ".join(p.nama[:30] for p in promo_rows[:2]) + ("..." if len(promo_rows) > 2 else ""),
            "action":   "Lihat Promo",
            "link":     "/promo",
        })

    sync_subq = (
        select(
            ApiSyncLog.marketplace,
            ApiSyncLog.shop_id,
            func.max(ApiSyncLog.id).label("last_id"),
        )
        .group_by(ApiSyncLog.marketplace, ApiSyncLog.shop_id)
        .subquery()
    )
    error_syncs = (await db.execute(
        select(ApiSyncLog).join(
            sync_subq,
            and_(
                ApiSyncLog.id == sync_subq.c.last_id,
                ApiSyncLog.status == "error",
            )
        )
    )).scalars().all()
    if error_syncs:
        items.append({
            "id":       "sync_error",
            "severity": "high",
            "icon":     "x-circle",
            "title":    f"{len(error_syncs)} sync terakhir gagal",
            "subtitle": ", ".join(s.marketplace for s in error_syncs),
            "action":   "Lihat History",
            "link":     "/connections",
        })

    expiring_tokens = (await db.execute(
        select(OAuthToken).where(
            OAuthToken.is_active == True,  # noqa: E712
            OAuthToken.expires_at < now + timedelta(days=7),
            OAuthToken.refresh_expires_at < now + timedelta(days=14),
        )
    )).scalars().all()
    if expiring_tokens:
        items.append({
            "id":       "token_expiring",
            "severity": "high",
            "icon":     "key",
            "title":    f"{len(expiring_tokens)} token mendekati expiry",
            "subtitle": "Auto-refresh aktif, tapi re-auth manual disarankan kalau refresh juga dekat expiry",
            "action":   "Lihat Koneksi API",
            "link":     "/connections",
        })

    bulan_now = bulans_3m[0]
    bulan_prev_3 = bulans_3m[1:]

    retur_now = (await db.execute(
        select(func.coalesce(func.sum(ReturnLosses.kerugian_total), 0))
        .where(ReturnLosses.bulan == bulan_now)
    )).scalar()
    retur_now = float(retur_now or 0)

    retur_avg_prev = (await db.execute(
        select(func.coalesce(func.sum(ReturnLosses.kerugian_total), 0) / len(bulan_prev_3))
        .where(ReturnLosses.bulan.in_(bulan_prev_3))
    )).scalar()
    retur_avg_prev = float(retur_avg_prev or 0)

    spike = _retur_spike(retur_now, retur_avg_prev, len(bulan_prev_3))
    if spike:
        items.append(spike)

    # 7. Risiko stockout — SKU laku cepat (≥ 5 unit / 30 hari) yang STOK
    #    EFEKTIF-nya < 5 (services/stok_efektif.py): tersedia gudang bila SKU
    #    sudah dihitung, selain itu kanal aktif terbesar — TikTok, Shopee, Lazada.
    #
    #    Dulu yang dibaca hanya snapshot TikTok, status apa pun: Freesia Dress
    #    Merah dilaporkan "stockout, restock segera" karena TikTok 0, padahal
    #    Lazada memajang 65 dan gudang menghitung 60. SKU seperti itu kini
    #    masuk item #10 (timpang) — yang perlu dibereskan kanalnya, bukan
    #    pembelian barang.
    stok_ef: dict = {}
    label_kanal: dict = {}
    try:
        from services.stok_efektif import kecepatan, muat as muat_stok, pre_order
        stok_ef, label_kanal = await muat_stok(db)
        laju = await kecepatan(db, 30)
        po = await pre_order(db, 30)
        # Produk pre-order dibuat setelah dipesan — stok listing kecil bukan risiko stockout.
        _po = {k for k, v in po.items() if v["qty"] and v["po"] / v["qty"] >= 0.5}
        risiko = sorted(
            ((s, laju[s.sku]) for s in stok_ef.values()
             if s.stok is not None and s.stok < 5 and laju.get(s.sku, 0) >= 5 and s.sku not in _po),
            key=lambda x: -x[1])

        def _stock_detail(lst):
            return [{"seller_sku": s.tampil, "product_name": s.nama, "stock": s.stok,
                     "velocity": round(v), "sumber": s.sumber} for s, v in lst]

        stockout = [x for x in risiko if x[0].stok == 0]
        low = [x for x in risiko if x[0].stok > 0]
        if stockout:
            det = _stock_detail(stockout)
            top = det[0]
            items.append({
                "id":       "stock_out",
                "severity": "high",
                "icon":     "x-octagon",
                "title":    f"{len(stockout)} SKU stockout (laku cepat)",
                "subtitle": (f"Stok {'gudang' if top['sumber'] == 'gudang' else 'semua kanal'} 0 "
                             f"padahal laku {top['velocity']}/bln, restock segera: "
                             f"{top['product_name'] or top['seller_sku']}"),
                "action":   "Lihat Stok & Restock",
                "link":     "/stok",
                "details":  det,
            })
        if low:
            items.append({
                "id":       "stock_low_risk",
                "severity": "medium",
                "icon":     "trending-down",
                "title":    f"{len(low)} SKU stok menipis + laku cepat",
                "subtitle": "Sisa < 5 & laku ≥ 5/bln → habis < 2 minggu. Restock (bukan produk lama slow-mover).",
                "action":   "Lihat Stok & Restock",
                "link":     "/stok",
                "details":  _stock_detail(low),
            })
    except Exception as e:
        await db.rollback()
        _log.warning("Cek risiko stockout gagal: %s", e)

    stock_meta = (await db.execute(
        select(func.max(TikTokStockSnapshot.fetched_at))
    )).scalar()
    if stock_meta:
        hours_old = (now - stock_meta).total_seconds() / 3600
        if hours_old > 24:
            items.append({
                "id":       "stale_inventory",
                "severity": "medium",
                "icon":     "clock",
                "title":    f"Data stock {int(hours_old)}h lalu",
                "subtitle": "Scheduler inventory refresh mungkin gagal, trigger manual sync.",
                "action":   "Sync sekarang",
                "link":     "/connections",
            })
    elif sku_with_sales:
        items.append({
            "id":       "no_inventory",
            "severity": "low",
            "icon":     "database",
            "title":    "Data stock belum di-sync",
            "subtitle": "Stock-aware proposal tidak akan akurat. Sync inventory satu kali.",
            "action":   "Sync inventory",
            "link":     "/connections",
        })

    # ── 9. JUAL DI BAWAH MODAL ────────────────────────────────────────────
    # Ditambahkan 12 Okt 2026. Flamboyan dijual Rp53.851 melawan HPP Rp90.000
    # selama berhari-hari dan baru ketahuan karena user bertanya soal Smart
    # Growth — sistem tidak pernah menyebutnya. Ini kerugian berjalan, bukan
    # sekadar margin tipis, jadi severity-nya selalu high.
    #
    # Harga yang dibandingkan adalah harga EFEKTIF (listing dikurangi promo
    # yang sedang jalan, termasuk SmartAuto milik TikTok), bukan harga listing
    # — perbedaannya bisa 80% dan memakai harga listing membuat produk rugi
    # terlihat sehat.
    try:
        from services.harga_efektif import harga_efektif_map
        from services.hpp_lookup import get_hpp_bulk
        today_ = datetime.now(timezone.utc).date()
        rugi = []
        _NAMA_MP = {"tiktok": "TikTok", "shopee": "Shopee", "lazada": "Lazada"}
        for mp in ("tiktok", "shopee", "lazada"):
            efektif = await harga_efektif_map(db, mp)
            if not efektif:
                continue
            hpp_ef = await get_hpp_bulk(db, [(sku, today_) for sku in efektif], marketplace=mp)
            for sku, harga in efektif.items():
                hpp_v = hpp_ef.get((sku, today_))
                if hpp_v and float(harga) < float(hpp_v):
                    rugi.append((sku, float(harga), float(hpp_v), mp))
        if rugi:
                rugi.sort(key=lambda x: x[1] - x[2])
                terparah = rugi[0]
                per_mp = " · ".join(f"{_NAMA_MP[m]} {sum(r[3] == m for r in rugi)}"
                                    for m in _NAMA_MP if any(r[3] == m for r in rugi))
                items.append({
                    "id":       "harga_di_bawah_modal",
                    "severity": "high",
                    "icon":     "alert-triangle",
                    "title":    f"{len(rugi)} SKU dijual DI BAWAH MODAL ({per_mp})",
                    "subtitle": (f"Terparah {terparah[0]} di {_NAMA_MP[terparah[3]]}: jual Rp{terparah[1]:,.0f} "
                                 f"vs HPP Rp{terparah[2]:,.0f} "
                                 f"(rugi Rp{terparah[2]-terparah[1]:,.0f}/unit)"),
                    "action":   "Lihat Analisis Harga",
                    "link":     "/analisis-harga",
                })
    except Exception as e:
        _log.warning("Cek harga di bawah modal gagal: %s", e)

    # ── 10. STOK TIMPANG ANTAR KANAL ──────────────────────────────────────
    # Barangnya ADA (stok efektif > 0) tapi ≥ 1 kanal aktif memajang 0: kanal
    # itu tidak bisa menjualnya. Sebelum 12 Okt 2026 kondisi ini dilabeli
    # "stockout" dan tenggelam — user menemukannya manual lewat Melati
    # (TikTok 0, Shopee 16+11).
    #
    # Dihitung dari stok efektif yang sama dengan item #7: Lazada dan toko
    # kedua ikut, SKU beralias dipasangkan, dan stok kanal = total TERMASUK
    # yang terkunci promo — SKU yang seluruh stoknya sedang di flash sale
    # tidak dilaporkan (itu disengaja, bukan timpang).
    try:
        from services.stok_efektif import kanal_kosong
        timpang = sorted(((s, kosong) for s in stok_ef.values() if (kosong := kanal_kosong(s))),
                         key=lambda x: -x[0].stok)
        if timpang:
            unit = sum(s.stok for s, _ in timpang)
            top, kosong = timpang[0]
            # Saran mengikuti siapa yang mengurus stok kanal saat ini.
            from services.stok_kirim import alasan_mati
            if alasan_mati() is None:
                saran, aksi, link = "Kirim stok dari Stok Gudang.", "Buka Stok Gudang", "/stok-gudang"
            else:
                saran, aksi, link = "Picu sinkronisasi stok di BigSeller.", "Lihat Stok & Restock", "/stok"
            items.append({
                "id":       "stok_timpang",
                "severity": "high" if unit >= 50 else "medium",
                "icon":     "git-compare",
                "title":    f"{len(timpang)} SKU tak bisa dijual di sebagian kanal ({unit} unit)",
                "subtitle": (f"Terbesar {top.tampil}: {top.stok} unit tidak terlihat di "
                             f"{', '.join(label_kanal.get(kk, kk) for kk in kosong)}. {saran}"),
                "action":   aksi,
                "link":     link,
                "details":  [{"seller_sku": s.tampil, "product_name": s.nama, "stock": s.stok,
                              "sumber": s.sumber,
                              "catatan": "kosong di " + ", ".join(label_kanal.get(kk, kk) for kk in ks)}
                             for s, ks in timpang[:50]],
            })
    except Exception as e:
        _log.warning("Cek stok timpang gagal: %s", e)

    # ── 11. PRODUK TAK PERNAH DIPROMOSIKAN ────────────────────────────────
    # Stok menumpuk DAN tidak ada satu pun video yang memuatnya. Di laporan
    # penjualan ini terlihat sama persis dengan "sudah dipromosikan tapi tidak
    # laku" — sama-sama nol — padahal obatnya berlawanan: yang satu butuh
    # konten, yang satu butuh perbaikan harga/foto.
    #
    # Contoh yang memicu penambahan ini: Aster, CTR 0,2169 (tujuh kali median
    # toko) dengan stok 100 dan NOL video. Minatnya tertinggi di katalog, tapi
    # tak ada yang mengarahkan orang ke sana.
    #
    # Hasilnya DISIMPAN SEMENTARA: pemindaian menelan belasan panggilan API
    # untuk 1.273 video, sementara fungsi ini dipanggil tiap 3 jam DAN tiap
    # dashboard dibuka. Data analytics sendiri hanya diperbarui harian, jadi
    # menghitung ulang lebih sering dari itu hanya membakar kuota.
    try:
        global _KONTEN_CACHE
        sekarang = datetime.now(timezone.utc)
        segar = (_KONTEN_CACHE.get("ts") and
                 (sekarang - _KONTEN_CACHE["ts"]).total_seconds() < 12 * 3600)
        if not segar:
            from services.tiktok_analytics import cakupan_konten
            hasil = await cakupan_konten(db, hari=30)
            _KONTEN_CACHE = {"ts": sekarang, "data": hasil}
        hasil = _KONTEN_CACHE.get("data") or {}
        if hasil.get("status") == "ok":
            sepi = [b for b in hasil.get("produk", [])
                    if b["diagnosis"] == "belum pernah ada kontennya" and b["stok"] > 0]
            if sepi:
                sepi.sort(key=lambda b: -b["stok"])
                t = sepi[0]
                items.append({
                    "id":       "produk_tanpa_konten",
                    "severity": "medium",
                    "icon":     "video-off",
                    "title":    f"{len(sepi)} produk berstok tanpa satu pun video",
                    "subtitle": (f"Terbesar {t['produk'][:34]}: stok {t['stok']}, "
                                 f"CTR {t['ctr']:.4f}, nol video. Minat ada tapi "
                                 f"tak ada yang mengarahkan pembeli ke sana."),
                    "action":   "Lihat Peluang",
                    "link":     "/peluang-penjualan",
                })
    except Exception as e:
        _log.warning("Cek cakupan konten gagal: %s", e)

    severity_order = {"high": 0, "medium": 1, "low": 2}
    items.sort(key=lambda x: severity_order.get(x["severity"], 99))

    return {
        "total":      len(items),
        "high_count": sum(1 for i in items if i["severity"] == "high"),
        "items":      items,
        "checked_at": now.isoformat(),
    }


@router.get("/waktu-ramai")
async def waktu_ramai(
    marketplace: str = Query("tiktok", pattern="^(tiktok|shopee|lazada)$"),
    hari: int = Query(60, ge=14, le=180),
    db: AsyncSession = Depends(get_db),
):
    from services.waktu_ramai import hitung
    return await hitung(db, marketplace, hari)


@router.get("/pembeli-berulang")
async def pembeli_berulang(bulan: int = Query(12, ge=1, le=36), db: AsyncSession = Depends(get_db)):
    from services.pembeli_berulang import hitung
    return await hitung(db, bulan)
