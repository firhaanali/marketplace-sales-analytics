from pathlib import Path
from typing import Callable
from dataclasses import replace

import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import CleanSales, MasterSKU, MasterHPPHistory
from services.parsers.base_parser import get_parser
from services.validator import validate_upload
from services.joiner import join_orders_income, join_with_hpp
from services.calculator import calculate_profit
from services.hpp_lookup import get_hpp_bulk
from services.shop_resolver import resolve_default_shop_id

from services.pipeline.types import PipelineResult
from services.pipeline.utils import compact_error

from repositories.clean_sales_repo import (
    upsert_clean_sales,
    get_pending_clean_sales_by_order_ids,
    update_clean_sales_settlement,
    get_distinct_bulan_marketplace,
)
from services.profit_fact import bangun_ulang as bangun_ulang_profit_fact
from repositories.fake_account_repo import (
    mark_fake_orders,
    get_active_fake_patterns,
    apply_fake_flags_df,
)
from repositories.ads_cost_repo import upsert_ads_cost
from repositories.return_losses_repo import upsert_return_losses
from services.hpp_lookup import tanggal_hpp


async def run_pipeline(
    db: AsyncSession,
    pesanan_path: Path,
    income_path: Path,
    marketplace: str,
    periode: str,
    on_step: Callable[[dict], None] | None = None,
) -> PipelineResult:
    result = PipelineResult(success=False, on_step=on_step)

    total_gmv_ads_summary = 0.0
    total_return_loss_summary = 0.0
    jumlah_retur_summary = 0

    for filepath, tipe in [(pesanan_path, "pesanan"), (income_path, "income")]:
        val = validate_upload(filepath, tipe, marketplace)

        if not val.valid:
            result.errors.extend(val.errors)
            result.add_step(
                f"Validasi {tipe}",
                "error",
                "; ".join(val.errors),
                progress=5,
            )
            return result

    result.add_step(
        "Validasi file",
        "ok",
        "Format dan kolom valid",
        progress=10,
    )

    try:
        parser = get_parser(marketplace)
        parsed_orders = parser.parse_orders(pesanan_path)
        parsed_income = parser.parse_income(income_path)

        result.add_step(
            "Parse file",
            "ok",
            f"{len(parsed_orders.df)} baris pesanan, {len(parsed_income.df)} baris income",
            progress=20,
        )

    except Exception as e:
        msg = compact_error(e)
        result.errors.append(f"Parse gagal: {msg}")
        result.add_step("Parse file", "error", msg, progress=20)
        return result

    try:
        df = join_orders_income(parsed_orders, parsed_income)
        n_match = int(df["settled_time"].notna().sum())

        result.add_step(
            "Join penjualan + income",
            "ok",
            f"{n_match}/{len(df)} baris match ke income",
            progress=30,
        )

    except Exception as e:
        msg = compact_error(e)
        result.errors.append(f"Join gagal: {msg}")
        result.add_step("Join penjualan + income", "error", msg, progress=30)
        return result

    try:
        sku_tanggal = [
            (row["seller_sku"], tanggal_hpp(row["paid_time"]))
            for _, row in df.iterrows()
            if pd.notna(row.get("paid_time"))
        ]

        hpp_map = await get_hpp_bulk(db, sku_tanggal)
        df = join_with_hpp(df, hpp_map)

        n_hpp = int(df["hpp_tersedia"].sum())

        result.add_step(
            "Lookup HPP",
            "ok" if n_hpp > 0 else "warning",
            f"{n_hpp}/{len(df)} baris punya HPP",
            progress=40,
        )

    except Exception as e:
        msg = compact_error(e)
        result.errors.append(f"HPP lookup gagal: {msg}")
        result.add_step("Lookup HPP", "error", msg, progress=40)
        return result

    try:
        df = calculate_profit(df)

        n_profit = int(df["laba_bersih"].notna().sum())
        n_pending = int(df["laba_bersih"].isna().sum())

        result.add_step(
            "Kalkulasi profit",
            "ok",
            f"{n_profit} baris profit dihitung, {n_pending} pending",
            progress=50,
        )

    except Exception as e:
        msg = compact_error(e)
        result.errors.append(f"Kalkulasi gagal: {msg}")
        result.add_step("Kalkulasi profit", "error", msg, progress=50)
        return result

    # File export tidak mencantumkan toko — pakai toko tunggal marketplace ini
    # (None kalau sudah >1 toko; sync API nanti mengisinya).
    default_shop_id = await resolve_default_shop_id(db, marketplace)

    try:
        await upsert_clean_sales(
            db,
            df,
            shop_id=default_shop_id,
            on_progress=lambda progress, detail: result.add_step(
                "Simpan transaksi",
                "running",
                detail,
                progress=progress,
            ),
        )

        result.add_step(
            "Simpan transaksi",
            "ok",
            f"{len(df)} baris di-upsert ke clean_sales",
            progress=75,
        )

    except Exception as e:
        await db.rollback()

        msg = compact_error(e)
        result.errors.append(f"Upsert clean_sales gagal: {msg}")
        result.add_step("Simpan transaksi", "error", msg, progress=75)
        return result

    n_fake_items = 0
    n_fake_orders = 0

    try:
        n_fake_marked = await mark_fake_orders(db, marketplace)

        fake_patterns = await get_active_fake_patterns(db, marketplace)
        df = apply_fake_flags_df(df, fake_patterns)

        n_fake_items = int(df["is_fake_order"].sum())
        n_fake_orders = int(
            df.loc[df["is_fake_order"] == True, "order_id"].nunique()
        )

        result.add_step(
            "Deteksi fake order",
            "ok" if n_fake_items == 0 else "warning",
            (
                f"{n_fake_orders} order / {n_fake_items} item fake terdeteksi "
                f"(DB updated: {n_fake_marked} row)"
            ),
            progress=80,
        )

    except Exception as e:
        msg = compact_error(e)

        result.errors.append(f"Deteksi fake order gagal (non-fatal): {msg}")
        result.add_step(
            "Deteksi fake order",
            "warning",
            msg,
            progress=80,
        )

        df["is_fake_order"] = False
        n_fake_items = 0
        n_fake_orders = 0

    try:
        affected_bulans = sorted(
            {
                str(b).strip()
                for b in df["bulan"].dropna().astype(str).tolist()
                if str(b).strip()
            }
        ) or [periode]

        # Dari SELURUH clean_sales bulan itu, bukan isi berkas saja (audit U2).
        n_agg = await bangun_ulang_profit_fact(db, marketplace, affected_bulans)

        result.add_step(
            "Simpan laporan",
            "ok",
            f"{n_agg} SKU non-fake disimpan untuk bulan: {', '.join(affected_bulans)}",
            progress=88,
        )

    except Exception as e:
        await db.rollback()

        msg = compact_error(e)
        result.errors.append(f"Refresh profit_fact gagal: {msg}")
        result.add_step("Simpan laporan", "error", msg, progress=88)
        return result

    new_skus_detected: list[dict] = []
    try:
        df_skus = (
            df[df["is_fake_order"] != True]
            .dropna(subset=["seller_sku"])
            [["seller_sku", "product_name", "quantity"]]
        )
        if not df_skus.empty:
            unique_skus = df_skus["seller_sku"].astype(str).unique().tolist()

            existing = set(
                (await db.execute(
                    select(MasterSKU.seller_sku).where(MasterSKU.seller_sku.in_(unique_skus))
                )).scalars().all()
            )

            with_hpp = set(
                (await db.execute(
                    select(MasterHPPHistory.seller_sku.distinct())
                    .where(MasterHPPHistory.seller_sku.in_(unique_skus))
                )).scalars().all()
            )

            new_set = set(unique_skus) - existing - with_hpp
            if new_set:
                grp = (
                    df_skus[df_skus["seller_sku"].isin(new_set)]
                    .groupby("seller_sku")
                    .agg(
                        product_name=("product_name", "first"),
                        total_qty=("quantity", "sum"),
                    )
                    .reset_index()
                    .sort_values("total_qty", ascending=False)
                )
                new_skus_detected = [
                    {
                        "seller_sku":  str(row.seller_sku),
                        "product_name": str(row.product_name) if pd.notna(row.product_name) else None,
                        "total_qty":   int(row.total_qty or 0),
                    }
                    for row in grp.itertuples(index=False)
                ]

            result.add_step(
                "Deteksi SKU baru",
                "ok" if not new_skus_detected else "warning",
                (
                    f"{len(new_skus_detected)} SKU baru tanpa HPP, input HPP di Master Data agar profit akurat"
                    if new_skus_detected
                    else "Semua SKU sudah punya HPP / sudah terdaftar"
                ),
                progress=90,
            )
    except Exception as e:
        result.errors.append(f"Deteksi SKU baru gagal: {compact_error(e)}")
        result.add_step("Deteksi SKU baru", "warning", compact_error(e), progress=90)

    try:
        ads_results = parser.parse_ads_cost(income_path)

        if ads_results:
            # GMV Ads mengikuti periode upload,
            # bukan bulan yang terbaca dari detail income.
            ads_results = [
                replace(ads, bulan=periode)
                for ads in ads_results
            ]

            saved_ads_count, total_gmv = await upsert_ads_cost(
                db,
                ads_results,
                shop_id=default_shop_id,
            )

            total_gmv_ads_summary = float(total_gmv or 0)

            result.add_step(
                "Simpan biaya iklan",
                "ok",
                (
                    f"GMV Ads dicatat ke periode {periode} "
                    f"({saved_ads_count} periode, total Rp {total_gmv:,.0f})"
                ),
                progress=94,
            )

        else:
            result.add_step(
                "Simpan biaya iklan",
                "ok",
                "Tidak ada biaya GMV di file ini",
                progress=94,
            )

    except Exception as e:
        msg = compact_error(e)

        result.errors.append(f"Parse GMV ads gagal (non-fatal): {msg}")
        result.add_step(
            "Simpan biaya iklan",
            "warning",
            msg,
            progress=94,
        )

    try:
        return_results = parser.parse_returns(income_path)

        if return_results:
            saved_count, saved_total = await upsert_return_losses(
                db,
                return_results,
                only_existing_orders=True,
                assign_to_order_month=True,
            )

            jumlah_retur_summary = int(saved_count or 0)
            total_return_loss_summary = float(saved_total or 0)

            result.add_step(
                "Simpan kerugian retur",
                "ok" if saved_count > 0 else "warning",
                (
                    f"{saved_count} retur terkait order yang ada dicatat, "
                    f"total Rp {saved_total:,.0f}"
                    if saved_count > 0
                    else "Tidak ada retur yang cocok dengan order di clean_sales"
                ),
                progress=98,
            )

        else:
            result.add_step(
                "Simpan kerugian retur",
                "ok",
                "Tidak ada retur di file ini",
                progress=98,
            )

    except Exception as e:
        msg = compact_error(e)

        result.errors.append(f"Parse retur gagal (non-fatal): {msg}")
        result.add_step(
            "Simpan kerugian retur",
            "warning",
            msg,
            progress=98,
        )

    await db.commit()

    result.success = True

    df_non_fake = df[df["is_fake_order"] != True].copy()

    result.summary = {
        "total_transaksi": int(len(df)),
        "profit_terhitung": int(df_non_fake["laba_bersih"].notna().sum()),
        "pending_settlement": int(df_non_fake["laba_bersih"].isna().sum()),
        "total_laba_bersih": float(df_non_fake["laba_bersih"].sum(skipna=True)),
        "periode": periode,
        "marketplace": marketplace,
        "jumlah_fake_order": int(n_fake_orders),
        "jumlah_fake_item": int(n_fake_items),

        "total_gmv_ads": float(total_gmv_ads_summary),
        "total_return_loss": float(total_return_loss_summary),
        "jumlah_retur": int(jumlah_retur_summary),

        "new_sku_count": len(new_skus_detected),
        "new_skus": new_skus_detected[:50],
    }

    result.add_step(
        "Pipeline selesai",
        "ok",
        "Semua proses berhasil dijalankan",
        progress=100,
    )

    return result


async def run_recalculate_profit(
    db: AsyncSession,
    bulan: str | None = None,
    marketplace: str | None = None,
) -> PipelineResult:
    result = PipelineResult(success=False)

    try:
        pairs = await get_distinct_bulan_marketplace(db, bulan=bulan, marketplace=marketplace)

        if not pairs:
            result.add_step(
                "Cari data",
                "warning",
                "Tidak ada data clean_sales yang ditemukan" + (
                    f" untuk bulan={bulan}" if bulan else ""
                ) + (
                    f" marketplace={marketplace}" if marketplace else ""
                ),
            )
            result.success = True
            result.summary = {"bulan_updated": 0, "pairs_processed": 0}
            return result

        result.add_step(
            "Cari data",
            "ok",
            f"{len(pairs)} kombinasi bulan+marketplace ditemukan: "
            + ", ".join(f"{b}/{mp}" for b, mp in sorted(pairs)),
        )

    except Exception as e:
        msg = compact_error(e)
        result.errors.append(f"Query database gagal: {msg}")
        result.add_step("Cari data", "error", msg)
        return result

    bulan_updated = 0
    errors_per_pair: list[str] = []

    for idx, (pair_bulan, pair_marketplace) in enumerate(sorted(pairs)):
        try:
            await bangun_ulang_profit_fact(db, pair_marketplace, [pair_bulan])

            bulan_updated += 1

        except Exception as e:
            msg = compact_error(e)
            errors_per_pair.append(f"{pair_bulan}/{pair_marketplace}: {msg}")

    if errors_per_pair:
        result.errors.extend(errors_per_pair)
        result.add_step(
            "Recalculate profit",
            "warning",
            f"{bulan_updated}/{len(pairs)} berhasil. "
            f"{len(errors_per_pair)} gagal: {'; '.join(errors_per_pair[:3])}",
        )
    else:
        result.add_step(
            "Recalculate profit",
            "ok",
            f"Semua {bulan_updated} kombinasi bulan+marketplace berhasil direcalculate",
        )

    await db.commit()

    result.success = len(errors_per_pair) == 0
    result.summary = {
        "pairs_processed": len(pairs),
        "bulan_updated": bulan_updated,
        "errors": len(errors_per_pair),
        "filter_bulan": bulan,
        "filter_marketplace": marketplace,
    }

    result.add_step(
        "Selesai",
        "ok" if result.success else "warning",
        f"Recalculate profit selesai, {bulan_updated} periode diperbarui",
    )

    return result


async def run_reconcile(
    db: AsyncSession,
    income_path: Path,
    marketplace: str,
) -> PipelineResult:
    result = PipelineResult(success=False)

    jumlah_retur_summary = 0
    total_return_loss_summary = 0.0
    reconciled = 0
    bulan_terpengaruh: set[str] = set()
    pasangan_terpengaruh: set[tuple[str, str]] = set()

    val = validate_upload(income_path, "income", marketplace)

    if not val.valid:
        result.errors.extend(val.errors)
        result.add_step("Validasi file income", "error", "; ".join(val.errors))
        return result

    result.add_step("Validasi file income", "ok", "Format dan kolom valid")

    try:
        parser = get_parser(marketplace)
        parsed_income = parser.parse_income(income_path)

        df_income = parsed_income.df.copy()
        df_income = df_income[df_income["settled_time"].notna()].copy()

        if df_income.empty:
            result.add_step(
                "Parse income",
                "warning",
                "Tidak ada order yang sudah settled di file ini",
            )
            result.success = True
            result.summary = {
                "reconciled": 0,
                "marketplace": marketplace,
                "jumlah_retur": 0,
                "total_return_loss": 0.0,
                "total_gmv_ads": 0.0,
            }
            return result

        result.add_step(
            "Parse income",
            "ok",
            f"{len(df_income)} order settled ditemukan",
        )

    except Exception as e:
        msg = compact_error(e)
        result.errors.append(f"Parse gagal: {msg}")
        result.add_step("Parse income", "error", msg)
        return result

    try:
        income_order_ids = (
            df_income["order_id"]
            .astype(str)
            .str.strip()
            .tolist()
        )

        rows_to_update = await get_pending_clean_sales_by_order_ids(
            db,
            income_order_ids,
        )

        if not rows_to_update:
            result.add_step(
                "Cari order pending",
                "warning",
                "Tidak ada order belum_turun yang cocok",
            )
            result.success = True
            result.summary = {
                "reconciled": 0,
                "marketplace": marketplace,
                "jumlah_retur": 0,
                "total_return_loss": 0.0,
                "total_gmv_ads": 0.0,
            }
            return result

        result.add_step(
            "Cari order pending",
            "ok",
            f"{len(rows_to_update)} order belum_turun ditemukan",
        )

    except Exception as e:
        msg = compact_error(e)
        result.errors.append(f"Query database gagal: {msg}")
        result.add_step("Cari order pending", "error", msg)
        return result

    try:
        income_lookup = {
            str(row["order_id"]).strip(): row
            for _, row in df_income.iterrows()
        }

        # Pre-fetch SEMUA item per order_id dalam 1 query — hindari N+1.
        # Diperlukan untuk hitung total_net_sales_order tiap order yang direconcile.
        all_order_ids = list({str(cs.order_id).strip() for cs in rows_to_update})
        prefetch_rows = (await db.execute(
            select(CleanSales.order_id, CleanSales.net_sales).where(
                CleanSales.order_id.in_(all_order_ids)
            )
        )).all()
        total_net_by_order: dict[str, float] = {}
        for r in prefetch_rows:
            total_net_by_order[str(r.order_id).strip()] = (
                total_net_by_order.get(str(r.order_id).strip(), 0.0)
                + float(r.net_sales or 0)
            )

        for cs in rows_to_update:
            order_id_clean = str(cs.order_id).strip()
            inc = income_lookup.get(order_id_clean)

            if inc is None:
                continue

            total_net_sales_order = total_net_by_order.get(order_id_clean, 0.0)

            bobot = (
                float(cs.net_sales or 0) / total_net_sales_order
                if total_net_sales_order > 0
                else 0
            )

            await update_clean_sales_settlement(
                db=db,
                order_item_key=cs.order_item_key,
                inc=inc,
                bobot=bobot,
            )

            reconciled += 1

            if cs.bulan:
                bulan_terpengaruh.add(cs.bulan)
                pasangan_terpengaruh.add((cs.bulan, cs.marketplace))

        result.add_step(
            "Update settlement",
            "ok",
            f"{reconciled} baris order berhasil di-reconcile",
        )

    except Exception as e:
        await db.rollback()

        msg = compact_error(e)
        result.errors.append(f"Update settlement gagal: {msg}")
        result.add_step("Update settlement", "error", msg)
        return result

    try:
        bulan_updated = 0

        # Per (bulan, marketplace) dari clean_sales — dulu satu bulan berisi semua
        # marketplace ditulis atas nama marketplace berkas ini.
        for bulan, mp in sorted(pasangan_terpengaruh):
            await bangun_ulang_profit_fact(db, mp, [bulan])
            bulan_updated += 1

        result.add_step(
            "Recalculate profit",
            "ok",
            f"Laporan profit diperbarui untuk {bulan_updated} bulan: {', '.join(sorted(bulan_terpengaruh))}",
        )

    except Exception as e:
        await db.rollback()

        msg = compact_error(e)
        result.errors.append(f"Recalculate profit gagal: {msg}")
        result.add_step("Recalculate profit", "error", msg)
        return result

    result.add_step(
        "Update biaya iklan",
        "ok",
        "GMV Ads tidak diupdate dari reconcile. Biaya iklan bulan baru akan diproses saat pipeline utama bulan tersebut dijalankan.",
    )

    try:
        return_results = parser.parse_returns(income_path)

        if return_results:
            saved_count, saved_total = await upsert_return_losses(
                db,
                return_results,
                only_existing_orders=True,
                assign_to_order_month=True,
            )

            jumlah_retur_summary = int(saved_count or 0)
            total_return_loss_summary = float(saved_total or 0)

            result.add_step(
                "Update kerugian retur",
                "ok" if saved_count > 0 else "warning",
                (
                    f"{saved_count} retur terkait order yang ada berhasil diperbarui, "
                    f"total Rp {saved_total:,.0f}"
                    if saved_count > 0
                    else "Tidak ada retur yang cocok dengan order di clean_sales"
                ),
            )

        else:
            result.add_step(
                "Update kerugian retur",
                "ok",
                "Tidak ada retur di file ini",
            )

    except Exception as e:
        msg = compact_error(e)

        result.errors.append(f"Update retur gagal (non-fatal): {msg}")
        result.add_step("Update kerugian retur", "warning", msg)

    await db.commit()

    result.success = True
    result.summary = {
        "reconciled": int(reconciled),
        "bulan_terpengaruh": sorted(bulan_terpengaruh),
        "marketplace": marketplace,

        "jumlah_retur": int(jumlah_retur_summary),
        "total_return_loss": float(total_return_loss_summary),
        "total_gmv_ads": 0.0,
    }

    return result