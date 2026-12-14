from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, func, distinct, case
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from services.expense_recurring import sudah_jatuh_tempo
from models.models import (
    SalesProfitFact,
    CleanSales,
    AdsCost,
    ReturnLosses,
    ExpenseLog,
)

router = APIRouter(prefix="/analysis", tags=["analysis"])


@router.get("/business-summary")
async def get_business_summary(
    bulan: str | None = Query(None),
    marketplace: str | None = Query(None),
    include_fake: bool = Query(True),
    db: AsyncSession = Depends(get_db),
):
    q_profit = select(
        func.sum(SalesProfitFact.net_sales).label("net_sales"),
        func.sum(SalesProfitFact.hpp_total).label("hpp_total"),
        func.sum(SalesProfitFact.laba_bersih).label("laba_bersih_sku"),
        func.sum(SalesProfitFact.jumlah_order).label("jumlah_order"),
        func.sum(SalesProfitFact.jumlah_pending).label("jumlah_pending"),
        func.count(SalesProfitFact.id).label("jumlah_sku"),
    )

    if bulan:
        q_profit = q_profit.where(SalesProfitFact.bulan == bulan)

    if marketplace:
        q_profit = q_profit.where(SalesProfitFact.marketplace == marketplace)

    profit_row = (await db.execute(q_profit)).one()

    net_sales = float(profit_row.net_sales or 0)
    hpp_total = float(profit_row.hpp_total or 0)
    laba_bersih_sku = float(profit_row.laba_bersih_sku or 0)
    jumlah_order = int(profit_row.jumlah_order or 0)
    jumlah_pending = int(profit_row.jumlah_pending or 0)
    jumlah_sku = int(profit_row.jumlah_sku or 0)

    margin_sku_pct = round((laba_bersih_sku / net_sales) * 100, 2) if net_sales > 0 else 0

    q_ads = select(func.sum(AdsCost.total_amount).label("total_ads"))

    if bulan:
        q_ads = q_ads.where(AdsCost.bulan == bulan)

    if marketplace:
        q_ads = q_ads.where(AdsCost.marketplace == marketplace)

    ads_row = (await db.execute(q_ads)).one()
    total_gmv_ads = abs(float(ads_row.total_ads or 0))

    q_return = select(
        func.sum(ReturnLosses.kerugian_total).label("total_retur"),
        func.sum(ReturnLosses.kerugian_komisi).label("total_komisi_retur"),
        func.count(ReturnLosses.id).label("jumlah_retur"),
    )

    if bulan:
        q_return = q_return.where(ReturnLosses.bulan == bulan)

    if marketplace:
        q_return = q_return.where(ReturnLosses.marketplace == marketplace)

    return_row = (await db.execute(q_return)).one()

    total_retur = float(return_row.total_retur or 0)
    total_komisi_retur = float(return_row.total_komisi_retur or 0)
    jumlah_retur = int(return_row.jumlah_retur or 0)

    q_fake = select(
        func.count(distinct(CleanSales.order_id)).label("jumlah_fake_order"),
        func.count(CleanSales.order_item_key).label("jumlah_fake_item"),
        func.sum(CleanSales.net_sales).label("net_sales_fake"),
        func.sum(CleanSales.total_fees).label("total_fees_fake"),
        func.sum(CleanSales.settlement_amount).label("settlement_fake"),
    ).where(CleanSales.is_fake_order == True)

    if bulan:
        q_fake = q_fake.where(CleanSales.bulan == bulan)

    if marketplace:
        q_fake = q_fake.where(CleanSales.marketplace == marketplace)

    fake_row = (await db.execute(q_fake)).one()

    jumlah_fake_order = int(fake_row.jumlah_fake_order or 0)
    jumlah_fake_item = int(fake_row.jumlah_fake_item or 0)
    net_sales_fake = float(fake_row.net_sales_fake or 0)
    total_fees_fake_raw = float(fake_row.total_fees_fake or 0)
    settlement_fake = float(fake_row.settlement_fake or 0)

    fake_order_fee_cost = max(0.0, -total_fees_fake_raw)
    fake_order_fee_applied = fake_order_fee_cost if include_fake else 0.0

    q_expense = select(
        func.sum(ExpenseLog.nominal).label("total_expense"),
        func.count(ExpenseLog.id).label("jumlah_expense"),
    )

    if bulan:
        q_expense = q_expense.where(ExpenseLog.bulan == bulan)
    q_expense = q_expense.where(sudah_jatuh_tempo())

    expense_row = (await db.execute(q_expense)).one()

    total_expense = float(expense_row.total_expense or 0)
    jumlah_expense = int(expense_row.jumlah_expense or 0)

    q_expense_category = select(
        ExpenseLog.kategori,
        func.sum(ExpenseLog.nominal).label("total"),
    )

    if bulan:
        q_expense_category = q_expense_category.where(ExpenseLog.bulan == bulan)
    q_expense_category = q_expense_category.where(sudah_jatuh_tempo())

    q_expense_category = q_expense_category.group_by(ExpenseLog.kategori)

    expense_category_rows = (await db.execute(q_expense_category)).all()

    expense_by_category = {
        row.kategori: float(row.total or 0)
        for row in expense_category_rows
    }

    laba_bisnis = (
        laba_bersih_sku
        - total_gmv_ads
        - total_retur
        - fake_order_fee_applied
        - total_expense
    )

    margin_bisnis_pct = round((laba_bisnis / net_sales) * 100, 2) if net_sales > 0 else 0

    ads_to_laba_sku_pct = round((total_gmv_ads / laba_bersih_sku) * 100, 2) if laba_bersih_sku > 0 else 0
    retur_to_laba_sku_pct = round((total_retur / laba_bersih_sku) * 100, 2) if laba_bersih_sku > 0 else 0
    fake_fee_to_laba_sku_pct = round((fake_order_fee_applied / laba_bersih_sku) * 100, 2) if laba_bersih_sku > 0 else 0
    expense_to_laba_sku_pct = round((total_expense / laba_bersih_sku) * 100, 2) if laba_bersih_sku > 0 else 0

    profit_bridge = [
        {
            "label": "Laba Bersih SKU",
            "type": "positive",
            "amount": laba_bersih_sku,
            "description": "Laba produk setelah fee marketplace dan HPP.",
        },
        {
            "label": "Biaya GMV Ads",
            "type": "negative",
            "amount": total_gmv_ads,
            "description": "Biaya iklan GMV dari TikTok.",
        },
        {
            "label": "Kerugian Retur",
            "type": "negative",
            "amount": total_retur,
            "description": "Kerugian dari retur/refund.",
        },
        {
            "label": "Biaya Fake Order",
            "type": "negative",
            "amount": fake_order_fee_applied,
            "description": "Komisi marketplace dari fake order internal.",
        },
        {
            "label": "Pengeluaran Operasional",
            "type": "negative",
            "amount": total_expense,
            "description": "Gaji, plastik, packing, operasional, dan biaya toko lain.",
        },
        {
            "label": "Laba Bisnis Bersih",
            "type": "result",
            "amount": laba_bisnis,
            "description": "Hasil akhir setelah semua biaya bisnis.",
        },
    ]

    loss_drivers = [
        {
            "key": "retur",
            "label": "Kerugian Retur",
            "amount": total_retur,
            "ratio_to_laba_sku_pct": retur_to_laba_sku_pct,
            "severity": _severity_by_ratio(retur_to_laba_sku_pct, high=40, medium=20),
            "description": "Kerugian retur/refund yang mengurangi laba bisnis.",
        },
        {
            "key": "gmv_ads",
            "label": "Biaya GMV Ads",
            "amount": total_gmv_ads,
            "ratio_to_laba_sku_pct": ads_to_laba_sku_pct,
            "severity": _severity_by_ratio(ads_to_laba_sku_pct, high=40, medium=25),
            "description": "Biaya iklan dibandingkan laba SKU.",
        },
        {
            "key": "fake_order_fee",
            "label": "Biaya Fake Order",
            "amount": fake_order_fee_applied,
            "ratio_to_laba_sku_pct": fake_fee_to_laba_sku_pct,
            "severity": _severity_by_ratio(fake_fee_to_laba_sku_pct, high=10, medium=5),
            "description": "Fee marketplace dari fake order internal.",
        },
        {
            "key": "expense",
            "label": "Pengeluaran Operasional",
            "amount": total_expense,
            "ratio_to_laba_sku_pct": expense_to_laba_sku_pct,
            "severity": _severity_by_ratio(expense_to_laba_sku_pct, high=25, medium=10),
            "description": "Biaya operasional toko.",
        },
    ]

    loss_drivers = sorted(loss_drivers, key=lambda x: x["amount"], reverse=True)

    product_health = await _get_product_health(
        db=db,
        bulan=bulan,
        marketplace=marketplace,
    )

    insights = _build_insights(
        bulan=bulan,
        laba_bisnis=laba_bisnis,
        laba_bersih_sku=laba_bersih_sku,
        total_gmv_ads=total_gmv_ads,
        total_retur=total_retur,
        fake_order_fee_applied=fake_order_fee_applied,
        total_expense=total_expense,
        margin_bisnis_pct=margin_bisnis_pct,
        ads_to_laba_sku_pct=ads_to_laba_sku_pct,
        retur_to_laba_sku_pct=retur_to_laba_sku_pct,
        jumlah_expense=jumlah_expense,
    )

    recommendations = _build_recommendations(
        laba_bisnis=laba_bisnis,
        total_gmv_ads=total_gmv_ads,
        total_retur=total_retur,
        fake_order_fee_applied=fake_order_fee_applied,
        total_expense=total_expense,
        ads_to_laba_sku_pct=ads_to_laba_sku_pct,
        retur_to_laba_sku_pct=retur_to_laba_sku_pct,
        jumlah_expense=jumlah_expense,
        product_health=product_health,
    )

    # Health score berbasis margin/rasio → cuma bermakna kalau ADA penjualan.
    # 3 keadaan:
    #   (a) tidak ada aktivitas apa pun          → "tidak_ada_data"
    #   (b) ada biaya (iklan/retur/fake/expense) tapi net_sales=0 (mis. bulan
    #       berjalan, penjualan belum settle)    → "belum_ada_penjualan" (skor tak bermakna)
    #   (c) ada penjualan                        → hitung skor normal
    has_sales = net_sales > 0
    has_any = (has_sales or jumlah_order > 0 or jumlah_pending > 0
               or total_gmv_ads > 0 or total_retur > 0
               or jumlah_fake_order > 0 or total_expense > 0)
    if has_sales:
        business_health_score = _calculate_business_health_score(
            laba_bisnis=laba_bisnis,
            margin_bisnis_pct=margin_bisnis_pct,
            ads_to_laba_sku_pct=ads_to_laba_sku_pct,
            retur_to_laba_sku_pct=retur_to_laba_sku_pct,
            fake_fee_to_laba_sku_pct=fake_fee_to_laba_sku_pct,
            jumlah_expense=jumlah_expense,
            expense_to_laba_sku_pct=expense_to_laba_sku_pct,
        )
        business_status = _business_status(business_health_score)
    elif has_any:
        business_health_score = None
        business_status = "belum_ada_penjualan"
    else:
        business_health_score = None
        business_status = "tidak_ada_data"

    return {
        "bulan": bulan,
        "marketplace": marketplace,
        "include_fake": include_fake,

        "business_status": business_status,
        "business_health_score": business_health_score,

        "summary": {
            "net_sales": net_sales,
            "hpp_total": hpp_total,
            "laba_bersih_sku": laba_bersih_sku,
            "laba_bisnis": laba_bisnis,
            "margin_sku_pct": margin_sku_pct,
            "margin_bisnis_pct": margin_bisnis_pct,
            "jumlah_order": jumlah_order,
            "jumlah_pending": jumlah_pending,
            "jumlah_sku": jumlah_sku,
        },

        "costs": {
            "total_gmv_ads": total_gmv_ads,
            "total_retur": total_retur,
            "total_komisi_retur": total_komisi_retur,
            "jumlah_retur": jumlah_retur,
            "fake_order_fee_cost": fake_order_fee_cost,
            "fake_order_fee_applied": fake_order_fee_applied,
            "total_expense": total_expense,
            "jumlah_expense": jumlah_expense,
            "expense_by_category": expense_by_category,
        },

        "fake_order": {
            "jumlah_fake_order": jumlah_fake_order,
            "jumlah_fake_item": jumlah_fake_item,
            "net_sales_fake": net_sales_fake,
            "total_fees_fake_raw": total_fees_fake_raw,
            "settlement_fake": settlement_fake,
            "fee_cost": fake_order_fee_cost,
            "fee_applied": fake_order_fee_applied,
        },

        "ratios": {
            "ads_to_laba_sku_pct": ads_to_laba_sku_pct,
            "retur_to_laba_sku_pct": retur_to_laba_sku_pct,
            "fake_fee_to_laba_sku_pct": fake_fee_to_laba_sku_pct,
            "expense_to_laba_sku_pct": expense_to_laba_sku_pct,
        },

        "profit_bridge": profit_bridge,
        "loss_drivers": loss_drivers,
        "product_health": product_health,
        "insights": insights,
        "recommendations": recommendations,
    }


async def _get_product_health(
    db: AsyncSession,
    bulan: str | None,
    marketplace: str | None,
):
    q = select(SalesProfitFact).order_by(SalesProfitFact.laba_bersih.desc())

    if bulan:
        q = q.where(SalesProfitFact.bulan == bulan)

    if marketplace:
        q = q.where(SalesProfitFact.marketplace == marketplace)

    rows = (await db.execute(q)).scalars().all()

    products = []

    for r in rows:
        laba_bersih = float(r.laba_bersih or 0)
        net_sales = float(r.net_sales or 0)
        margin_pct = float(r.margin_pct or 0)
        qty = int(r.qty or 0)

        status = _product_status(margin_pct, laba_bersih)

        products.append({
            "bulan": r.bulan,
            "seller_sku": r.seller_sku,
            "nama_produk": r.nama_produk,
            "qty": qty,
            "net_sales": net_sales,
            "hpp_total": float(r.hpp_total or 0),
            "total_fees": float(r.total_fees or 0),
            "laba_bersih": laba_bersih,
            "margin_pct": margin_pct,
            "jumlah_order": int(r.jumlah_order or 0),
            "jumlah_pending": int(r.jumlah_pending or 0),
            "status": status,
        })

    danger = [p for p in products if p["status"] in ["rugi", "bahaya"]]
    healthy = [p for p in products if p["status"] in ["sehat", "sangat_sehat"]]

    return {
        "total_products": len(products),
        "healthy_count": len(healthy),
        "danger_count": len(danger),
        "top_profit_products": products[:10],
        "danger_products": sorted(
            danger,
            key=lambda x: (x["laba_bersih"], x["margin_pct"]),
        )[:10],
    }


def _product_status(margin_pct: float, laba_bersih: float) -> str:
    if laba_bersih < 0 or margin_pct < 0:
        return "rugi"

    if margin_pct < 5:
        return "bahaya"

    if margin_pct < 15:
        return "tipis"

    if margin_pct < 30:
        return "cukup"

    if margin_pct < 45:
        return "sehat"

    return "sangat_sehat"


def _severity_by_ratio(value: float, high: float, medium: float) -> str:
    if value >= high:
        return "high"

    if value >= medium:
        return "medium"

    if value > 0:
        return "low"

    return "none"


def _calculate_business_health_score(
    laba_bisnis: float,
    margin_bisnis_pct: float,
    ads_to_laba_sku_pct: float,
    retur_to_laba_sku_pct: float,
    fake_fee_to_laba_sku_pct: float,
    jumlah_expense: int,
    expense_to_laba_sku_pct: float = 0,
) -> int:
    score = 100

    if laba_bisnis < 0:
        score -= 35

    if margin_bisnis_pct < 0:
        score -= 25
    elif margin_bisnis_pct < 5:
        score -= 20
    elif margin_bisnis_pct < 10:
        score -= 10

    if expense_to_laba_sku_pct >= 80:
        score -= 25
    elif expense_to_laba_sku_pct >= 60:
        score -= 15
    elif expense_to_laba_sku_pct >= 40:
        score -= 8

    if ads_to_laba_sku_pct >= 50:
        score -= 20
    elif ads_to_laba_sku_pct >= 35:
        score -= 12
    elif ads_to_laba_sku_pct >= 20:
        score -= 6

    if retur_to_laba_sku_pct >= 50:
        score -= 25
    elif retur_to_laba_sku_pct >= 30:
        score -= 15
    elif retur_to_laba_sku_pct >= 15:
        score -= 8

    if fake_fee_to_laba_sku_pct >= 10:
        score -= 8
    elif fake_fee_to_laba_sku_pct > 0:
        score -= 4

    if jumlah_expense == 0:
        score -= 10

    return max(0, min(100, score))


def _business_status(score: int) -> str:
    if score >= 80:
        return "sehat"

    if score >= 60:
        return "cukup"

    if score >= 40:
        return "waspada"

    return "bahaya"


def _build_insights(
    bulan: str | None,
    laba_bisnis: float,
    laba_bersih_sku: float,
    total_gmv_ads: float,
    total_retur: float,
    fake_order_fee_applied: float,
    total_expense: float,
    margin_bisnis_pct: float,
    ads_to_laba_sku_pct: float,
    retur_to_laba_sku_pct: float,
    jumlah_expense: int,
) -> list[dict]:
    label_bulan = bulan or "periode ini"
    insights = []

    if laba_bisnis < 0:
        insights.append({
            "type": "danger",
            "title": "Bisnis mengalami rugi",
            "message": f"{label_bulan} rugi setelah biaya iklan, retur, fake order, dan pengeluaran diperhitungkan.",
        })
    else:
        insights.append({
            "type": "success",
            "title": "Bisnis masih menghasilkan laba",
            "message": f"{label_bulan} masih mencatat laba bisnis bersih.",
        })

    if total_retur > 0 and retur_to_laba_sku_pct >= 30:
        insights.append({
            "type": "danger",
            "title": "Retur terlalu besar",
            "message": f"Kerugian retur setara {retur_to_laba_sku_pct}% dari laba bersih SKU.",
        })

    if total_gmv_ads > 0 and ads_to_laba_sku_pct >= 40:
        insights.append({
            "type": "warning",
            "title": "Biaya iklan terlalu berat",
            "message": f"Biaya GMV Ads memakan {ads_to_laba_sku_pct}% dari laba bersih SKU.",
        })

    if fake_order_fee_applied > 0:
        insights.append({
            "type": "warning",
            "title": "Fake order mengurangi laba",
            "message": "Fake order tidak masuk omzet, tetapi komisi marketplace tetap menjadi biaya bisnis.",
        })

    if jumlah_expense == 0:
        insights.append({
            "type": "warning",
            "title": "Pengeluaran operasional belum lengkap",
            "message": "Belum ada pengeluaran operasional tercatat. Laba aktual kemungkinan lebih rendah.",
        })

    if margin_bisnis_pct < 0:
        insights.append({
            "type": "danger",
            "title": "Margin bisnis negatif",
            "message": f"Margin bisnis saat ini {margin_bisnis_pct}%. Perlu evaluasi biaya dan strategi promosi.",
        })

    if laba_bersih_sku > 0 and total_expense == 0:
        insights.append({
            "type": "info",
            "title": "Data masih perlu dilengkapi",
            "message": "Tambahkan biaya gaji, plastik, packing, dan operasional agar analisis lebih akurat.",
        })

    return insights


def _build_recommendations(
    laba_bisnis: float,
    total_gmv_ads: float,
    total_retur: float,
    fake_order_fee_applied: float,
    total_expense: float,
    ads_to_laba_sku_pct: float,
    retur_to_laba_sku_pct: float,
    jumlah_expense: int,
    product_health: dict,
) -> list[dict]:
    recommendations = []

    if laba_bisnis < 0:
        recommendations.append({
            "priority": "high",
            "title": "Evaluasi penyebab rugi sebelum menambah iklan",
            "action": "Jangan menaikkan budget iklan dulu sebelum retur, fake order, dan margin produk dievaluasi.",
        })

    if retur_to_laba_sku_pct >= 30:
        recommendations.append({
            "priority": "high",
            "title": "Turunkan kerugian retur",
            "action": "Cek produk/order penyebab retur, perbaiki deskripsi produk, ukuran, kualitas packing, dan proses konfirmasi pesanan.",
        })

    if ads_to_laba_sku_pct >= 40:
        recommendations.append({
            "priority": "high",
            "title": "Audit GMV Ads",
            "action": "Pisahkan produk yang benar-benar profitable untuk iklan. Stop iklan pada SKU dengan margin tipis atau retur tinggi.",
        })

    if fake_order_fee_applied > 0:
        recommendations.append({
            "priority": "medium",
            "title": "Kendalikan biaya fake order",
            "action": "Pastikan fake checkout internal tidak terlalu sering dan catat biayanya sebagai biaya promosi/internal.",
        })

    if jumlah_expense == 0 or total_expense == 0:
        recommendations.append({
            "priority": "medium",
            "title": "Lengkapi pengeluaran operasional",
            "action": "Input biaya gaji, plastik, packing, transport, internet, admin, dan biaya toko lain agar laba bisnis tidak bias.",
        })

    danger_count = int(product_health.get("danger_count", 0) or 0)
    if danger_count > 0:
        recommendations.append({
            "priority": "medium",
            "title": "Evaluasi produk margin rendah",
            "action": f"Ada {danger_count} produk dengan status rugi/bahaya. Pertimbangkan naikkan harga, turunkan diskon, atau hentikan promosi.",
        })

    if not recommendations:
        recommendations.append({
            "priority": "low",
            "title": "Kondisi bisnis cukup stabil",
            "action": "Lanjutkan monitoring margin produk, retur, biaya iklan, dan pengeluaran operasional setiap bulan.",
        })

    return recommendations


@router.get("/fee-defaults")
async def get_fee_defaults(
    marketplace: str = Query("tiktok"),
    db: AsyncSession = Depends(get_db),
):
    # 1. Ambil 3 bulan terakhir yang ada datanya.
    # Bulan terbaru sendirian terlalu tipis — bulan berjalan baru terisi
    # sebagian, jadi rasionya ikut goyah setiap kali ada order masuk.
    from services.settlement_ratio import bulan_terakhir, rasio_settlement
    bulan_window = await bulan_terakhir(db, marketplace, 3)
    latest_bulan = bulan_window[0] if bulan_window else None

    if not latest_bulan:
        return {
            "bulan": None,
            "total_orders": 0,
            "platform_commission_pct": 17.0,
            "affiliate_commission_pct": 15.0,
            "affiliate_order_rate": 0.0,
            "disc_pct": 6.0,
            "disc_order_rate": 0.0,
            "disc_pct_expected": 0.0,
            "bulan_window": [],
            "settle_by_aff": [],
            "is_fallback": True,
        }

    has_detail_row = (await db.execute(
        select(func.count()).where(
            CleanSales.bulan.in_(bulan_window),
            CleanSales.marketplace == marketplace,
            CleanSales.is_fake_order == False,
            CleanSales.net_sales > 0,
            CleanSales.settlement_amount > 0,
            CleanSales.fee_platform != 0,
        )
    )).scalar_one()
    has_fee_detail = int(has_detail_row or 0) > 0

    stats = (await db.execute(
        select(
            func.count().label("total"),

            func.avg(
                case(
                    (CleanSales.net_sales > 0,
                     (-CleanSales.fee_platform) / CleanSales.net_sales * 100),
                    else_=None,
                )
            ).label("fee_platform_pct"),

            func.avg(
                case(
                    (CleanSales.net_sales > 0,
                     (-CleanSales.fee_dynamic) / CleanSales.net_sales * 100),
                    else_=None,
                )
            ).label("fee_dynamic_pct"),

            func.avg(
                case(
                    (CleanSales.net_sales > 0,
                     (-CleanSales.fee_cashback) / CleanSales.net_sales * 100),
                    else_=None,
                )
            ).label("fee_cashback_pct"),

            # OPF: flat Rupiah per order (bukan persentase)
            func.avg(-CleanSales.fee_opf).label("fee_opf_avg"),

            func.avg(
                case(
                    (CleanSales.net_sales > 0,
                     (-CleanSales.platform_commission) / CleanSales.net_sales * 100),
                    else_=None,
                )
            ).label("platform_comm_pct"),

            func.avg(
                case(
                    (CleanSales.affiliate_commission < 0,
                     (-CleanSales.affiliate_commission) / CleanSales.net_sales * 100),
                    else_=None,
                )
            ).label("affiliate_pct_when_used"),

            func.sum(
                case((CleanSales.affiliate_commission < 0, 1), else_=0)
            ).label("affiliate_order_count"),

            func.avg(
                case(
                    (CleanSales.platform_discounts > 0,
                     CleanSales.platform_discounts / CleanSales.net_sales * 100),
                    else_=None,
                )
            ).label("disc_pct_when_active"),

            func.sum(
                case((CleanSales.platform_discounts > 0, 1), else_=0)
            ).label("disc_order_count"),
        ).where(
            CleanSales.bulan.in_(bulan_window),
            CleanSales.marketplace == marketplace,
            CleanSales.is_fake_order == False,
            CleanSales.net_sales > 0,
            # Order yang belum turun ber-fee 0 dan ber-subsidi 0; ikut
            # dirata-ratakan, mereka menyeret setiap persentase ke bawah
            # sebanding porsinya, bukan mencerminkan struktur fee apa pun.
            CleanSales.settlement_amount > 0,
        )
    )).mappings().one()

    total = int(stats["total"] or 0)
    if total == 0:
        return {
            "bulan": latest_bulan,
            "total_orders": 0,
            "platform_commission_pct": 17.0,
            "fee_platform_pct": 8.0,
            "fee_dynamic_pct": 5.5,
            "fee_cashback_pct": 3.5,
            "fee_opf_avg": 1250.0,
            "has_fee_detail": False,
            "affiliate_commission_pct": 15.0,
            "affiliate_order_rate": 0.0,
            "disc_pct": 6.0,
            "disc_order_rate": 0.0,
            "disc_pct_expected": 0.0,
            "bulan_window": bulan_window,
            "settle_by_aff": [],
            "is_fallback": True,
        }

    affiliate_count = int(stats["affiliate_order_count"] or 0)
    disc_count      = int(stats["disc_order_count"] or 0)

    # Rasio settlement REALISASI per tingkat komisi affiliate.
    #
    # Kalkulator sebelumnya merakit settlement dari komponen fee dengan subsidi
    # platform default 0%, padahal subsidi muncul di ~80% order. Akibatnya harga
    # rekomendasi ~10% terlalu tinggi. Ini mengikuti aturan yang sama dengan
    # laba_kotor: ANCHOR ke settlement_amount, jangan dirakit ulang.
    #
    # Hanya order yang settlement-nya sudah turun yang dihitung — yang masih
    # `belum_turun` ber-settlement 0 dan akan menarik rasionya ke bawah.
    settle_by_aff = await rasio_settlement(db, marketplace, bulan_window)

    return {
        "bulan": latest_bulan,
        "total_orders": total,
        "platform_commission_pct": round(float(stats["platform_comm_pct"] or 17.0), 2),
        "fee_platform_pct": round(float(stats["fee_platform_pct"] or 0), 2),
        "fee_dynamic_pct": round(float(stats["fee_dynamic_pct"] or 0), 2),
        "fee_cashback_pct": round(float(stats["fee_cashback_pct"] or 0), 2),
        "fee_opf_avg": round(float(stats["fee_opf_avg"] or 0), 0),
        "has_fee_detail": has_fee_detail,
        "affiliate_commission_pct": round(float(stats["affiliate_pct_when_used"] or 15.0), 2),
        "affiliate_order_count": affiliate_count,
        "affiliate_order_rate": round(affiliate_count / total, 3),
        "disc_pct": round(float(stats["disc_pct_when_active"] or 6.0), 2),
        "disc_order_count": disc_count,
        "disc_order_rate": round(disc_count / total, 3),
        # Ekspektasi subsidi = rata-rata saat aktif x proporsi order yang dapat.
        # Inilah default yang jujur: bukan 0% (terlalu pesimis) dan bukan angka
        # kondisionalnya (terlalu optimis).
        "disc_pct_expected": round(
            float(stats["disc_pct_when_active"] or 0) * (disc_count / total), 2
        ),
        "bulan_window": bulan_window,
        "settle_by_aff": settle_by_aff,
        "is_fallback": False,
    }

@router.get("/biaya-produk")
async def biaya_produk(
    marketplace: str = Query("tiktok", pattern="^(tiktok|shopee|lazada)$"),
    sku: str | None = Query(None, max_length=120),
    hari: int = Query(90, ge=30, le=365),
    db: AsyncSession = Depends(get_db),
):
    from services.rincian_biaya import ringkasan_produk
    return await ringkasan_produk(db, marketplace, sku, hari)


@router.get("/subsidi-tiktok")
async def subsidi_tiktok(
    hari: int = Query(90, ge=7, le=365),
    produk: str | None = Query(None, max_length=60),
    db: AsyncSession = Depends(get_db),
):
    from services.subsidi_tiktok import pola
    return await pola(db, hari, produk)
