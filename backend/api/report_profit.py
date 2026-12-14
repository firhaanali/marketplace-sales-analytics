import asyncio
import io
from datetime import datetime, timezone, timedelta

import pandas as pd
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, distinct, or_, Date
from sqlalchemy.exc import ProgrammingError, OperationalError

from api.report_util import bulanLabel_py
from services.stock_sync import kunci_produk as _kunci_produk
from services.settlement_status import bukan_batal
from services.laba_bisnis import fee_cost, hitung_laba_bisnis, margin_pct
from services.stok_gudang import resi_retur
from config.database import get_db
from services.expense_recurring import sudah_jatuh_tempo
from deps.auth import get_current_user, require_role
from pydantic import BaseModel
from sqlalchemy import text as _sql
from models.models import (
    SalesProfitFact,
    CleanSales,
    AdsCost,
    ReturnLosses,
    ReturnRequest,
    ExpenseLog,
)

router = APIRouter(prefix="/report", tags=["report"])


@router.get("/profit")
async def get_profit(
    bulan: str | None = Query(None),
    marketplace: str | None = Query(None),
    include_fake: bool = Query(False),
    db: AsyncSession = Depends(get_db),
):
    q = select(SalesProfitFact).order_by(
        SalesProfitFact.bulan.desc(),
        SalesProfitFact.laba_bersih.desc(),
    )

    if bulan:
        q = q.where(SalesProfitFact.bulan == bulan)

    if marketplace:
        q = q.where(SalesProfitFact.marketplace == marketplace)

    rows = (await db.execute(q)).scalars().all()
    return [_profit_row(r) for r in rows]

@router.get("/sku-tanpa-varian")
async def sku_tanpa_varian(
    produk: str | None = Query(None, description="Batasi ke satu produk, mis. audi"),
    db: AsyncSession = Depends(get_db),
):
    # Tanpa tanda hubung = bukan pola Nama-Warna-Ukuran. Spasi BOLEH: "Kirana Blouse"
    # atau "Rami x Jool Rok" adalah nama model yang dipakai sebagai SKU.
    polos = ~CleanSales.seller_sku.op("~")(r"-|^\d+$|^shopee_")
    q = (
        select(CleanSales.seller_sku, CleanSales.marketplace, CleanSales.variation,
               func.sum(CleanSales.quantity).label("qty"),
               func.sum(CleanSales.net_sales).label("net_sales"))
        .where(polos, CleanSales.is_fake_order.is_not(True), bukan_batal(CleanSales.order_status))
        .group_by(CleanSales.seller_sku, CleanSales.marketplace, CleanSales.variation)
    )
    if produk:
        q = q.where(func.lower(CleanSales.seller_sku) == produk.lower().strip())
    rows = (await db.execute(q)).all()
    out: dict[str, dict] = {}
    for r in rows:
        g = out.setdefault(r.seller_sku, {"seller_sku": r.seller_sku, "qty": 0, "net_sales": 0.0,
                                          "tanpa_variation": 0, "variation": {}})
        qty, ns = int(r.qty or 0), float(r.net_sales or 0)
        g["qty"] += qty
        g["net_sales"] += ns
        if r.variation:
            g["variation"][r.variation] = g["variation"].get(r.variation, 0) + qty
        else:
            g["tanpa_variation"] += qty
    # SKU yang pesanannya hanya satu variasi sudah jelas varian-nya; yang dilaporkan
    # hanya yang benar-benar menyatukan beberapa warna/ukuran.
    hasil = sorted((g for g in out.values() if len(g["variation"]) >= 2),
                   key=lambda x: -x["net_sales"])
    for g in hasil:
        g["variation"] = dict(sorted(g["variation"].items(), key=lambda kv: -kv[1])[:30])
    return {"jumlah_sku_polos": len(hasil), "items": hasil[:150]}


def _filter_pesanan_sah(q, bulan, marketplace):
    q = q.where(CleanSales.is_fake_order.is_not(True), bukan_batal(CleanSales.order_status))
    if bulan:
        q = q.where(CleanSales.bulan == bulan)
    if marketplace:
        q = q.where(CleanSales.marketplace == marketplace)
    return q


async def _omzet(db, bulan, marketplace, sampai=None) -> float:
    q = _filter_pesanan_sah(select(func.coalesce(func.sum(CleanSales.net_sales), 0)), bulan, marketplace)
    if sampai:
        q = q.where(func.date(func.timezone("Asia/Jakarta", CleanSales.paid_time)) <= sampai)
    return float((await db.execute(q)).scalar() or 0)


async def _status_pencairan(db, bulan, marketplace) -> dict:
    """Pesanan sah per status pencairan. `menunggu_dana` = definisi yang sama dengan
    /report/pending (selesai tapi dana belum turun)."""
    pesanan = distinct(CleanSales.order_id)
    q = _filter_pesanan_sah(select(
        func.count(pesanan).label("pesanan"),
        func.count(pesanan).filter(CleanSales.settlement_status == "lunas").label("cair"),
        func.count(pesanan).filter(
            CleanSales.settlement_status == "belum_turun",
            func.lower(CleanSales.order_status) == "selesai",
        ).label("menunggu_dana"),
    ), bulan, marketplace)
    r = (await db.execute(q)).one()
    total, cair = int(r.pesanan or 0), int(r.cair or 0)
    return {
        "pesanan": total,
        "pesanan_cair": cair,
        "pesanan_menunggu_dana": int(r.menunggu_dana or 0),
        # >10% pesanan belum cair → laba/HPP baru sebagian, tidak sebanding dengan bulan lain
        "sementara": total > 0 and (total - cair) / total > 0.10,
    }


@router.get("/distribusi-fee")
async def distribusi_fee(
    hari: int = Query(120, ge=14, le=365),
    db: AsyncSession = Depends(get_db),
):
    from services.distribusi_fee import ringkas_fee
    batas = datetime.now(timezone.utc) - timedelta(days=hari)
    waktu = func.coalesce(CleanSales.paid_time, CleanSales.created_at)
    rows = (await db.execute(
        select(CleanSales.marketplace, CleanSales.net_sales, CleanSales.total_fees,
               CleanSales.platform_commission, CleanSales.affiliate_commission)
        .where(CleanSales.settlement_status == "lunas",
               CleanSales.is_fake_order.is_not(True), CleanSales.net_sales > 0, waktu >= batas)
    )).all()
    per: dict[str, list[dict]] = {}
    for mp, ns, tf, pc, ac in rows:
        per.setdefault(mp, []).append({
            "net_sales": float(ns or 0), "total_fee": max(0.0, -float(tf or 0)),
            "platform": max(0.0, -float(pc or 0)), "affiliate": max(0.0, -float(ac or 0))})
    return {"hari": hari, "marketplace": {mp: ringkas_fee(b) for mp, b in per.items()},
            "catatan": "Potongan = komisi platform + kampanye + afiliasi; positif. Marketplace tanpa pesanan cair tidak muncul."}


@router.get("/profit/summary")
async def get_profit_summary(
    bulan: str | None = Query(None),
    marketplace: str | None = Query(None),
    include_fake: bool = Query(False),
    db: AsyncSession = Depends(get_db),
):
    q_fact = select(
        func.sum(SalesProfitFact.net_sales).label("total_net_sales"),
        func.sum(SalesProfitFact.laba_bersih).label("total_laba_bersih"),
        func.sum(SalesProfitFact.hpp_total).label("total_hpp"),
        func.sum(SalesProfitFact.jumlah_order).label("total_order"),
        func.sum(SalesProfitFact.jumlah_pending).label("total_pending"),
    )

    if bulan:
        q_fact = q_fact.where(SalesProfitFact.bulan == bulan)

    if marketplace:
        q_fact = q_fact.where(SalesProfitFact.marketplace == marketplace)

    row = (await db.execute(q_fact)).one()

    total_net_sales = float(row.total_net_sales or 0)
    total_laba_bersih = float(row.total_laba_bersih or 0)
    total_hpp = float(row.total_hpp or 0)
    total_order = int(row.total_order or 0)
    total_pending = int(row.total_pending or 0)

    q_fake = select(
        func.count(distinct(CleanSales.order_id)).label("jumlah_fake_order"),
        func.count(CleanSales.order_item_key).label("jumlah_fake_item"),
        func.sum(CleanSales.net_sales).label("net_sales_fake"),
        func.sum(CleanSales.total_fees).label("total_fees_fake"),
        func.sum(CleanSales.platform_discounts).label("platform_discounts_fake"),
        func.sum(CleanSales.settlement_amount).label("settlement_fake"),
        func.sum(CleanSales.handling_fee).label("handling_fee_fake"),
    ).where(CleanSales.is_fake_order == True)

    if bulan:
        q_fake = q_fake.where(CleanSales.bulan == bulan)

    if marketplace:
        q_fake = q_fake.where(CleanSales.marketplace == marketplace)

    fake_row = (await db.execute(q_fake)).one()

    jumlah_fake_order = int(fake_row.jumlah_fake_order or 0)
    jumlah_fake_item = int(fake_row.jumlah_fake_item or 0)
    net_sales_fake = float(fake_row.net_sales_fake or 0)

    total_fees_fake = float(fake_row.total_fees_fake or 0)

    # Biaya komisi fake order yang benar-benar dianggap biaya bisnis.
    # Jika total_fees_fake negatif, ambil nilai positifnya.
    # Jika total_fees_fake 0 karena belum settlement, maka biaya fake belum diketahui.
    fake_order_fee_cost = fee_cost(total_fees_fake)

    platform_discounts_fake = float(fake_row.platform_discounts_fake or 0)
    settlement_fake = float(fake_row.settlement_fake or 0)
    handling_fee_fake = float(fake_row.handling_fee_fake or 0)

    q_ads = select(func.sum(AdsCost.total_amount).label("total_ads"))

    if bulan:
        q_ads = q_ads.where(AdsCost.bulan == bulan)

    if marketplace:
        q_ads = q_ads.where(AdsCost.marketplace == marketplace)

    ads_row = (await db.execute(q_ads)).one()

    total_gmv_ads = abs(float(ads_row.total_ads or 0))

    q_ret = select(
        func.sum(ReturnLosses.kerugian_total).label("total_kerugian"),
        func.sum(ReturnLosses.kerugian_komisi).label("total_kerugian_komisi"),
        func.count(ReturnLosses.id).label("jumlah_retur"),
    )

    if bulan:
        q_ret = q_ret.where(ReturnLosses.bulan == bulan)

    if marketplace:
        q_ret = q_ret.where(ReturnLosses.marketplace == marketplace)

    ret_row = (await db.execute(q_ret)).one()

    total_kerugian_retur = float(ret_row.total_kerugian or 0)
    total_kerugian_komisi = float(ret_row.total_kerugian_komisi or 0)
    jumlah_retur = int(ret_row.jumlah_retur or 0)

    # ── 4b. Retur FISIK (leading indicator dari upload pesanan)
    # cancelation_return_type='Return/Refund' = barang dikembalikan, ke-isi hanya
    # dari upload pesanan manual (API sync tidak isi field ini). Berguna utk lihat
    # retur bulan berjalan SEBELUM settle (kerugian_retur cash-basis = lagging).
    q_ret_fisik = select(
        func.count(distinct(CleanSales.order_id)).label("jumlah")
    ).where(
        CleanSales.is_fake_order == False,  # noqa: E712
        CleanSales.cancelation_return_type.ilike("%return%")
        | CleanSales.cancelation_return_type.ilike("%refund%"),
    )
    if bulan:
        q_ret_fisik = q_ret_fisik.where(CleanSales.bulan == bulan)
    if marketplace:
        q_ret_fisik = q_ret_fisik.where(CleanSales.marketplace == marketplace)
    jumlah_retur_fisik = int((await db.execute(q_ret_fisik)).scalar() or 0)

    # ── 4c. COD bounce-rate (operasional, bukan finansial)
    # COD yg dibatalkan (paket balik) — tidak rugi (settle 0) tapi boros ongkos
    # & modal nyangkut. Indikator operasional terpisah dari kerugian retur.
    cod_match = (
        CleanSales.payment_method.ilike("%cod%")
        | CleanSales.payment_method.ilike("%bayar di tempat%")
        | CleanSales.payment_method.ilike("%cash on delivery%")
    )
    q_cod = select(
        func.count(distinct(CleanSales.order_id)).label("total"),
        func.count(distinct(CleanSales.order_id)).filter(
            CleanSales.order_status.ilike("%batal%")
        ).label("batal"),
    ).where(cod_match, CleanSales.is_fake_order == False)  # noqa: E712
    if bulan:
        q_cod = q_cod.where(CleanSales.bulan == bulan)
    if marketplace:
        q_cod = q_cod.where(CleanSales.marketplace == marketplace)
    cod_row = (await db.execute(q_cod)).one()
    cod_total = int(cod_row.total or 0)
    cod_batal = int(cod_row.batal or 0)
    cod_bounce_pct = round(cod_batal / cod_total * 100, 1) if cod_total else 0.0

    # ── 4d. "Harga bocor" — order selesai+settle tapi settlement NEGATIF (seller
    # net rugi: dijual di bawah cost, mis. Smart Growth drop harga ke Rp 100).
    q_bocor = select(
        func.count(distinct(CleanSales.order_id)).label("n"),
        func.coalesce(func.sum(CleanSales.settlement_amount), 0).label("settle"),
    ).where(
        CleanSales.order_status == "selesai",
        CleanSales.settlement_status == "lunas",
        CleanSales.settlement_amount < 0,
        CleanSales.is_fake_order == False,  # noqa: E712
    )
    if bulan:
        q_bocor = q_bocor.where(CleanSales.bulan == bulan)
    if marketplace:
        q_bocor = q_bocor.where(CleanSales.marketplace == marketplace)
    bocor_row = (await db.execute(q_bocor)).one()
    harga_bocor_count = int(bocor_row.n or 0)
    harga_bocor_loss = abs(float(bocor_row.settle or 0))

    # ── 5. Pengeluaran operasional
    # Pengeluaran adalah biaya bisnis bersama — tidak terikat ke marketplace tertentu.
    # Hanya ditampilkan saat tidak ada filter marketplace (tampilan "Semua Marketplace").
    expense_excluded = marketplace is not None

    if not expense_excluded:
        q_exp = select(
            func.sum(ExpenseLog.nominal).label("total_expense"),
            func.count(ExpenseLog.id).label("jumlah_expense"),
        )

        if bulan:
            q_exp = q_exp.where(ExpenseLog.bulan == bulan)
        q_exp = q_exp.where(sudah_jatuh_tempo())

        exp_row = (await db.execute(q_exp)).one()

        total_expense = float(exp_row.total_expense or 0)
        jumlah_expense = int(exp_row.jumlah_expense or 0)

        q_exp_kat = select(
            ExpenseLog.kategori,
            func.sum(ExpenseLog.nominal).label("total"),
        )

        if bulan:
            q_exp_kat = q_exp_kat.where(ExpenseLog.bulan == bulan)
        q_exp_kat = q_exp_kat.where(sudah_jatuh_tempo())

        q_exp_kat = q_exp_kat.group_by(ExpenseLog.kategori)

        exp_kat_rows = (await db.execute(q_exp_kat)).all()
        expense_by_kategori = {
            r.kategori: float(r.total or 0)
            for r in exp_kat_rows
        }
    else:
        total_expense = 0.0
        jumlah_expense = 0
        expense_by_kategori = {}

    biaya_fake_order_yang_dihitung = fake_order_fee_cost if include_fake else 0.0

    laba_bisnis = hitung_laba_bisnis(
        total_laba_bersih=total_laba_bersih,
        total_gmv_ads=total_gmv_ads,
        total_kerugian_retur=total_kerugian_retur,
        total_expense=total_expense,
        fake_order_fee_cost=fake_order_fee_cost,
        include_fake=include_fake,
    )

    margin_avg = margin_pct(total_laba_bersih, total_net_sales)
    margin_bisnis = margin_pct(laba_bisnis, total_net_sales)
    omzet = await _omzet(db, bulan, marketplace)
    pencairan = await _status_pencairan(db, bulan, marketplace)

    return {
        "bulan": bulan,
        "marketplace": marketplace,
        "omzet": omzet,
        **pencairan,

        "include_fake": include_fake,
        "include_fake_effective": include_fake,
        "include_fake_mode": "fee_only" if include_fake else "excluded",
        "include_fake_note": (
            "Fake order tidak dimasukkan ke omzet/HPP/laba SKU. "
            "Mode ini hanya mengurangi laba bisnis dengan biaya komisi marketplace dari fake order."
            if include_fake
            else "Fake order dikeluarkan dari omzet/HPP/laba SKU dan biaya komisinya tidak dihitung."
        ),

        "total_net_sales": total_net_sales,
        "total_laba_bersih": total_laba_bersih,
        "total_hpp": total_hpp,
        "total_order": total_order,
        "total_pending": total_pending,
        "margin_avg": margin_avg,

        "total_gmv_ads": total_gmv_ads,
        "total_kerugian_retur": total_kerugian_retur,
        "total_kerugian_komisi": total_kerugian_komisi,
        "jumlah_retur": jumlah_retur,
        "jumlah_retur_fisik": jumlah_retur_fisik,
        "cod_total": cod_total,
        "cod_batal": cod_batal,
        "cod_bounce_pct": cod_bounce_pct,
        "harga_bocor_count": harga_bocor_count,
        "harga_bocor_loss": harga_bocor_loss,
        "total_expense": total_expense,
        "jumlah_expense": jumlah_expense,
        "expense_by_kategori": expense_by_kategori,
        "expense_excluded": expense_excluded,

        "jumlah_fake_order": jumlah_fake_order,
        "jumlah_fake_item": jumlah_fake_item,
        "net_sales_fake": net_sales_fake,

        "fake_order_fee_cost": fake_order_fee_cost,
        "fake_order_fee_applied": biaya_fake_order_yang_dihitung,

        "fake_order_total_fees_raw": total_fees_fake,
        "fake_order_settlement_amount": settlement_fake,
        "fake_order_platform_discounts": platform_discounts_fake,
        "fake_order_handling_fee": handling_fee_fake,

        "laba_bisnis": laba_bisnis,
        "margin_bisnis": margin_bisnis,
    }

@router.get("/fake-orders/summary")
async def get_fake_orders_summary(
    bulan: str | None = Query(None),
    marketplace: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    filters = [CleanSales.is_fake_order == True]

    if bulan:
        filters.append(CleanSales.bulan == bulan)

    if marketplace:
        filters.append(CleanSales.marketplace == marketplace)

    q_main = select(
        func.count(distinct(CleanSales.order_id)).label("jumlah_fake_order"),
        func.count(CleanSales.order_item_key).label("jumlah_fake_item"),
        func.sum(CleanSales.net_sales).label("net_sales_fake"),
        func.sum(CleanSales.total_fees).label("total_fees_fake"),
        func.sum(CleanSales.platform_discounts).label("platform_discounts_fake"),
        func.sum(CleanSales.settlement_amount).label("settlement_fake"),
        func.sum(CleanSales.handling_fee).label("handling_fee_fake"),
        func.sum(CleanSales.order_amount).label("order_amount_fake"),
        func.sum(CleanSales.platform_commission).label("platform_commission_fake"),
        func.sum(CleanSales.affiliate_commission).label("affiliate_commission_fake"),
        func.count(
            CleanSales.order_item_key
        ).filter(CleanSales.settlement_amount != 0).label("jumlah_fake_completed"),
    ).where(*filters)

    main_row = (await db.execute(q_main)).one()

    jumlah_fake_order = int(main_row.jumlah_fake_order or 0)
    jumlah_fake_item = int(main_row.jumlah_fake_item or 0)
    net_sales_fake = float(main_row.net_sales_fake or 0)
    total_fees_fake = float(main_row.total_fees_fake or 0)

    fake_order_fee_cost = max(0.0, -total_fees_fake)

    platform_discounts_fake = float(main_row.platform_discounts_fake or 0)
    settlement_fake = float(main_row.settlement_fake or 0)
    handling_fee_fake = float(main_row.handling_fee_fake or 0)
    order_amount_fake = float(main_row.order_amount_fake or 0)
    platform_commission_fake = max(0.0, -float(main_row.platform_commission_fake or 0))
    affiliate_commission_fake = max(0.0, -float(main_row.affiliate_commission_fake or 0))
    jumlah_fake_completed = int(main_row.jumlah_fake_completed or 0)

    sku_item_count = func.count(CleanSales.order_item_key)
    sku_order_count = func.count(distinct(CleanSales.order_id))
    sku_net_sales = func.sum(CleanSales.net_sales)
    sku_total_fees = func.sum(CleanSales.total_fees)

    q_top_sku = (
        select(
            CleanSales.seller_sku,
            CleanSales.product_name,
            sku_order_count.label("jumlah_order"),
            sku_item_count.label("jumlah_item"),
            sku_net_sales.label("net_sales_fake"),
            sku_total_fees.label("total_fees_fake"),
        )
        .where(*filters)
        .group_by(CleanSales.seller_sku, CleanSales.product_name)
        .order_by(sku_item_count.desc())
        .limit(10)
    )

    top_sku_rows = (await db.execute(q_top_sku)).all()

    top_sku = [
        {
            "seller_sku": r.seller_sku,
            "product_name": r.product_name,
            "jumlah_order": int(r.jumlah_order or 0),
            "jumlah_item": int(r.jumlah_item or 0),
            "net_sales_fake": float(r.net_sales_fake or 0),
            "total_fees_fake": float(r.total_fees_fake or 0),
            "fee_cost": max(0.0, -float(r.total_fees_fake or 0)),
        }
        for r in top_sku_rows
    ]

    buyer_order_count = func.count(distinct(CleanSales.order_id))
    buyer_item_count = func.count(CleanSales.order_item_key)
    buyer_net_sales = func.sum(CleanSales.net_sales)
    buyer_total_fees = func.sum(CleanSales.total_fees)

    q_top_buyer = (
        select(
            CleanSales.buyer_username,
            buyer_order_count.label("jumlah_order"),
            buyer_item_count.label("jumlah_item"),
            buyer_net_sales.label("net_sales_fake"),
            buyer_total_fees.label("total_fees_fake"),
        )
        .where(*filters)
        .group_by(CleanSales.buyer_username)
        .order_by(buyer_order_count.desc())
        .limit(10)
    )

    top_buyer_rows = (await db.execute(q_top_buyer)).all()

    top_buyer = [
        {
            "buyer_username": r.buyer_username,
            "jumlah_order": int(r.jumlah_order or 0),
            "jumlah_item": int(r.jumlah_item or 0),
            "net_sales_fake": float(r.net_sales_fake or 0),
            "total_fees_fake": float(r.total_fees_fake or 0),
            "fee_cost": max(0.0, -float(r.total_fees_fake or 0)),
        }
        for r in top_buyer_rows
    ]

    trend_order_count = func.count(distinct(CleanSales.order_id))
    trend_item_count = func.count(CleanSales.order_item_key)
    trend_net_sales = func.sum(CleanSales.net_sales)
    trend_total_fees = func.sum(CleanSales.total_fees)

    trend_filters = [CleanSales.is_fake_order == True]

    if marketplace:
        trend_filters.append(CleanSales.marketplace == marketplace)

    # Jika bulan diisi, trend tetap boleh hanya bulan itu.
    # Jika ingin trend lintas bulan, jangan kirim parameter bulan dari frontend.
    if bulan:
        trend_filters.append(CleanSales.bulan == bulan)

    q_trend = (
        select(
            CleanSales.bulan,
            trend_order_count.label("jumlah_order"),
            trend_item_count.label("jumlah_item"),
            trend_net_sales.label("net_sales_fake"),
            trend_total_fees.label("total_fees_fake"),
        )
        .where(*trend_filters)
        .group_by(CleanSales.bulan)
        .order_by(CleanSales.bulan.asc())
    )

    trend_rows = (await db.execute(q_trend)).all()

    trend = [
        {
            "bulan": r.bulan,
            "jumlah_order": int(r.jumlah_order or 0),
            "jumlah_item": int(r.jumlah_item or 0),
            "net_sales_fake": float(r.net_sales_fake or 0),
            "total_fees_fake": float(r.total_fees_fake or 0),
            "fee_cost": max(0.0, -float(r.total_fees_fake or 0)),
        }
        for r in trend_rows
    ]

    return {
        "bulan": bulan,
        "marketplace": marketplace,

        "jumlah_fake_order": jumlah_fake_order,
        "jumlah_fake_item": jumlah_fake_item,
        "net_sales_fake": net_sales_fake,
        "order_amount_fake": order_amount_fake,

        "total_fees_fake": total_fees_fake,
        "fake_order_fee_cost": fake_order_fee_cost,
        "platform_commission_fake": platform_commission_fake,
        "affiliate_commission_fake": affiliate_commission_fake,
        "platform_discounts_fake": platform_discounts_fake,
        "settlement_fake": settlement_fake,
        "handling_fee_fake": handling_fee_fake,
        "jumlah_fake_completed": jumlah_fake_completed,

        "top_sku": top_sku,
        "top_buyer": top_buyer,
        "trend": trend,
    }

@router.get("/fake-orders")
async def get_fake_orders(
    bulan: str | None = Query(None),
    marketplace: str | None = Query(None),
    q: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    filters = [CleanSales.is_fake_order == True]

    if bulan:
        filters.append(CleanSales.bulan == bulan)

    if marketplace:
        filters.append(CleanSales.marketplace == marketplace)

    if q and q.strip():
        keyword = f"%{q.strip()}%"
        filters.append(
            or_(
                CleanSales.order_id.ilike(keyword),
                CleanSales.buyer_username.ilike(keyword),
                CleanSales.seller_sku.ilike(keyword),
                CleanSales.product_name.ilike(keyword),
            )
        )

    total = (
        await db.execute(
            select(func.count(CleanSales.order_item_key)).where(*filters)
        )
    ).scalar_one()

    rows = (
        await db.execute(
            select(CleanSales)
            .where(*filters)
            .order_by(
                CleanSales.bulan.desc(),
                CleanSales.paid_time.desc(),
                CleanSales.order_id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()

    return {
        "total": int(total or 0),
        "limit": limit,
        "offset": offset,
        "items": [_fake_order_row(r) for r in rows],
    }

@router.get("/pending")
async def get_pending(
    bulan: str | None = Query(None),
    marketplace: str | None = Query(None),
    include_fake: bool = Query(False),
    db: AsyncSession = Depends(get_db),
):
    q = (
        select(CleanSales)
        .where(CleanSales.settlement_status == "belum_turun")
        # Case-insensitive: baris dari upload Excel manual menyimpan teks
        # mentah marketplace ("Selesai"), sementara API sync memetakannya ke
        # huruf kecil ("selesai" — TIKTOK_STATUS_MAP). Perbandingan `==`
        # huruf kecil membuat SELURUH baris hasil upload manual tak pernah
        # terhitung sebagai pending.
        .where(func.lower(CleanSales.order_status) == "selesai")
        .order_by(CleanSales.paid_time.desc())
    )

    if bulan:
        q = q.where(CleanSales.bulan == bulan)

    if marketplace:
        q = q.where(CleanSales.marketplace == marketplace)

    if not include_fake:
        q = q.where(CleanSales.is_fake_order == False)

    rows = (await db.execute(q)).scalars().all()

    return [
        {
            "order_item_key": r.order_item_key,
            "order_id": r.order_id,
            "marketplace": r.marketplace,
            "seller_sku": r.seller_sku,
            "net_sales": float(r.net_sales or 0),
            "paid_time": r.paid_time.isoformat() if r.paid_time else None,
            "bulan": r.bulan,
            "is_fake_order": bool(r.is_fake_order),
        }
        for r in rows
    ]

# Kode alasan TikTok datang sebagai kunci i18n mentah
# (`ecom_order_delivered_refund_and_return_reason_no_need_non_mall`) yang
# tidak terbaca manusia. Dipetakan ke label singkat; yang tidak dikenal
# tetap ditampilkan apa adanya setelah awalan panjangnya dipangkas, supaya
# kode baru tidak hilang diam-diam.
_LABEL_ALASAN = {
    "no_need_non_mall": "Tidak jadi butuh",
    "no_longer_needed_new": "Tidak jadi butuh",
    "not_match_description": "Tidak sesuai deskripsi",
    "wrong_product": "Barang salah kirim",
    "missing_product": "Barang kurang / hilang",
    "item_too_big_too_small": "Ukuran tidak pas",
    "quality_issue": "Masalah kualitas",
    "damaged": "Barang rusak",
    "CHANGE_MIND": "Tidak jadi butuh",
    "WRONG_ITEM": "Barang tidak sesuai",
}


def _label_alasan(kode: str | None) -> str | None:
    if not kode:
        return None
    if kode in _LABEL_ALASAN:
        return _LABEL_ALASAN[kode]
    inti = kode
    for awalan in ("ecom_order_delivered_refund_and_return_reason_",
                   "ecom_order_delivered_refund_reason_",
                   "ecom_order_refund_reason_"):
        if inti.startswith(awalan):
            inti = inti[len(awalan):]
            break
    return _LABEL_ALASAN.get(inti) or inti.replace("_", " ").capitalize()


# Alasan yang MENUDUH kondisi barang, dibedakan dari alasan netral. "Tidak
# jadi butuh" adalah hak pembeli dan bukan indikasi apa pun; "barang kurang",
# "barang salah", "tidak sesuai deskripsi" adalah klaim tentang apa yang
# dikirim — dan klaim itulah yang bisa salah atau dibuat-buat.
_ALASAN_MENUDUH = {
    "wrong_product", "missing_product", "not_match_description",
    "quality_issue", "damaged", "WRONG_ITEM",
}


def _terbaru_dulu(daftar: list[dict]) -> list[dict]:
    """Most recent return first (13 Dec 2026, owner): a recent case can still be disputed or followed up,
    an old one is history. Sorting by count kept year-old buyers on top and cut recent ones from the list.
    Stable, so the count order stays as the tie-break."""
    return sorted(daftar, key=lambda x: x["terakhir"] or "", reverse=True)


def _balik(iso: str) -> tuple:
    """Kunci urut agar tanggal ISO terbaru berada di atas.

    `sort` naik; membalik tanggal string butuh kunci yang mengecil saat
    tanggalnya membesar. Dipakai tuple dari kode karakter yang dinegasikan
    supaya tidak perlu mem-parsing tanggal hanya untuk mengurutkan.
    """
    return tuple(-ord(c) for c in iso)


def _menuduh(kode: str | None) -> bool:
    if not kode:
        return False
    return any(k in kode for k in _ALASAN_MENUDUH)


_STATUS_AKTIF = {"ACTIVATE", "ACTIVE", "NORMAL", "LIVE"}

# Status yang sudah diketahui berarti tidak tayang. Dipisah dari yang aktif
# supaya status BARU yang belum pernah terlihat bisa dikenali, bukan diam-diam
# masuk salah satu ember.
_STATUS_NONAKTIF = {
    "SELLER_DEACTIVATED", "PLATFORM_DEACTIVATED", "DEACTIVATED", "UNLIST",
    "INACTIVE", "DELETED", "BANNED", "FREEZE", "FAILED", "SUSPENDED",
    "DRAFT", "UNKNOWN", "(KOSONG)", "",
    "TIDAK_ADA",   # listing tak dikembalikan API lagi (services/snapshot_prune.py)
}


@router.get("/sinkron-stok/pratinjau")
async def pratinjau_sinkron_stok(db: AsyncSession = Depends(get_db)):
    from services.stock_sync import hitung_rencana
    try:
        return await hitung_rencana(db)
    except (ProgrammingError, OperationalError):
        await db.rollback()
        return {"status": "snapshot_belum_ada",
                "catatan": "Jalankan refresh inventory lebih dulu."}


@router.get("/cakupan-marketplace")
async def get_cakupan_marketplace(
    db: AsyncSession = Depends(get_db),
):
    from models.models import (TikTokStockSnapshot, ShopeeStockSnapshot,
                               LazadaStockSnapshot)

    sumber = [
        ("tiktok", TikTokStockSnapshot, TikTokStockSnapshot.status),
        ("shopee", ShopeeStockSnapshot, ShopeeStockSnapshot.status),
        ("lazada", LazadaStockSnapshot, LazadaStockSnapshot.status),
    ]
    produk: dict[str, dict] = {}
    ringkas_kanal: dict[str, dict] = {}
    tak_dikenal: set[str] = set()
    contoh: dict[str, list[str]] = {}
    waktu_kanal: dict[str, list[datetime]] = {}

    for nama_mp, model, _kolom_status in sumber:
        try:
            rows = (await db.execute(
                select(model.seller_sku, model.product_name,
                       model.stock_available, model.status, model.fetched_at,
                       getattr(model, {"tiktok": "tiktok_product_id", "shopee": "shopee_item_id", "lazada": "lazada_item_id"}[nama_mp]))
            )).all()
        except (ProgrammingError, OperationalError):
            await db.rollback()
            ringkas_kanal[nama_mp] = {"status": "tabel_belum_ada"}
            continue

        aktif = 0
        for sku, nama, stok, st, fetched_at, product_id in rows:
            if fetched_at:
                waktu_kanal.setdefault(nama_mp, []).append(fetched_at)
            k = _kunci_produk(sku, nama)
            if not k:
                continue
            contoh.setdefault(nama_mp, [])
            if len(contoh[nama_mp]) < 3 and sku:
                contoh[nama_mp].append(str(sku))
            e = produk.setdefault(k, {"kunci": k, "nama": nama, "kanal": {}})
            if not e["nama"] and nama:
                e["nama"] = nama
            c = e["kanal"].setdefault(nama_mp, {"varian": 0, "stok": 0, "aktif": False,
                                                "sku": set(), "id_produk": set(), "status": set()})
            if sku:
                c["sku"].add(str(sku))
            if product_id:
                c["id_produk"].add(str(product_id))
            c["status"].add(str(st or "").upper())
            c["varian"] += 1
            c["stok"] += int(stok or 0)
            # Hanya status yang DIKETAHUI aktif yang dihitung aktif.
            #
            # Sebelumnya dipakai daftar-hitam status nonaktif dengan alasan
            # "daftar putih pasti ketinggalan". Alasan itu terbalik: yang
            # ketinggalan di daftar hitam akan dianggap AKTIF, dan itulah yang
            # terjadi — `SELLER_DEACTIVATED` tidak ada di daftar sehingga 811
            # varian TikTok yang sengaja diturunkan penjual terhitung aktif,
            # membuat TikTok terbaca 1.280 aktif padahal sebenarnya 405.
            # Dengan daftar putih, status tak dikenal jatuh ke "tidak aktif"
            # dan ikut dilaporkan di `status_tak_dikenal` — salah di sisi yang
            # terlihat, bukan di sisi yang diam.
            kode = str(st or "").upper()
            if kode in _STATUS_AKTIF:
                c["aktif"] = True
                aktif += 1
            elif kode not in _STATUS_NONAKTIF:
                tak_dikenal.add(kode)
        # Rincian status wajib: "tidak aktif" bisa berarti sengaja diturunkan,
        # dihapus, atau diblokir platform — tiga hal dengan tindakan yang
        # berbeda total. Satu angka agregat menyembunyikan perbedaan itu.
        rinci: dict[str, int] = {}
        for _sku, _nm, _stk, st, _fetched, _id in rows:
            kunci = str(st or "(kosong)").upper()
            rinci[kunci] = rinci.get(kunci, 0) + 1
        ringkas_kanal[nama_mp] = {
            "status": "ok", "baris": len(rows), "varian_aktif": aktif,
            "per_status": dict(sorted(rinci.items(), key=lambda x: -x[1])),
            "snapshot_terbaru": max(waktu_kanal[nama_mp]).isoformat() if waktu_kanal.get(nama_mp) else None,
        }

    hadir = {m for m, v in ringkas_kanal.items() if v.get("status") == "ok"}
    celah = []
    for e in produk.values():
        ada = {m for m, c in e["kanal"].items() if c["aktif"]}
        kurang = sorted(hadir - ada)
        if not kurang or not ada:
            continue
        # "Belum ada" dan "ada tapi nonaktif" menuntut tindakan yang BERBEDA
        # TOTAL: yang satu dibuatkan listing baru, yang satunya cukup
        # diaktifkan kembali. Dulu keduanya dilaporkan sama, dan itu nyaris
        # membuat listing kembar — Kana dilaporkan "belum ada di Shopee"
        # padahal listingnya ada sejak Agustus 2024, hanya dinonaktifkan.
        # Yang menangkapnya hanya deteksi duplikat Shopee sendiri.
        nonaktif = sorted(m for m in kurang if m in e["kanal"])
        benar_benar_kosong = sorted(m for m in kurang if m not in e["kanal"])
        celah.append({
            "produk": e["nama"],
            "kunci": e["kunci"],
            "ada_di": sorted(ada),
            "belum_di": benar_benar_kosong,
            "nonaktif_di": nonaktif,
            "tindakan": ("aktifkan kembali" if nonaktif and not benar_benar_kosong
                         else "buat listing" if benar_benar_kosong and not nonaktif
                         else "campuran"),
            "stok_tersedia": sum(c["stok"] for m, c in e["kanal"].items() if c["aktif"]),
        })
    # Stok terbesar lebih dulu: itu modal yang sudah dibeli tapi hanya
    # dipajang di sebagian etalase.
    celah.sort(key=lambda x: -x["stok_tersedia"])

    sumber_lengkap = all(ringkas_kanal.get(m, {}).get("status") == "ok"
                         and ringkas_kanal[m].get("baris")
                         and ringkas_kanal[m].get("snapshot_terbaru") for m in ("tiktok", "lazada"))
    snapshot_lama = []
    if sumber_lengkap:
        for mp in ("tiktok", "lazada"):
            terakhir = max(waktu_kanal[mp])
            if terakhir.tzinfo is None:
                terakhir = terakhir.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) - terakhir > timedelta(hours=24):
                snapshot_lama.append(mp)
    kandidat_lazada = []
    if sumber_lengkap:
        for e in produk.values():
            asal = e["kanal"].get("tiktok")
            target = e["kanal"].get("lazada")
            if not asal or not asal["aktif"] or (target and target["aktif"]):
                continue
            kandidat_lazada.append({
                "produk": e["nama"], "kunci": e["kunci"],
                "sku_tiktok": sorted(asal["sku"]), "id_tiktok": sorted(asal["id_produk"]),
                "sku_lazada": sorted(target["sku"]) if target else [],
                "status_lazada": sorted(target["status"]) if target else [],
                "id_lazada": sorted(target["id_produk"]) if target else [],
                "indikasi": ("status_tidak_dikenal" if target and any(s in {"", "UNKNOWN", "(KOSONG)"} or s not in _STATUS_AKTIF | _STATUS_NONAKTIF for s in target["status"])
                             else "ada_tidak_aktif" if target else "belum_tercocok"),
                "sumber_ambigu": len(asal["id_produk"]) != 1,
            })
        kandidat_lazada.sort(key=lambda item: (item["produk"] or "", item["kunci"]))

    return {
        "kanal": ringkas_kanal,
        "status_tak_dikenal": sorted(tak_dikenal),
        "produk_terdeteksi": len(produk),
        "produk_belum_lengkap": len(celah),
        "perlu_dibuat": sum(1 for c in celah if c["belum_di"]),
        "perlu_diaktifkan": sum(1 for c in celah if c["nonaktif_di"]),
        "celah": celah[:80],
        "contoh_pencocokan": contoh,
        "lazada_kandidat": {"data_tersedia": bool(sumber_lengkap), "snapshot_lama": snapshot_lama, "items": kandidat_lazada},
        "catatan": ("Kunci produk diambil dari bagian seller_sku sebelum tanda "
                    "hubung pertama. Periksa `contoh_pencocokan`: kalau pola "
                    "SKU antar kanal berbeda, daftar celah ini tidak sahih."),
    }


@router.get("/rasio-settlement")
async def rasio_settlement(
    db: AsyncSession = Depends(get_db),
):
    """Berapa persen omzet yang benar-benar cair, dipecah per metode bayar
    dan per lama kirim — HANYA BACA.

    Rasio 76,1% yang selama ini dipakai adalah rata-rata SEMUA metode
    pembayaran digabung. Kalau COD atau paylater memang memotong lebih
    banyak, perbedaan itu tersembunyi di dalam rata-rata — dan keputusan
    harga dibuat di atas angka yang salah untuk sebagian pesanan.

    Pre-order dipisahkan lewat LAMA KIRIM (`shipped_time` − `paid_time`),
    bukan lewat flag pre-order: flag itu milik listing, bukan pesanan, dan
    tidak tersimpan. Pesanan yang baru berangkat belasan hari setelah dibayar
    adalah pre-order apa pun yang tertulis di listingnya.
    """
    from sqlalchemy import case as _case
    from services.status_pesanan import STATUS_BUCKET

    # Rasio hanya sahih untuk baris yang settlement-nya sudah turun; baris
    # belum_turun punya settlement_amount 0 dan akan menyeret rasio ke bawah
    # seolah-olah feenya 100%.
    dasar = [CleanSales.settlement_status == "lunas",
             CleanSales.net_sales > 0,
             CleanSales.is_fake_order.is_not(True)]

    rows = (await db.execute(
        select(CleanSales.marketplace,
               CleanSales.payment_method,
               func.count().label("n"),
               func.sum(CleanSales.net_sales).label("net"),
               func.sum(CleanSales.settlement_amount).label("settle"))
        .where(*dasar)
        .group_by(CleanSales.marketplace, CleanSales.payment_method)
    )).all()

    per_bayar = []
    for r in rows:
        net = float(r.net or 0)
        if net <= 0:
            continue
        per_bayar.append({
            "marketplace": r.marketplace,
            "pembayaran": r.payment_method or "(tidak tercatat)",
            "baris": int(r.n or 0),
            "net_sales": round(net),
            "settlement": round(float(r.settle or 0)),
            "masuk_pct": round(float(r.settle or 0) / net * 100, 1),
        })
    per_bayar.sort(key=lambda x: -x["net_sales"])

    lama = func.extract("epoch", CleanSales.shipped_time - CleanSales.paid_time) / 86400.0
    ember = _case(
        (lama < 3, "0-2 hari (biasa)"),
        (lama < 6, "3-5 hari"),
        (lama < 11, "6-10 hari"),
        (lama < 21, "11-20 hari (pre-order)"),
        else_="> 20 hari",
    )
    rows2 = (await db.execute(
        select(CleanSales.marketplace, ember.label("ember"),
               func.count().label("n"),
               func.sum(CleanSales.net_sales).label("net"),
               func.sum(CleanSales.settlement_amount).label("settle"))
        .where(*dasar, CleanSales.shipped_time.isnot(None),
               CleanSales.paid_time.isnot(None))
        .group_by(CleanSales.marketplace, ember)
    )).all()
    per_lama = []
    for r in rows2:
        net = float(r.net or 0)
        if net <= 0:
            continue
        per_lama.append({
            "marketplace": r.marketplace,
            "lama_kirim": r.ember,
            "baris": int(r.n or 0),
            "net_sales": round(net),
            "settlement": round(float(r.settle or 0)),
            "masuk_pct": round(float(r.settle or 0) / net * 100, 1),
        })
    per_lama.sort(key=lambda x: (x["marketplace"], -x["net_sales"]))

    # Tingkat pembatalan per metode bayar — dihitung atas SEMUA pesanan,
    # bukan hanya yang lunas: pesanan batal tidak pernah lunas, jadi
    # menghitungnya dari baris lunas saja akan selalu menjawab nol.
    rows3 = (await db.execute(
        select(CleanSales.payment_method,
               func.count(func.distinct(CleanSales.order_id)).label("n"),
               func.count(func.distinct(
                   _case((STATUS_BUCKET == "dibatalkan", CleanSales.order_id))
               )).label("batal"))
        .where(CleanSales.is_fake_order.is_not(True))
        .group_by(CleanSales.payment_method)
    )).all()
    batal = [{"pembayaran": r.payment_method or "(tidak tercatat)",
              "pesanan": int(r.n or 0), "dibatalkan": int(r.batal or 0),
              "batal_pct": round(float(r.batal or 0) / r.n * 100, 1) if r.n else 0.0}
             for r in rows3 if (r.n or 0) >= 10]
    batal.sort(key=lambda x: -x["pesanan"])

    return {"per_metode_bayar": per_bayar, "per_lama_kirim": per_lama,
            "pembatalan": batal,
            "catatan": ("Rasio dihitung HANYA dari baris settlement_status='lunas'. "
                        "Baris belum_turun bersettlement 0 dan akan membuat rasio "
                        "tampak jauh lebih buruk dari kenyataan.")}


@router.get("/retur-bukti")
async def get_retur_bukti(
    hanya_sudah_sampai: bool = Query(False),
    hanya_perlu_sanggah: bool = Query(False),
    min_tanda: int = Query(0, ge=0, le=5,
                           description="hanya retur dengan >= N tanda"),
    marketplace: str | None = Query(None, description="tiktok | shopee"),
    order_id: str | None = Query(None, max_length=64, description="satu pesanan (dipakai Scan Resi)"),
    db: AsyncSession = Depends(get_db),
):
    # Tabel ini datang dari migrasi 044 yang dijalankan manual. Selama belum
    # dijalankan, balas empty-state yang MENJELASKAN — bukan 500. Halaman yang
    # menampilkan "Internal Server Error" tidak memberi tahu apa pun tentang
    # apa yang harus dilakukan.
    try:
        q = select(ReturnRequest).order_by(ReturnRequest.create_time.desc().nullslast())
        if order_id:
            q = q.where(ReturnRequest.order_id == order_id.strip())
        rows = (await db.execute(q)).scalars().all()
    except (ProgrammingError, OperationalError):
        await db.rollback()
        return {"total": 0, "retur": [], "butuh_migrasi": True,
                "catatan": ("Tabel `return_requests` belum ada. Jalankan "
                            "backend/db/migrations/044_return_requests.sql "
                            "lewat konsol Neon, lalu tarik data retur.")}
    if not rows:
        return {"total": 0, "retur": [],
                "catatan": ("Belum ada data. Jalankan POST "
                            "/api/shopee/write/retur/sync lebih dulu.")}

    oid = [r.order_id for r in rows if r.order_id]
    kirim = {
        o: d for o, d in (await db.execute(
            select(CleanSales.order_id, func.max(CleanSales.delivered_time))
            .where(CleanSales.order_id.in_(oid)).group_by(CleanSales.order_id)
        )).all()
    } if oid else {}
    rugi = {
        o: float(k or 0) for o, k in (await db.execute(
            select(ReturnLosses.order_id, func.sum(ReturnLosses.kerugian_total))
            .where(ReturnLosses.order_id.in_(oid)).group_by(ReturnLosses.order_id)
        )).all()
    } if oid else {}

    konteks = {
        o: (ak, pk, jam) for o, ak, pk, jam in (await db.execute(
            select(CleanSales.order_id,
                   func.max(CleanSales.address_key),
                   func.max(CleanSales.buyer_username),
                   func.max(func.extract("hour",
                            func.timezone("Asia/Jakarta", CleanSales.paid_time))))
            .where(CleanSales.order_id.in_(oid)).group_by(CleanSales.order_id)
        )).all()
    } if oid else {}

    dipesan = {
        o: t for o, t in (await db.execute(
            select(CleanSales.order_id, func.max(CleanSales.paid_time))
            .where(CleanSales.order_id.in_(oid)).group_by(CleanSales.order_id)
        )).all()
    } if oid else {}

    # Alamat & pembeli yang muncul di LEBIH DARI SATU retur. Dihitung atas
    # seluruh daftar retur, bukan per baris — satu alamat yang dua kali
    # mengajukan retur jauh lebih berarti daripada satu alamat yang sekadar
    # sering memesan.
    konteks_kota = {
        o: kota for o, kota in (await db.execute(
            select(CleanSales.order_id, func.max(CleanSales.city))
            .where(CleanSales.order_id.in_(oid)).group_by(CleanSales.order_id)
        )).all()
    } if oid else {}

    from collections import Counter
    hit_alamat: Counter = Counter()
    hit_pembeli: Counter = Counter()
    for r in rows:
        ak, pk, _ = konteks.get(r.order_id, (None, None, None))
        if ak:
            hit_alamat[ak] += 1
        if pk:
            hit_pembeli[pk] += 1

    try:
        fraud = {(m, sn): c for m, sn, c in (await db.execute(
            _sql("select marketplace, return_sn, coalesce(catatan,'') from retur_fraud_tanda"))).all()}
    except (ProgrammingError, OperationalError):
        await db.rollback()
        fraud = {}

    wib = timezone(timedelta(hours=7))
    sekarang = datetime.now(wib)
    keluar = []
    for r in rows:
        sampai = kirim.get(r.order_id)
        sisa = None
        if r.seller_due_date:
            sisa = round((r.seller_due_date.astimezone(wib) - sekarang).total_seconds() / 86400, 1)
        if hanya_sudah_sampai and not sampai:
            continue
        if hanya_perlu_sanggah and (sisa is None or sisa < 0):
            continue

        # Tanda = fakta yang bisa diperiksa sendiri, BUKAN skor. Angka 0-100
        # tidak bisa ditindaklanjuti karena tidak pernah jelas apa yang
        # sebenarnya terjadi pada satu pesanan; daftar tanda menyebutkan
        # persis apa yang janggal, dan penilaian akhirnya tetap di tangan
        # manusia.
        ak, pk, jam_pesan = konteks.get(r.order_id, (None, None, None))
        tanda: list[str] = []
        if sampai:
            tanda.append("barang sudah diterima")
        if _menuduh(r.reason):
            tanda.append("klaim soal kondisi barang")
        if _menuduh(r.reason) and not (r.images or []):
            # Hanya berarti kalau klaimnya tentang barang. Retur "tidak jadi
            # butuh" memang tidak perlu foto, jadi menandainya hanya bising.
            tanda.append("tanpa foto bukti")
        # Alamat dan pembeli hampir selalu beriringan di data ini (satu
        # alamat = satu akun), sehingga menandai keduanya berarti menghitung
        # SATU fakta dua kali dan menggelembungkan peringkat. Digabung kalau
        # jumlahnya sama; dipisah hanya kalau benar-benar berbeda — dan
        # perbedaan itu sendiri justru yang menarik (satu alamat dipakai
        # beberapa akun, atau sebaliknya).
        n_ak = hit_alamat.get(ak, 0) if ak else 0
        n_pk = hit_pembeli.get(pk, 0) if pk else 0
        if n_ak > 1 and n_ak == n_pk:
            tanda.append(f"alamat & pembeli ini {n_ak}x retur")
        else:
            if n_ak > 1:
                tanda.append(f"alamat ini {n_ak}x retur")
            if n_pk > 1:
                tanda.append(f"pembeli ini {n_pk}x retur")
        if jam_pesan is not None and int(jam_pesan) <= 3:
            tanda.append("dipesan jam 00-03")

        if min_tanda and len(tanda) < min_tanda:
            continue
        if marketplace and (r.marketplace or "") != marketplace:
            continue
        keluar.append({
            "fraud": (r.marketplace, r.return_sn) in fraud,
            "fraud_catatan": fraud.get((r.marketplace, r.return_sn)),
            "return_sn": r.return_sn,
            "order_id": r.order_id,
            "marketplace": r.marketplace,
            "status": r.status,
            "alasan_kode": r.reason,
            "alasan_label": _label_alasan(r.reason),
            "tanda": tanda,
            "jumlah_tanda": len(tanda),
            "alasan_tulisan": r.text_reason,
            "refund_amount": float(r.refund_amount or 0),
            "kerugian_tercatat": rugi.get(r.order_id),
            "buyer_username": r.buyer_username,
            "kota": (konteks_kota.get(r.order_id) if r.order_id else None),
            "produk": r.product_name,
            "foto_pembeli": r.images or [],
            "video_pembeli": r.buyer_videos or [],
            "foto_produk_asli": r.product_images or [],
            "barang_sudah_sampai": bool(sampai),
            "diterima_oleh": ((r.raw or {}).get("_pengiriman") or {}).get("keterangan"),
            "resi_retur": resi_retur(r.raw) or None,
            # Riwayat sengketa hanya dipunyai TikTok; Shopee memberi foto.
            # Keduanya bukti, bentuknya saja berbeda.
            "riwayat": [{
                "event": e.get("event"),
                "role": e.get("role"),
                "keterangan": e.get("description"),
                "alasan": e.get("reason_text"),
                "waktu": e.get("create_time"),
            } for e in ((r.raw or {}).get("_riwayat") or [])][:8],
            "delivered_time": sampai.isoformat() if sampai else None,
            "status_sanggahan": r.seller_proof_status,
            "tenggat_sanggah": r.seller_due_date.isoformat() if r.seller_due_date else None,
            "sisa_hari_sanggah": sisa,
            "create_time": ((r.create_time or dipesan.get(r.order_id)).isoformat()
                            if (r.create_time or dipesan.get(r.order_id)) else None),
        })

    # Urutan: yang masih BISA disanggah lebih dulu, lalu TERBARU di atas.
    # Tenggat sanggahan dihitung dari tanggal retur, jadi yang terbaru itulah
    # yang masih punya sisa waktu — mengurutkannya dari yang terbaru membuat
    # kasus yang masih bisa diselamatkan muncul lebih dulu. Jumlah tanda
    # dipakai hanya sebagai pemutus seri, bukan pengurut utama: retur
    # bertanda banyak tapi tenggatnya sudah lewat tidak bisa ditindak lagi,
    # jadi menaruhnya di atas hanya menunda yang masih sempat ditangani.
    def urut(x):
        s = x["sisa_hari_sanggah"]
        masih = 0 if (s is not None and s >= 0) else 1
        waktu = x["create_time"] or ""
        return (masih, waktu == "", _balik(waktu), -x["jumlah_tanda"])
    keluar.sort(key=urut)

    # Alamat yang paling sering meretur, beserta BERAPA AKUN BERBEDA yang
    # memakainya. Satu alamat dengan banyak retur dari satu akun masih bisa
    # jelasan biasa (pelanggan rewel); banyak retur dari akun BERBEDA di
    # alamat yang sama adalah bentuk yang sulit dijelaskan selain disengaja.
    per_alamat: dict[str, dict] = {}
    for k in keluar:
        ak, pk, _ = konteks.get(k["order_id"], (None, None, None))
        if not ak:
            continue
        e = per_alamat.setdefault(ak, {"alamat_key": ak, "kasus": 0, "akun": set(),
                                       "rugi": 0.0, "kota": k.get("kota"),
                                       "mp": set(), "terakhir": None})
        e["kasus"] += 1
        if k["create_time"] and (e["terakhir"] is None or k["create_time"] > e["terakhir"]):
            e["terakhir"] = k["create_time"]
        if k.get("marketplace"):
            e["mp"].add(k["marketplace"])
        e["rugi"] += float(k["kerugian_tercatat"] or k["refund_amount"] or 0)
        if pk:
            e["akun"].add(pk)
    alamat_teratas = _terbaru_dulu(sorted(
        ({"alamat_key": v["alamat_key"], "kasus": v["kasus"],
          "akun_berbeda": len(v["akun"]), "rugi": round(v["rugi"], 2),
          "kota": v["kota"], "marketplace": sorted(v["mp"]), "terakhir": v["terakhir"]}
         for v in per_alamat.values() if v["kasus"] > 1),
        key=lambda x: (-x["kasus"], -x["rugi"]),
    ))[:10]

    per_pembeli: dict[str, dict] = {}
    for r in rows:
        ak, pk, _ = konteks.get(r.order_id, (None, None, None))
        nama = pk or r.buyer_username
        if not nama:
            continue
        e = per_pembeli.setdefault(nama, {"pembeli": nama, "kasus": 0, "sampai": 0,
                                          "klaim_barang": 0, "rugi": 0.0, "terakhir": None,
                                          "kota": None, "mp": set()})
        e["kasus"] += 1
        e["fraud"] = e.get("fraud", 0) + (1 if (r.marketplace, r.return_sn) in fraud else 0)
        e["mp"].add(r.marketplace)
        e["sampai"] += 1 if kirim.get(r.order_id) else 0
        e["klaim_barang"] += 1 if _menuduh(r.reason) else 0
        e["rugi"] += rugi.get(r.order_id) or float(r.refund_amount or 0)
        t = r.create_time or dipesan.get(r.order_id)
        if t and (e["terakhir"] is None or t.isoformat() > e["terakhir"]):
            e["terakhir"] = t.isoformat()
        e["kota"] = e["kota"] or konteks_kota.get(r.order_id)
    pembeli_berulang = _terbaru_dulu(sorted(
        ({"pembeli": v["pembeli"], "kasus": v["kasus"], "barang_sampai": v["sampai"],
          "klaim_barang": v["klaim_barang"], "fraud": v.get("fraud", 0), "rugi": round(v["rugi"], 2), "kota": v["kota"],
          "marketplace": sorted(m for m in v["mp"] if m),
          "terakhir": v["terakhir"]}
         for v in per_pembeli.values() if v["kasus"] > 1),
        key=lambda x: (-x["kasus"], -x["barang_sampai"], -x["rugi"]),
    ))[:15]

    return {
        "total": len(keluar),
        "pembeli_berulang": pembeli_berulang,
        # Dihitung dari baris yang LOLOS saringan, bukan dari seluruh tabel —
        # kalau tidak, angkanya tidak cocok dengan yang terlihat di layar.
        "per_marketplace": {
            m: sum(1 for k in keluar if k["marketplace"] == m)
            for m in sorted({k["marketplace"] for k in keluar if k["marketplace"]})
        },
        "alamat_teratas": alamat_teratas,
        "tanpa_foto_bukti": sum(1 for k in keluar if not k["foto_pembeli"]),
        "sudah_sampai_lalu_diretur": sum(1 for k in keluar if k["barang_sudah_sampai"]),
        "masih_bisa_disanggah": sum(1 for k in keluar
                                    if k["sisa_hari_sanggah"] is not None
                                    and k["sisa_hari_sanggah"] >= 0),
        "ditandai_fraud": sum(1 for k in keluar if k["fraud"]),
        "bertanda_2_plus": sum(1 for k in keluar if k["jumlah_tanda"] >= 2),
        "bertanda_3_plus": sum(1 for k in keluar if k["jumlah_tanda"] >= 3),
        "retur": keluar,
        "catatan": ("`tanda` adalah fakta yang bisa diperiksa sendiri, bukan "
                    "skor dan bukan tuduhan. Banyak tanda berarti layak "
                    "diperiksa lebih dulu, bukan berarti pembelinya curang."),
    }


class FraudIn(BaseModel):
    marketplace: str
    return_sn: str
    fraud: bool = True
    catatan: str | None = None


@router.post("/retur-bukti/fraud", dependencies=[Depends(require_role("superadmin", "staff"))])
async def tandai_retur_fraud(body: FraudIn, db: AsyncSession = Depends(get_db),
                             user=Depends(get_current_user)):
    if not body.fraud:
        await db.execute(_sql("delete from retur_fraud_tanda where marketplace=:m and return_sn=:s"),
                         {"m": body.marketplace, "s": body.return_sn})
    else:
        r = (await db.execute(select(ReturnRequest).where(
            ReturnRequest.marketplace == body.marketplace,
            ReturnRequest.return_sn == body.return_sn))).scalars().first()
        if not r:
            from fastapi import HTTPException
            raise HTTPException(404, "Retur tidak ditemukan")
        await db.execute(_sql(
            "insert into retur_fraud_tanda (marketplace, return_sn, order_id, pembeli, catatan, ditandai_oleh) "
            "values (:m,:s,:o,:p,:c,:u) on conflict (marketplace, return_sn) do update "
            "set catatan=excluded.catatan, ditandai_oleh=excluded.ditandai_oleh, ditandai_at=now()"),
            {"m": body.marketplace, "s": body.return_sn, "o": r.order_id, "p": r.buyer_username,
             "c": (body.catatan or "")[:500] or None, "u": getattr(user, "username", None)})
    await db.commit()
    return {"ok": True, "fraud": body.fraud}


@router.get("/retur-setelah-sampai")
async def get_retur_setelah_sampai(
    bulan: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Pesanan yang barangnya SUDAH SAMPAI lalu direfund penuh.

    Ini kerugian ganda — barang lepas DAN uang dikembalikan — dan bentuknya
    persis pola penyalahgunaan yang berulang: barang diterima di suatu
    alamat, lalu pembelian dibatalkan/diretur sehingga penjual kehilangan
    dua-duanya.

    Disajikan sebagai DAFTAR FAKTA, bukan skor. `delivered_time` terisi dan
    refund penuh adalah dua kejadian yang tercatat, bukan dugaan — berbeda
    dari skor risiko 0-100 yang tidak bisa ditindaklanjuti karena tidak
    pernah jelas apa yang sebenarnya terjadi pada satu pesanan.

    Yang BELUM bisa dijawab dari sini: alasan retur dan foto bukti pembeli.
    Keduanya tidak tersimpan di `return_losses` dan belum pernah diambil dari
    API mana pun — lihat `/api/tiktok/sync/probe-retur` dan
    `/api/shopee/write/probe-retur`. Tanpa itu penilaian "bukti fotonya tidak
    sesuai" tetap harus dilakukan manual.

    Catatan pengukuran, supaya tidak dibangun di atas dugaan yang salah: pada
    data sampai Mei 2026, dari 32 kasus seperti ini hanya 1 yang dipesan jam
    00-03 (3,1%) sementara baseline seluruh order 2,3% — jadi jam malam
    BUKAN penyaring yang berguna. Pemakaian ulang alamat oleh akun pembeli
    berbeda juga 0 dari 32. Dua-duanya tetap ditampilkan sebagai kolom
    konteks, tapi tidak dipakai untuk menuduh.
    """
    # Kolom dipilih eksplisit, bukan entitas penuh: `select(CleanSales)`
    # menarik ~70 kolom per baris padahal yang dipakai sembilan.
    q = (
        select(
            ReturnLosses.order_id, ReturnLosses.bulan, ReturnLosses.marketplace,
            ReturnLosses.tipe_retur, ReturnLosses.seller_sku,
            ReturnLosses.kerugian_total, ReturnLosses.refund_subtotal,
            CleanSales.product_name, CleanSales.quantity,
            CleanSales.buyer_username, CleanSales.recipient_name,
            CleanSales.city, CleanSales.province, CleanSales.address_key,
            CleanSales.delivered_time, CleanSales.paid_time,
        )
        .join(CleanSales, CleanSales.order_id == ReturnLosses.order_id)
        .where(CleanSales.delivered_time.isnot(None))
        .order_by(ReturnLosses.bulan.desc(), ReturnLosses.kerugian_total.desc())
    )
    if bulan:
        q = q.where(ReturnLosses.bulan == bulan)
    rows = (await db.execute(q)).all()

    # Pemakaian alamat dihitung atas SELURUH riwayat, bukan hanya baris retur —
    # alamat yang dipakai ulang hanya berarti kalau pembandingnya semua order.
    pakai = {
        ak: (n_ord, n_buy)
        for ak, n_ord, n_buy in (await db.execute(
            select(CleanSales.address_key,
                   func.count(distinct(CleanSales.order_id)),
                   func.count(distinct(CleanSales.buyer_username)))
            .where(CleanSales.address_key.isnot(None), CleanSales.address_key != "")
            .group_by(CleanSales.address_key)
        )).all()
    }

    kasus, terlihat = [], set()
    per_alamat: dict[str, dict] = {}
    rugi_total = 0.0
    for b in rows:
        if b.order_id in terlihat:
            continue
        terlihat.add(b.order_id)
        rugi = float(b.kerugian_total or 0)
        rugi_total += rugi
        n_ord, n_buy = pakai.get(b.address_key or "", (0, 0))
        jam = None
        if b.paid_time:
            jam = int(b.paid_time.astimezone(timezone(timedelta(hours=7))).hour)
        kasus.append({
            "order_id": b.order_id,
            "bulan": b.bulan,
            "marketplace": b.marketplace,
            "tipe_retur": b.tipe_retur,
            "produk": b.product_name,
            "seller_sku": b.seller_sku,
            "qty": int(b.quantity or 0),
            "kerugian_total": rugi,
            "refund_subtotal": float(b.refund_subtotal or 0),
            "buyer_username": b.buyer_username,
            "recipient_name": b.recipient_name,
            "kota": b.city,
            "provinsi": b.province,
            "delivered_time": b.delivered_time.isoformat() if b.delivered_time else None,
            "paid_time": b.paid_time.isoformat() if b.paid_time else None,
            "jam_pesan_wib": jam,
            "alamat_dipakai_order": n_ord,
            "alamat_dipakai_akun_berbeda": n_buy,
        })
        ak = b.address_key or ""
        if ak:
            e = per_alamat.setdefault(ak, {"address_key": ak, "kasus": 0,
                                           "rugi": 0.0, "kota": b.city,
                                           "akun": set()})
            e["kasus"] += 1
            e["rugi"] += rugi
            if b.buyer_username:
                e["akun"].add(b.buyer_username)

    # Alamat yang muncul lebih dari sekali DI DAFTAR INI — satu alamat dengan
    # dua kasus retur-setelah-sampai jauh lebih berarti daripada satu alamat
    # yang sekadar sering memesan. Diagregasi di dalam loop dedup di atas:
    # men-zip `kasus` dengan `rows` salah pasangan begitu ada order_id
    # duplikat yang dilewati, sehingga kerugian menempel ke alamat yang salah.
    berulang = sorted(
        ({**v, "akun": len(v["akun"]), "rugi": round(v["rugi"], 2)}
         for v in per_alamat.values() if v["kasus"] > 1),
        key=lambda x: -x["rugi"],
    )

    # Sebaran jam DAN pembandingnya dihitung dari basis data yang SAMA.
    # Tanpa baseline, "14 kasus dipesan jam 00-03" tidak bisa ditafsirkan:
    # bisa berarti jam malam berisiko, bisa juga berarti toko ini memang
    # banyak order jam malam. Yang berarti hanya selisihnya terhadap
    # proporsi seluruh order — dan baseline itu harus berasal dari data yang
    # sama, bukan dari salinan lama.
    jam_kasus = [k["jam_pesan_wib"] for k in kasus if k["jam_pesan_wib"] is not None]
    malam_kasus = sum(1 for j in jam_kasus if j <= 3)
    semua_order, semua_malam = (await db.execute(
        select(func.count(distinct(CleanSales.order_id)),
               func.count(distinct(CleanSales.order_id)).filter(
                   func.extract("hour", func.timezone("Asia/Jakarta",
                                                      CleanSales.paid_time)) <= 3))
        .where(CleanSales.paid_time.isnot(None))
    )).one()
    p_kasus = (malam_kasus / len(jam_kasus) * 100) if jam_kasus else 0.0
    p_semua = (semua_malam / semua_order * 100) if semua_order else 0.0

    return {
        "ringkas": {
            "kasus": len(kasus),
            "kerugian_total": round(rugi_total, 2),
            "alamat_berulang": len(berulang),
        },
        "sebaran_jam": {
            "kasus_jam_00_03": malam_kasus,
            "kasus_total": len(jam_kasus),
            "persen_kasus": round(p_kasus, 1),
            "semua_order_jam_00_03": semua_malam,
            "semua_order_total": semua_order,
            "persen_baseline": round(p_semua, 1),
            "pengayaan_kali": round(p_kasus / p_semua, 1) if p_semua else None,
        },
        "alamat_berulang": berulang,
        "kasus": kasus,
        "catatan": ("Daftar ini FAKTA (barang tercatat sampai + refund), bukan "
                    "tuduhan. Pembeda retur jujur vs penyalahgunaan adalah "
                    "alasan retur dan foto bukti, yang belum tersimpan."),
    }


@router.get("/penjualan-hari-ini")
async def get_penjualan_hari_ini(
    hari: int = Query(1, ge=1, le=31, description="1 = hari ini saja"),
    include_fake: bool = Query(False),
    db: AsyncSession = Depends(get_db),
):
    """Total penjualan hari ini dari SEMUA marketplace, lunas maupun belum.

    Laporan laba hanya memuat yang sudah settle, sehingga penjualan hari ini
    nyaris tidak terlihat — padahal itu yang ingin dilihat tiap hari. Di sini
    semuanya dihitung: yang sudah cair, yang masih berjalan, dan yang batal
    dipisahkan supaya tidak saling menutupi.

    Tiap marketplace membawa `terakhir_masuk` sendiri. Tanpa itu, nol pada
    satu kanal tidak bisa dibedakan antara "belum ada penjualan" dan "belum
    disinkronkan" — dan dua hal itu menuntut tindakan yang berlawanan.
    """
    wib = timezone(timedelta(hours=7))
    hari_wib = func.date(func.timezone("Asia/Jakarta", CleanSales.paid_time))
    # Tanggal dihitung di Python, bukan lewat aritmetika interval SQL.
    # Keduanya sama-sama benar, tapi yang di Python memakai "hari ini menurut
    # WIB" yang sama dengan yang dilaporkan ke pengguna — sehingga batas
    # rentang tidak bisa bergeser dari tanggal yang tertulis di hasil.
    hari_ini = datetime.now(wib).date()
    awal = hari_ini - timedelta(days=hari - 1)
    syarat = [hari_wib >= awal, hari_wib <= hari_ini]

    if not include_fake:
        syarat.append(CleanSales.is_fake_order == False)  # noqa: E712

    rows = (await db.execute(
        select(CleanSales.marketplace, CleanSales.order_id, CleanSales.quantity,
               CleanSales.net_sales, CleanSales.settlement_amount,
               CleanSales.order_status, CleanSales.settlement_status,
               CleanSales.product_name, CleanSales.seller_sku,
               CleanSales.paid_time)
        .where(*syarat)
    )).all()

    # Kapan tiap kanal terakhir BERHASIL disinkronkan. Ini yang menentukan
    # apakah nol berarti "belum diperiksa".
    #
    # Sebelumnya dipakai tanggal pesanan terbaru sebagai penanda kesegaran.
    # Itu keliru dan menghasilkan alarm palsu: Lazada ditandai "tertinggal"
    # sejak 6 Juni padahal sinkron setiap dua jam dan memang menemukan nol
    # pesanan. Tanggal pesanan menjawab "kapan terakhir ada penjualan",
    # bukan "kapan terakhir diperiksa" — dua pertanyaan berbeda yang justru
    # harus dipisahkan di sini.
    from models.models import ApiSyncLog
    sync_terakhir = {
        m: t for m, t in (await db.execute(
            select(ApiSyncLog.marketplace, func.max(ApiSyncLog.finished_at))
            .where(ApiSyncLog.status == "success")
            .group_by(ApiSyncLog.marketplace)
        )).all()
    }

    segar = {
        m: t for m, t in (await db.execute(
            select(CleanSales.marketplace,
                   func.max(func.timezone("Asia/Jakarta", CleanSales.paid_time)))
            .group_by(CleanSales.marketplace)
        )).all()
    }

    per_mp: dict[str, dict] = {}
    produk: dict[str, dict] = {}
    for r in rows:
        mp = r.marketplace or "?"
        batal = "batal" in str(r.order_status or "").lower()
        e = per_mp.setdefault(mp, {"order": set(), "item": 0, "omzet": 0.0,
                                   "settlement": 0.0, "batal_order": set(),
                                   "batal_nilai": 0.0, "lunas_order": set()})
        if batal:
            e["batal_order"].add(r.order_id)
            e["batal_nilai"] += float(r.net_sales or 0)
            continue
        e["order"].add(r.order_id)
        e["item"] += int(r.quantity or 0)
        e["omzet"] += float(r.net_sales or 0)
        e["settlement"] += float(r.settlement_amount or 0)
        if str(r.settlement_status or "") == "lunas":
            e["lunas_order"].add(r.order_id)

        k = r.seller_sku or r.product_name or "?"
        p = produk.setdefault(k, {"sku": r.seller_sku, "produk": r.product_name,
                                  "qty": 0, "omzet": 0.0,
                                  "marketplace": set()})
        p["qty"] += int(r.quantity or 0)
        p["omzet"] += float(r.net_sales or 0)
        p["marketplace"].add(mp)

    # Kanal yang TIDAK punya penjualan hari ini tetap ditampilkan dengan nol.
    # Kalau dihilangkan, penanda kesegaran ikut lenyap justru pada kanal yang
    # paling perlu diperiksa — dan nol yang tak terlihat terbaca sebagai
    # "tidak ada masalah" alih-alih "tidak ada data".
    for mp in set(segar) | set(sync_terakhir):
        per_mp.setdefault(mp, {"order": set(), "item": 0, "omzet": 0.0,
                               "settlement": 0.0, "batal_order": set(),
                               "batal_nilai": 0.0, "lunas_order": set()})

    ringkas = []
    for mp, e in sorted(per_mp.items(), key=lambda x: -x[1]["omzet"]):
        ringkas.append({
            "marketplace": mp,
            "order": len(e["order"]),
            "item": e["item"],
            "omzet": round(e["omzet"], 2),
            "sudah_lunas_order": len(e["lunas_order"]),
            "settlement_masuk": round(e["settlement"], 2),
            "order_batal": len(e["batal_order"]),
            "nilai_batal": round(e["batal_nilai"], 2),
            "pesanan_terakhir": segar[mp].isoformat() if segar.get(mp) else None,
            "sync_terakhir": (sync_terakhir[mp].isoformat()
                              if sync_terakhir.get(mp) else None),
        })

    teratas = sorted(
        ({"sku": v["sku"], "produk": v["produk"], "qty": v["qty"],
          "omzet": round(v["omzet"], 2),
          "marketplace": sorted(v["marketplace"])} for v in produk.values()),
        key=lambda x: -x["omzet"],
    )[:15]

    sekarang = datetime.now(wib)
    return {
        "tanggal": sekarang.date().isoformat(),
        "hari": hari,
        "zona": "WIB (UTC+7)",
        "total": {
            "order": sum(r["order"] for r in ringkas),
            "item": sum(r["item"] for r in ringkas),
            "omzet": round(sum(r["omzet"] for r in ringkas), 2),
            "order_batal": sum(r["order_batal"] for r in ringkas),
        },
        "per_marketplace": ringkas,
        "produk_teratas": teratas,
        "catatan": ("Omzet = net_sales semua pesanan yang tidak batal, baik "
                    "yang sudah cair maupun belum, bukan hanya yang settle. "
                    "`sync_terakhir` = kapan kanal terakhir BERHASIL "
                    "disinkronkan; itu yang menentukan apakah nol berarti "
                    "belum diperiksa. `pesanan_terakhir` = kapan terakhir ada "
                    "penjualan, pertanyaan yang berbeda."),
    }


@router.get("/belum-settle")
async def get_belum_settle(
    tanggal: str | None = Query(None, description="YYYY-MM-DD, default hari ini WIB"),
    include_fake: bool = Query(False),
    db: AsyncSession = Depends(get_db),
):
    """Penjualan satu hari yang uangnya belum turun.

    Berbeda dari `/pending`, yang hanya memuat pesanan `selesai` sebulan penuh.
    Pesanan yang dibayar hari ini praktis TIDAK PERNAH berstatus selesai — masih
    diproses atau dikirim — sehingga `/pending` akan membalas kosong untuk
    pertanyaan "apa yang belum settle hari ini" dan kosong itu terbaca sebagai
    "tidak ada", padahal artinya "belum dicek".

    Tanggal dihitung di WIB, bukan di zona server. Railway berjalan di UTC, dan
    `paid_time` disimpan timestamptz — memotong hari memakai tanggal UTC
    menggeser tujuh jam pertama setiap hari ke hari sebelumnya.
    """
    hari_ini_wib = func.date(func.timezone("Asia/Jakarta", func.now()))
    hari = func.date(func.timezone("Asia/Jakarta", CleanSales.paid_time))
    target = func.cast(tanggal, Date) if tanggal else hari_ini_wib

    dasar = [
        hari == target,
        CleanSales.settlement_status != "lunas",
        ~func.lower(CleanSales.order_status).in_(["dibatalkan", "cancelled"]),
    ]
    if not include_fake:
        dasar.append(CleanSales.is_fake_order == False)  # noqa: E712

    rows = (await db.execute(
        select(CleanSales).where(*dasar).order_by(CleanSales.paid_time.desc())
    )).scalars().all()

    # Baris terakhir yang pernah masuk — pembeda WAJIB antara "hari ini belum
    # ada penjualan" dan "sync belum jalan hari ini". Tanpa ini nol tidak bisa
    # ditafsirkan, dan nol yang salah ditafsirkan jauh lebih berbahaya daripada
    # tidak ada angka.
    terakhir = (await db.execute(
        select(func.max(func.timezone("Asia/Jakarta", CleanSales.paid_time)))
    )).scalar_one_or_none()
    tgl_target = (await db.execute(select(target))).scalar_one()

    per_status: dict[str, dict] = {}
    per_market: dict[str, dict] = {}
    order_unik: set[str] = set()
    total_net = 0.0
    for r in rows:
        net = float(r.net_sales or 0)
        total_net += net
        order_unik.add(r.order_id)
        for kamus, kunci in ((per_status, (r.order_status or "?").lower()),
                             (per_market, r.marketplace or "?")):
            e = kamus.setdefault(kunci, {"item": 0, "net_sales": 0.0, "order": set()})
            e["item"] += int(r.quantity or 0)
            e["net_sales"] += net
            e["order"].add(r.order_id)

    def rapikan(kamus: dict, label: str) -> list[dict]:
        keluar = [{label: k, "order": len(v["order"]), "item": v["item"],
                   "net_sales": round(v["net_sales"], 2)} for k, v in kamus.items()]
        keluar.sort(key=lambda x: -x["net_sales"])
        return keluar

    stale = bool(terakhir) and terakhir.date() < tgl_target
    return {
        "tanggal": tgl_target.isoformat(),
        "zona": "WIB (UTC+7)",
        "data_terakhir_masuk": terakhir.isoformat() if terakhir else None,
        "peringatan": ("Baris terbaru di basis data lebih tua dari tanggal yang "
                       "diminta, angka di bawah BUKAN berarti tidak ada "
                       "penjualan, melainkan belum disinkronkan. Jalankan sync "
                       "lebih dulu.") if stale else None,
        "total": {"order": len(order_unik), "item": sum(int(r.quantity or 0) for r in rows),
                  "net_sales": round(total_net, 2)},
        "per_status": rapikan(per_status, "order_status"),
        "per_marketplace": rapikan(per_market, "marketplace"),
        "order": [{
            "order_id": r.order_id,
            "seller_sku": r.seller_sku,
            "product_name": r.product_name,
            "qty": int(r.quantity or 0),
            "marketplace": r.marketplace,
            "order_status": r.order_status,
            "settlement_status": r.settlement_status,
            "net_sales": float(r.net_sales or 0),
            "paid_time": r.paid_time.isoformat() if r.paid_time else None,
        } for r in rows],
        "catatan": ("Pesanan dibatalkan dikeluarkan, settlement-nya memang nol "
                    "dan tidak akan pernah turun, jadi bukan piutang."),
    }


@router.get("/returns")
async def get_returns(
    bulan: str | None = Query(None),
    marketplace: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    q = select(ReturnLosses).order_by(ReturnLosses.bulan.desc())

    if bulan:
        q = q.where(ReturnLosses.bulan == bulan)

    if marketplace:
        q = q.where(ReturnLosses.marketplace == marketplace)

    rows = (await db.execute(q)).scalars().all()

    return [
        {
            "order_id": r.order_id,
            "bulan": r.bulan,
            "marketplace": r.marketplace,
            "tipe_retur": r.tipe_retur,
            "refund_subtotal": float(r.refund_subtotal or 0),
            "fees_tetap": float(r.fees_tetap or 0),
            "settlement_retur": float(r.settlement_retur or 0),
            "kerugian_komisi": float(r.kerugian_komisi or 0),
            "kerugian_total": float(r.kerugian_total or 0),
        }
        for r in rows
    ]

def _profit_row(r: SalesProfitFact) -> dict:
    return {
        "bulan": r.bulan,
        "seller_sku": r.seller_sku,
        "marketplace": r.marketplace,
        "nama_produk": r.nama_produk,
        "qty": r.qty,
        "net_sales": float(r.net_sales or 0),
        "total_fees": float(r.total_fees or 0),
        "hpp_total": float(r.hpp_total or 0),
        "laba_kotor": float(r.laba_kotor or 0),
        "laba_bersih": float(r.laba_bersih or 0),
        "margin_pct": float(r.margin_pct or 0),
        "jumlah_order": r.jumlah_order,
        "jumlah_pending": r.jumlah_pending,
    }

def _fake_order_row(r: CleanSales) -> dict:
    total_fees = float(r.total_fees or 0)

    return {
        "order_item_key": r.order_item_key,
        "order_id": r.order_id,
        "seller_sku": r.seller_sku,
        "variation": r.variation,
        "product_name": r.product_name,
        "quantity": int(r.quantity or 0),
        "marketplace": r.marketplace,

        "buyer_username": r.buyer_username,
        "order_status": r.order_status,
        "order_substatus": getattr(r, "order_substatus", None),
        "payment_method": getattr(r, "payment_method", None),

        "net_sales": float(r.net_sales or 0),
        "order_amount": float(getattr(r, "order_amount", 0) or 0),
        "total_fees": total_fees,
        "fee_cost": max(0.0, -total_fees),
        "platform_commission": max(0.0, -float(getattr(r, "platform_commission", 0) or 0)),
        "affiliate_commission": max(0.0, -float(getattr(r, "affiliate_commission", 0) or 0)),
        "platform_discounts": float(r.platform_discounts or 0),
        "settlement_amount": float(r.settlement_amount or 0),

        "paid_time": r.paid_time.isoformat() if r.paid_time else None,
        "settled_time": r.settled_time.isoformat() if r.settled_time else None,
        "bulan": r.bulan,

        "recipient_name": getattr(r, "recipient_name", None),
        "recipient_phone": getattr(r, "recipient_phone", None),
        "province": getattr(r, "province", None),
        "city": getattr(r, "city", None),
        "district": getattr(r, "district", None),
        "village": getattr(r, "village", None),
        "detail_address": getattr(r, "detail_address", None),

        "tracking_id": getattr(r, "tracking_id", None),
        "shipping_provider_name": getattr(r, "shipping_provider_name", None),
        "delivery_option": getattr(r, "delivery_option", None),
    }

@router.get("/profit/comparison")
async def get_profit_comparison(
    bulan: str | None = Query(None, description="Bulan target YYYY-MM; default bulan ini"),
    marketplace: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    if not bulan:
        now = datetime.now(timezone.utc)
        bulan = f"{now.year:04d}-{now.month:02d}"

    y, m = int(bulan[:4]), int(bulan[5:7])
    pm = m - 1
    py = y
    if pm <= 0:
        pm = 12
        py -= 1
    prev_bulan = f"{py:04d}-{pm:02d}"

    async def get_kpis(b: str) -> dict:
        q = select(
            func.coalesce(func.sum(SalesProfitFact.net_sales),   0).label("net_sales"),
            func.coalesce(func.sum(SalesProfitFact.hpp_total),   0).label("hpp"),
            func.coalesce(func.sum(SalesProfitFact.total_fees),  0).label("fees"),
            func.coalesce(func.sum(SalesProfitFact.laba_bersih), 0).label("laba"),
            func.coalesce(func.sum(SalesProfitFact.qty),         0).label("qty"),
            func.coalesce(func.sum(SalesProfitFact.jumlah_order), 0).label("orders"),
        ).where(SalesProfitFact.bulan == b)
        if marketplace:
            q = q.where(SalesProfitFact.marketplace == marketplace)
        r = (await db.execute(q)).first()
        net = float(r.net_sales or 0)
        return {
            "net_sales":   net,
            "hpp":         float(r.hpp or 0),
            "fees":        abs(float(r.fees or 0)),
            "laba_bersih": float(r.laba or 0),
            "qty":         int(r.qty or 0),
            "orders":      int(r.orders or 0),
            "margin_pct":  round(float(r.laba or 0) / net * 100, 2) if net > 0 else 0,
        }

    curr = await get_kpis(bulan)
    prev = await get_kpis(prev_bulan)

    # Bulan berjalan dibandingkan dengan tanggal yang sama bulan lalu, bukan sebulan penuh.
    hari_ini = datetime.now(timezone(timedelta(hours=7))).date()
    banding_sampai = None
    if bulan == f"{hari_ini.year:04d}-{hari_ini.month:02d}":
        import calendar
        hari = min(hari_ini.day, calendar.monthrange(py, pm)[1])
        banding_sampai = datetime(py, pm, hari).date()
    curr["omzet"] = await _omzet(db, bulan, marketplace)
    prev["omzet"] = await _omzet(db, prev_bulan, marketplace, sampai=banding_sampai)

    def delta_pct(c: float, p: float) -> float | None:
        if p == 0:
            return None
        return round((c - p) / abs(p) * 100, 2)

    return {
        "bulan":      bulan,
        "prev_bulan": prev_bulan,
        "current":    curr,
        "previous":   prev,
        "banding_sampai": banding_sampai.isoformat() if banding_sampai else None,
        "delta_pct": {
            "omzet":       delta_pct(curr["omzet"],       prev["omzet"]),
            "net_sales":   delta_pct(curr["net_sales"],   prev["net_sales"]),
            "hpp":         delta_pct(curr["hpp"],         prev["hpp"]),
            "fees":        delta_pct(curr["fees"],        prev["fees"]),
            "laba_bersih": delta_pct(curr["laba_bersih"], prev["laba_bersih"]),
            "qty":         delta_pct(curr["qty"],         prev["qty"]),
            "orders":      delta_pct(curr["orders"],      prev["orders"]),
            "margin_pct":  round(curr["margin_pct"] - prev["margin_pct"], 2)
                          if prev["margin_pct"] is not None else None,
        },
    }

_CACHE_PREDIKSI: dict = {}
_KUNCI_PREDIKSI = asyncio.Lock()


@router.get("/profit-forecast")
async def get_profit_forecast(db: AsyncSession = Depends(get_db)):
    return await prediksi_hari_ini(db)


async def prediksi_hari_ini(db: AsyncSession) -> dict:
    """Prediksi hari ini dari cache; dihitung sekali per hari WIB. Kunci mencegah beberapa
    tab/pengguna melatih ulang bersamaan (±35 dtk CPU masing-masing). Cache dihangatkan
    di latar saat server menyala dan tiap ganti hari (`main._prediksi_scheduler`), jadi
    pengunjung Dashboard tidak menunggu pelatihan."""
    hari_ini = datetime.now(timezone(timedelta(hours=7))).date()
    if _CACHE_PREDIKSI.get("tanggal") == hari_ini:
        return _CACHE_PREDIKSI["hasil"]
    async with _KUNCI_PREDIKSI:
        if _CACHE_PREDIKSI.get("tanggal") == hari_ini:
            return _CACHE_PREDIKSI["hasil"]
        keluar = await _hitung_prediksi(db, hari_ini)
        if keluar.get("forecast"):
            _CACHE_PREDIKSI.update(tanggal=hari_ini, hasil=keluar)
        return keluar


async def _hitung_prediksi(db: AsyncSession, hari_ini) -> dict:
    from services.prediksi import keyakinan, ramal
    from services.settlement_status import bukan_batal

    tgl = func.date(func.timezone("Asia/Jakarta", CleanSales.paid_time))
    rows = (await db.execute(
        select(tgl.label("tgl"), func.sum(CleanSales.net_sales).label("ns"))
        .where(CleanSales.paid_time.is_not(None), CleanSales.is_fake_order.is_not(True),
               bukan_batal(CleanSales.order_status))
        .group_by(tgl)
    )).all()
    harian = pd.Series({r.tgl: float(r.ns or 0) for r in rows}).sort_index()

    past_bulans = []
    for i in range(6, 0, -1):
        y, m = hari_ini.year, hari_ini.month - i
        while m <= 0:
            m += 12
            y -= 1
        past_bulans.append(f"{y:04d}-{m:02d}")
    fakta = {r.bulan: r for r in (await db.execute(
        select(SalesProfitFact.bulan,
               func.sum(SalesProfitFact.net_sales).label("ns"),
               func.sum(SalesProfitFact.laba_bersih).label("lb"),
               func.sum(SalesProfitFact.qty).label("qty"),
               func.sum(SalesProfitFact.jumlah_order).label("orders"),
               func.sum(SalesProfitFact.jumlah_pending).label("pending"))
        .where(SalesProfitFact.bulan.in_(past_bulans))
        .group_by(SalesProfitFact.bulan)
    )).all()}

    bulanan = harian.groupby(lambda d: d.strftime("%Y-%m")).sum() if len(harian) else pd.Series(dtype=float)
    history = []
    for i, b in enumerate(past_bulans):
        f = fakta.get(b)
        history.append({
            "bulan": b, "label": bulanLabel_py(b), "month_index": i,
            "net_sales": float(bulanan.get(b, 0.0)),
            "laba_bersih": float(f.lb or 0) if f else 0.0,
            "qty": int(f.qty or 0) if f else 0,
            "orders": int(f.orders or 0) if f else 0,
        })

    if len(harian) < 400:
        return {"history": history, "forecast": None, "trend": None,
                "message": "Butuh minimal 400 hari data penjualan untuk prediksi"}

    iklan = {r.bulan: abs(float(r.total or 0)) for r in (await db.execute(
        select(AdsCost.bulan, func.sum(func.abs(AdsCost.total_amount)).label("total")).group_by(AdsCost.bulan)
    )).all()}
    hasil = await asyncio.to_thread(ramal, harian, hari_ini, iklan)
    if not hasil.get("cukup_data"):
        return {"history": history, "forecast": None, "trend": None,
                "message": "Data belum cukup untuk uji akurasi model"}

    cair = [fakta[b] for b in reversed(past_bulans)
            if b in fakta and float(fakta[b].ns or 0) > 0 and int(fakta[b].pending or 0) <= 0.02 * int(fakta[b].orders or 1)][:3]
    ns_c = sum(float(f.ns or 0) for f in cair)
    margin = (sum(float(f.lb or 0) for f in cair) / ns_c) if ns_c > 0 else 0.0

    rata3 = sum(h["net_sales"] for h in history[-3:]) / 3
    tren = round((hasil["mid"] / rata3 - 1) * 100, 2) if rata3 > 0 else 0.0
    keluar = {
        "history": history,
        "forecast": {
            "bulan": hasil["bulan"],
            "label": bulanLabel_py(hasil["bulan"]),
            "net_sales": {k: round(hasil[k], 2) for k in ("mid", "low", "high")},
            "laba_bersih": {k: round(hasil[k] * margin, 2) for k in ("mid", "low", "high")},
            "confidence": keyakinan(hasil["galat_ansambel_pct"]),
            "r_squared": 0.0,
            "galat_pct": hasil["galat_ansambel_pct"],
            "margin_pct": round(margin * 100, 1),
            "nyata_sejauh_ini": round(hasil["nyata_sejauh_ini"], 2),
            "model": hasil["model"],
            "degenerate": False,
            "caveat": None,
        },
        "trend": {"direction": "flat" if abs(tren) < 5 else "up" if tren > 0 else "down",
                  "strength_pct": tren},
    }
    return keluar

@router.get("/profit/export")
async def export_profit_xlsx(
    bulan: str | None = Query(None, description="Filter bulan YYYY-MM; default: bulan saat ini"),
    marketplace: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    if not bulan:
        now = datetime.now(timezone.utc)
        bulan = f"{now.year:04d}-{now.month:02d}"

    q_summary = select(
        SalesProfitFact.marketplace,
        func.sum(SalesProfitFact.net_sales).label("net_sales"),
        func.sum(SalesProfitFact.hpp_total).label("hpp_total"),
        func.sum(SalesProfitFact.total_fees).label("total_fees"),
        func.sum(SalesProfitFact.laba_kotor).label("laba_kotor"),
        func.sum(SalesProfitFact.laba_bersih).label("laba_bersih"),
        func.sum(SalesProfitFact.qty).label("qty"),
        func.sum(SalesProfitFact.jumlah_order).label("jumlah_order"),
    ).where(SalesProfitFact.bulan == bulan).group_by(SalesProfitFact.marketplace)
    if marketplace:
        q_summary = q_summary.where(SalesProfitFact.marketplace == marketplace)

    summary_rows = (await db.execute(q_summary)).all()

    summary_data = []
    for r in summary_rows:
        net    = float(r.net_sales or 0)
        laba_b = float(r.laba_bersih or 0)
        summary_data.append({
            "Marketplace":     r.marketplace.title() if r.marketplace else "—",
            "Qty Terjual":     int(r.qty or 0),
            "Jumlah Order":    int(r.jumlah_order or 0),
            "Net Sales (Rp)":  net,
            "HPP Total (Rp)":  float(r.hpp_total or 0),
            "Biaya Marketplace (Rp)": abs(float(r.total_fees or 0)),
            "Laba Kotor (Rp)":  float(r.laba_kotor or 0),
            "Laba Bersih (Rp)": laba_b,
            "Margin %":         round((laba_b / net * 100) if net > 0 else 0, 2),
        })

    if len(summary_data) > 1:
        total = {
            "Marketplace": "TOTAL",
            "Qty Terjual": sum(r["Qty Terjual"] for r in summary_data),
            "Jumlah Order": sum(r["Jumlah Order"] for r in summary_data),
            "Net Sales (Rp)": sum(r["Net Sales (Rp)"] for r in summary_data),
            "HPP Total (Rp)": sum(r["HPP Total (Rp)"] for r in summary_data),
            "Biaya Marketplace (Rp)": sum(r["Biaya Marketplace (Rp)"] for r in summary_data),
            "Laba Kotor (Rp)": sum(r["Laba Kotor (Rp)"] for r in summary_data),
            "Laba Bersih (Rp)": sum(r["Laba Bersih (Rp)"] for r in summary_data),
            "Margin %": round(
                (sum(r["Laba Bersih (Rp)"] for r in summary_data)
                 / sum(r["Net Sales (Rp)"] for r in summary_data) * 100)
                if sum(r["Net Sales (Rp)"] for r in summary_data) > 0 else 0, 2
            ),
        }
        summary_data.append(total)

    df_summary = pd.DataFrame(summary_data) if summary_data else pd.DataFrame(
        columns=["Marketplace", "Qty Terjual", "Jumlah Order", "Net Sales (Rp)",
                 "HPP Total (Rp)", "Biaya Marketplace (Rp)",
                 "Laba Kotor (Rp)", "Laba Bersih (Rp)", "Margin %"]
    )

    q_detail = select(SalesProfitFact).where(SalesProfitFact.bulan == bulan).order_by(
        SalesProfitFact.laba_bersih.desc()
    )
    if marketplace:
        q_detail = q_detail.where(SalesProfitFact.marketplace == marketplace)
    detail_rows = (await db.execute(q_detail)).scalars().all()

    df_detail = pd.DataFrame([
        {
            "Bulan":           r.bulan,
            "Marketplace":     r.marketplace.title() if r.marketplace else "—",
            "Seller SKU":      r.seller_sku,
            "Nama Produk":     r.nama_produk,
            "Qty":             int(r.qty or 0),
            "Jumlah Order":    int(r.jumlah_order or 0),
            "Net Sales (Rp)":  float(r.net_sales or 0),
            "HPP Total (Rp)":  float(r.hpp_total or 0),
            "Biaya Marketplace (Rp)": abs(float(r.total_fees or 0)),
            "Laba Kotor (Rp)":  float(r.laba_kotor or 0),
            "Laba Bersih (Rp)": float(r.laba_bersih or 0),
            "Margin %":         float(r.margin_pct or 0),
            "Pending":          int(r.jumlah_pending or 0),
        }
        for r in detail_rows
    ]) if detail_rows else pd.DataFrame(
        columns=["Bulan", "Marketplace", "Seller SKU", "Nama Produk", "Qty",
                 "Jumlah Order", "Net Sales (Rp)", "HPP Total (Rp)",
                 "Biaya Marketplace (Rp)", "Laba Kotor (Rp)", "Laba Bersih (Rp)",
                 "Margin %", "Pending"]
    )

    q_retur = select(ReturnLosses).where(ReturnLosses.bulan == bulan).order_by(
        ReturnLosses.kerugian_total.desc()
    )
    if marketplace:
        q_retur = q_retur.where(ReturnLosses.marketplace == marketplace)
    retur_rows = (await db.execute(q_retur)).scalars().all()

    df_retur = pd.DataFrame([
        {
            "Order ID":         r.order_id,
            "Marketplace":      r.marketplace.title() if r.marketplace else "—",
            "Tipe Retur":       r.tipe_retur,
            "Refund Subtotal (Rp)": float(r.refund_subtotal or 0),
            "Fee Tetap (Rp)":   float(r.fees_tetap or 0),
            "Settlement Retur (Rp)": float(r.settlement_retur or 0),
            "Kerugian Komisi (Rp)": float(r.kerugian_komisi or 0),
            "Kerugian Total (Rp)":  float(r.kerugian_total or 0),
        }
        for r in retur_rows
    ]) if retur_rows else pd.DataFrame(
        columns=["Order ID", "Marketplace", "Tipe Retur", "Refund Subtotal (Rp)",
                 "Fee Tetap (Rp)", "Settlement Retur (Rp)",
                 "Kerugian Komisi (Rp)", "Kerugian Total (Rp)"]
    )

    q_pending = select(CleanSales).where(
        CleanSales.bulan == bulan,
        CleanSales.settlement_status == "belum_turun",
        bukan_batal(CleanSales.order_status),   # order batal bukan "pending"
        CleanSales.is_fake_order == False,  # noqa: E712
    ).order_by(CleanSales.net_sales.desc())
    if marketplace:
        q_pending = q_pending.where(CleanSales.marketplace == marketplace)
    pending_rows = (await db.execute(q_pending)).scalars().all()

    df_pending = pd.DataFrame([
        {
            "Order ID":     r.order_id,
            "Marketplace":  r.marketplace.title() if r.marketplace else "—",
            "Seller SKU":   r.seller_sku,
            "Nama Produk":  r.product_name,
            "Qty":          int(r.quantity or 0),
            "Net Sales (Rp)": float(r.net_sales or 0),
            "Status Order": r.order_status,
            "Paid Time":    r.paid_time.isoformat() if r.paid_time else None,
        }
        for r in pending_rows
    ]) if pending_rows else pd.DataFrame(
        columns=["Order ID", "Marketplace", "Seller SKU", "Nama Produk",
                 "Qty", "Net Sales (Rp)", "Status Order", "Paid Time"]
    )

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        info = pd.DataFrame([
            [f"Laporan Profit: {bulanLabel_py(bulan)}"],
            [f"Marketplace: {marketplace.title() if marketplace else 'Semua'}"],
            [f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"],
        ])
        info.to_excel(writer, sheet_name="Ringkasan", index=False, header=False, startrow=0)
        df_summary.to_excel(writer, sheet_name="Ringkasan", index=False, startrow=4)

        df_detail.to_excel(writer,  sheet_name="Detail SKU", index=False)
        df_retur.to_excel(writer,   sheet_name="Retur",      index=False)
        df_pending.to_excel(writer, sheet_name="Pending",    index=False)

    buf.seek(0)
    filename = f"profit_report_{bulan}.xlsx"
    if marketplace:
        filename = f"profit_report_{bulan}_{marketplace}.xlsx"

    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
