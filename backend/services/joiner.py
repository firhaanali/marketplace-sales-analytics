import pandas as pd
import numpy as np
from services.parsers.base_parser import ParsedOrders, ParsedIncome
from config.logging_config import get_logger
from services.hpp_lookup import tanggal_hpp

logger = get_logger(__name__)


def join_orders_income(orders: ParsedOrders, income: ParsedIncome) -> pd.DataFrame:
    df_orders = orders.df.copy()
    df_income = income.df.copy()

    df_orders["order_id"] = df_orders["order_id"].astype(str).str.strip()
    df_income["order_id"] = df_income["order_id"].astype(str).str.strip()

    # Buang baris refund (settlement_amount < 0) sebelum dedup.
    #
    # TikTok export file income kadang punya 2 baris Type='Pesanan' per
    # order_id: satu baris settlement original (positif) + satu baris refund
    # (negatif). Refund row sudah ditangani terpisah oleh parser.parse_returns()
    # → return_losses table. Untuk join ke pesanan, kita hanya butuh baris
    # original yang positif.
    #
    # Sebelumnya pakai keep='last' yang benar SECARA KEBETULAN (TikTok export
    # refund dulu, original belakangan). Filter eksplisit ini lebih robust
    # kalau urutan file berubah.
    settle_numeric = pd.to_numeric(
        df_income.get("settlement_amount"), errors="coerce"
    ).fillna(0)
    refund_mask = settle_numeric < 0
    if refund_mask.any():
        logger.info(
            "join_orders_income: %d baris income dengan settlement<0 "
            "(refund) di-skip dari join — sudah ditangani parse_returns.",
            int(refund_mask.sum()),
        )
    df_income = df_income[~refund_mask].copy()

    # Setelah refund di-buang, normalnya tiap order_id tinggal 1 baris.
    # Kalau masih ada duplikat (mis. 2 baris partial payment positif),
    # log warning agar visible — strategi tetap keep_last sebagai safety net.
    dup_mask = df_income["order_id"].duplicated(keep=False)
    if dup_mask.any():
        dup_order_ids = sorted(df_income.loc[dup_mask, "order_id"].unique().tolist())
        logger.warning(
            "join_orders_income: setelah filter refund, masih ada %d baris "
            "income untuk %d order_id (keep='last'). "
            "Sample 5 order_id: %s",
            int(dup_mask.sum()),
            len(dup_order_ids),
            dup_order_ids[:5],
        )
        # Tidak pernah terjadi di 36 berkas income nyata (dicek 2026-11-16), jadi
        # perilaku lama dipertahankan; peringatan di atas menandai bila muncul.
        df_income = df_income.drop_duplicates(subset=["order_id"], keep="last")

    order_totals = (
        df_orders.groupby("order_id", as_index=False)["net_sales"]
        .sum()
        .rename(columns={"net_sales": "total_net_sales_order"})
    )
    df_orders = df_orders.merge(order_totals, on="order_id", how="left")

    # Pesanan ber-omzet 0: biaya/settlement dibagi rata per item, bukan hilang (audit U14).
    n_item = df_orders.groupby("order_id")["order_id"].transform("size")
    df_orders["bobot"] = (
        df_orders["net_sales"] / df_orders["total_net_sales_order"].replace(0, np.nan)
    ).fillna(1 / n_item)

    for opt_col in ["platform_commission", "affiliate_commission",
                    "fee_platform", "fee_dynamic", "fee_cashback", "fee_opf"]:
        if opt_col not in df_income.columns:
            df_income[opt_col] = 0.0

    income_cols = [
        "order_id", "total_fees", "platform_discounts", "settlement_amount",
        "settled_time", "platform_commission", "affiliate_commission",
        "fee_platform", "fee_dynamic", "fee_cashback", "fee_opf",
    ]

    df = df_orders.merge(
        df_income[[c for c in income_cols if c in df_income.columns]],
        on="order_id",
        how="left",
    )

    # Order batal = settlement_status 'dibatalkan' (bukan 'lunas'/'belum_turun'),
    # walau settled_time terisi di statement (settlement_amount = 0, barang balik).
    # Tanpa ini, order batal nyangkut di agregat 'lunas' (distorsi laba) atau di
    # laporan pending 'belum_turun'.
    _cancelled = (
        df["order_status"].fillna("").astype(str).str.contains("batal|cancel", case=False, regex=True)
    )
    df["settlement_status"] = np.select(
        [_cancelled, df["settled_time"].notna()],
        ["dibatalkan", "lunas"],
        default="belum_turun",
    )

    for col in ["total_fees", "platform_discounts", "settlement_amount",
                "platform_commission", "affiliate_commission",
                "fee_platform", "fee_dynamic", "fee_cashback", "fee_opf"]:
        df[col] = (
            pd.to_numeric(df[col], errors="coerce").fillna(0) * df["bobot"]
        ).round(2)

    df = df.drop(columns=["total_net_sales_order", "bobot"], errors="ignore")
    return df


def join_with_hpp(df: pd.DataFrame, hpp_map: dict[tuple[str, object], float]) -> pd.DataFrame:
    df = df.copy()

    def get_paid_date(val):
        if pd.isna(val):
            return None
        try:
            return tanggal_hpp(val)
        except Exception:
            return None

    df["_paid_date_for_hpp"] = df["paid_time"].apply(get_paid_date)

    def lookup(row):
        sku = row.get("seller_sku")
        paid_date = row.get("_paid_date_for_hpp")

        if not sku or paid_date is None:
            return None

        return hpp_map.get((str(sku).strip(), paid_date))

    df["hpp_per_unit"] = df.apply(lookup, axis=1)
    df["hpp_tersedia"] = df["hpp_per_unit"].notna()

    df = df.drop(columns=["_paid_date_for_hpp"], errors="ignore")
    return df