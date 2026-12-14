import re
from pathlib import Path
from dataclasses import dataclass

import pandas as pd

from services.parsers.base_parser import (
    BaseMarketplaceParser, ParsedOrders, ParsedIncome, ParsedReturn,
)
from services.key_helpers import (
    phone_key as canonical_phone_key,
    address_key as canonical_address_key,
    recipient_key as canonical_recipient_key,
)


@dataclass
class ParsedAdsCost:
    bulan: str
    marketplace: str
    tipe: str
    jumlah: int
    total_amount: float
    raw_detail: list[dict]


def _clean_tiktok_text(val):
    if val is None:
        return None

    try:
        if pd.isna(val):
            return None
    except Exception:
        pass

    text = str(val).replace("\t", " ").strip()

    if not text:
        return None

    if text.lower() in ("nan", "none", "nat", "null"):
        return None

    return text


def _to_number(val) -> float:
    text = _clean_tiktok_text(val)

    if not text:
        return 0.0

    text = (
        text.replace("Rp", "")
        .replace("IDR", "")
        .replace(",", "")
        .strip()
    )

    # Handle format negatif seperti (1000)
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]

    try:
        return float(text)
    except Exception:
        return 0.0


def _to_datetime(val):
    text = _clean_tiktok_text(val)

    if not text:
        return pd.NaT

    # ISO (YYYY-MM-DD) + dayfirst=True tertukar jadi YYYY-DD-MM untuk tanggal <= 12
    if re.match(r"\d{4}-\d{2}-\d{2}", text):
        return pd.to_datetime(text, errors="coerce")

    return pd.to_datetime(text, dayfirst=True, errors="coerce")


def _get_col(df: pd.DataFrame, col: str, default=None) -> pd.Series:
    if col in df.columns:
        return df[col]

    return pd.Series([default] * len(df), index=df.index)


def _get_first_existing_col(df: pd.DataFrame, cols: list[str], default=None) -> pd.Series:
    for col in cols:
        if col in df.columns:
            return df[col]

    return pd.Series([default] * len(df), index=df.index)


def _series_clean(df: pd.DataFrame, col: str) -> pd.Series:
    return _get_col(df, col).apply(_clean_tiktok_text)


def _series_clean_alt(df: pd.DataFrame, cols: list[str]) -> pd.Series:
    return _get_first_existing_col(df, cols).apply(_clean_tiktok_text)


def _series_number(df: pd.DataFrame, col: str) -> pd.Series:
    return _get_col(df, col, 0).apply(_to_number)


def _series_datetime(df: pd.DataFrame, col: str) -> pd.Series:
    return _get_col(df, col).apply(_to_datetime)


def _series_datetime_alt(df: pd.DataFrame, cols: list[str]) -> pd.Series:
    return _get_first_existing_col(df, cols).apply(_to_datetime)


def _address_key_from_row(row) -> str | None:
    return canonical_address_key(
        country=row.get("Country"),
        province=row.get("Province"),
        city=row.get("Regency and City"),
        district=row.get("Districts"),
        village=row.get("Villages"),
        detail_address=row.get("Detail Address"),
        additional=row.get("Additional address information"),
    )


class TikTokParser(BaseMarketplaceParser):
    marketplace_name = "tiktok"

    REQUIRED_ORDER_COLS = [
        "Order ID",
        "Order Status",
        "Seller SKU",
        "Quantity",
        "SKU Subtotal After Discount",
        "Paid Time",
    ]

    REQUIRED_INCOME_COLS = [
        "Order/adjustment ID",
        "Type",
        "Total settlement amount",
        "Total Revenue",
        "Total Fees",
    ]

    # Kolom wajib format Bahasa Indonesia (sejak ~Apr 2026)
    REQUIRED_INCOME_COLS_ID = [
        "ID Pesanan/Penyesuaian",
        "Jenis transaksi",
        "Jumlah penyelesaian pembayaran",
        "Total Pendapatan",
        "Total Biaya",
    ]

    INCOME_SHEET_EN = "Order details"
    INCOME_SHEET_ID = "Detail pesanan"

    INCOME_COL_RENAME_ID = {
        "ID Pesanan/Penyesuaian":       "Order/adjustment ID",
        "Jenis transaksi":              "Type",
        "Jumlah penyelesaian pembayaran": "Total settlement amount",
        "Total Pendapatan":             "Total Revenue",
        "Total Biaya":                  "Total Fees",
        "Diskon platform":              "Platform discounts",
        "Waktu pemesanan":              "Order created time",
        "Waktu pembayaran pesanan":     "_payment_time_id",
        "Biaya komisi platform":        "Platform commission fee",
        "Komisi dinamis":               "Dynamic commission",
        "Biaya layanan cashback bonus": "Bonus cashback service fee",
        "Biaya pemrosesan pesanan":     "Order processing fee",
        "Komisi Afiliasi":              "Affiliate Commission",
        "Komisi mitra afiliasi":        "_affiliate_partner",
        "Komisi Iklan Toko afiliasi":   "Affiliate Shop Ads commission",
        "Komisi iklan toko Mitra Afiliasi": "_affiliate_partner_ads",
    }

    def validate_order_file(self, filepath: Path) -> list[str]:
        errors = []

        try:
            if filepath.suffix.lower() == ".csv":
                df = pd.read_csv(filepath, nrows=3)
            else:
                df = pd.read_excel(filepath, nrows=3)

            df.columns = df.columns.str.strip()

            missing = [c for c in self.REQUIRED_ORDER_COLS if c not in df.columns]
            if missing:
                errors.append(f"Kolom tidak ditemukan: {missing}")

        except Exception as e:
            errors.append(f"File tidak bisa dibaca: {e}")

        return errors

    def validate_income_file(self, filepath: Path) -> list[str]:
        errors = []

        for sheet_name, required_cols, label in [
            (self.INCOME_SHEET_EN, self.REQUIRED_INCOME_COLS, "EN"),
            (self.INCOME_SHEET_ID, self.REQUIRED_INCOME_COLS_ID, "ID"),
        ]:
            try:
                df = pd.read_excel(filepath, sheet_name=sheet_name, nrows=3)
                df.columns = df.columns.str.strip()
                missing = [c for c in required_cols if c not in df.columns]
                if not missing:
                    return []
                errors.append(
                    f"Kolom tidak ditemukan di sheet '{sheet_name}': {missing}"
                )
                return errors
            except Exception:
                continue

        errors.append(
            f"Sheet '{self.INCOME_SHEET_EN}' atau '{self.INCOME_SHEET_ID}' tidak ditemukan. "
            "Pastikan file income dari TikTok Seller Center."
        )
        return errors

    def parse_orders(self, filepath: Path) -> ParsedOrders:
        if filepath.suffix.lower() == ".csv":
            raw = pd.read_csv(
                filepath,
                dtype=str,
                keep_default_na=False,
                encoding="utf-8-sig",
            )
        else:
            raw = pd.read_excel(
                filepath,
                dtype=str,
                keep_default_na=False,
            )

        raw.columns = raw.columns.str.strip()

        for col in raw.columns:
            raw[col] = raw[col].apply(_clean_tiktok_text)

        out = pd.DataFrame(index=raw.index)

        out["order_id"] = _series_clean(raw, "Order ID")
        # Normalize ke lowercase agar konsisten dengan API sync (TIKTOK_STATUS_MAP)
        out["order_status"] = _series_clean(raw, "Order Status").str.lower()
        out["seller_sku"] = _series_clean(raw, "Seller SKU")
        out["variation"] = _series_clean(raw, "Variation")
        out["product_name"] = _series_clean(raw, "Product Name")

        out["quantity"] = _series_number(raw, "Quantity").astype(int)
        out["net_sales"] = _series_number(raw, "SKU Subtotal After Discount")
        out["handling_fee"] = _series_number(raw, "Handling Fee")

        out["paid_time"] = _series_datetime(raw, "Paid Time")
        out["created_time"] = _series_datetime(raw, "Created Time")

        out["channel"] = _series_clean(raw, "Purchase Channel")
        out["buyer_username"] = _series_clean(raw, "Buyer Username")

        out["order_substatus"] = _series_clean(raw, "Order Substatus")
        out["cancelation_return_type"] = _series_clean_alt(
            raw,
            ["Cancelation/Return Type", "Cancellation/Return Type"],
        )
        out["payment_method"] = _series_clean(raw, "Payment Method")

        out["cancel_by"] = _series_clean(raw, "Cancel By")
        out["cancel_reason"] = _series_clean(raw, "Cancel Reason")

        out["fulfillment_type"] = _series_clean(raw, "Fulfillment Type")
        out["warehouse_name"] = _series_clean(raw, "Warehouse Name")
        out["tracking_id"] = _series_clean(raw, "Tracking ID")
        out["delivery_option"] = _series_clean(raw, "Delivery Option")
        out["shipping_provider_name"] = _series_clean(raw, "Shipping Provider Name")

        out["recipient_name"] = _series_clean(raw, "Recipient")
        out["recipient_phone"] = _series_clean(raw, "Phone #")
        out["zipcode"] = _series_clean(raw, "Zipcode")
        out["country"] = _series_clean(raw, "Country")
        out["province"] = _series_clean(raw, "Province")
        out["city"] = _series_clean(raw, "Regency and City")
        out["district"] = _series_clean(raw, "Districts")
        out["village"] = _series_clean(raw, "Villages")
        out["detail_address"] = _series_clean(raw, "Detail Address")
        out["additional_address_info"] = _series_clean(raw, "Additional address information")

        # Key hash untuk analisis alamat/phone tanpa menampilkan data sensitif mentah.
        # Pakai canonical helper agar identik dengan key dari API sync (tiktok_sync.py).
        out["address_key"] = raw.apply(_address_key_from_row, axis=1)
        out["phone_key"] = _series_clean(raw, "Phone #").apply(canonical_phone_key)
        out["recipient_key"] = _series_clean(raw, "Recipient").apply(canonical_recipient_key)

        out["order_amount"] = _series_number(raw, "Order Amount")
        out["original_shipping_fee"] = _series_number(raw, "Original Shipping Fee")
        out["shipping_fee_after_discount"] = _series_number(raw, "Shipping Fee After Discount")
        out["shipping_fee_seller_discount"] = _series_number(raw, "Shipping Fee Seller Discount")
        out["shipping_fee_platform_discount"] = _series_number(raw, "Shipping Fee Platform Discount")

        out["rts_time"] = _series_datetime(raw, "RTS Time")
        out["shipped_time"] = _series_datetime(raw, "Shipped Time")
        out["delivered_time"] = _series_datetime(raw, "Delivered Time")
        out["cancelled_time"] = _series_datetime_alt(
            raw,
            ["Cancelled Time", "Canceled Time"],
        )

        out["marketplace"] = "tiktok"

        # Internal TikTok SKU ID (untuk mapping ke synced_products promo).
        # CSV biasanya tidak punya product_id (parent), hanya SKU ID (variant).
        out["tiktok_sku_id"] = _series_clean(raw, "SKU ID")
        out["tiktok_product_id"] = _series_clean(raw, "Product ID")

        out["bulan"] = out["paid_time"].dt.to_period("M").astype(str)

        mask_no_paid = out["paid_time"].isna() | out["bulan"].isin(["NaT", "nan", "None"])
        out.loc[mask_no_paid, "bulan"] = (
            out.loc[mask_no_paid, "created_time"]
            .dt.to_period("M")
            .astype(str)
        )

        out["seller_sku"] = out["seller_sku"].fillna("").astype(str)
        mask_empty_sku = out["seller_sku"].str.strip() == ""

        if mask_empty_sku.any():
            if "variation" in out.columns:
                out.loc[mask_empty_sku, "seller_sku"] = (
                    out.loc[mask_empty_sku, "variation"]
                    .fillna("")
                    .astype(str)
                    .str.strip()
                )

                mask_empty_sku = out["seller_sku"].str.strip() == ""

            if mask_empty_sku.any() and "SKU ID" in raw.columns:
                out.loc[mask_empty_sku, "seller_sku"] = (
                    raw.loc[mask_empty_sku, "SKU ID"]
                    .fillna("")
                    .astype(str)
                    .str.strip()
                )

                mask_empty_sku = out["seller_sku"].str.strip() == ""

            if mask_empty_sku.any():
                out.loc[mask_empty_sku, "seller_sku"] = (
                    "UNKNOWN__" + out.loc[mask_empty_sku, "order_id"].astype(str)
                )

        out["order_item_key"] = out["order_id"].astype(str) + "__" + out["seller_sku"].astype(str)

        # Jika ada duplikat order_item_key, tambahkan suffix supaya tidak bentrok primary key.
        dup_mask = out["order_item_key"].duplicated(keep=False)
        if dup_mask.any():
            dup_no = out.groupby("order_item_key").cumcount() + 1
            out.loc[dup_mask, "order_item_key"] = (
                out.loc[dup_mask, "order_item_key"] + "__" + dup_no.loc[dup_mask].astype(str)
            )

        cols = [
            "order_item_key",
            "order_id",
            "seller_sku",
            "tiktok_sku_id",
            "tiktok_product_id",
            "variation",
            "product_name",
            "quantity",
            "net_sales",
            "handling_fee",
            "order_status",
            "paid_time",
            "bulan",
            "marketplace",
            "channel",
            "buyer_username",

            "order_substatus",
            "cancelation_return_type",
            "payment_method",
            "cancel_by",
            "cancel_reason",
            "fulfillment_type",
            "warehouse_name",
            "tracking_id",
            "delivery_option",
            "shipping_provider_name",
            "recipient_name",
            "recipient_phone",
            "zipcode",
            "country",
            "province",
            "city",
            "district",
            "village",
            "detail_address",
            "additional_address_info",
            "address_key",
            "phone_key",
            "recipient_key",
            "order_amount",
            "original_shipping_fee",
            "shipping_fee_after_discount",
            "shipping_fee_seller_discount",
            "shipping_fee_platform_discount",
            "rts_time",
            "shipped_time",
            "delivered_time",
            "cancelled_time",
        ]

        cols = [c for c in cols if c in out.columns]

        return ParsedOrders(df=out[cols])

    def parse_income(self, filepath: Path) -> ParsedIncome:
        is_indonesian = False
        try:
            df = pd.read_excel(
                filepath,
                sheet_name=self.INCOME_SHEET_EN,
                dtype={"Order/adjustment ID": str},
            )
        except Exception:
            df = pd.read_excel(
                filepath,
                sheet_name=self.INCOME_SHEET_ID,
                dtype={"ID Pesanan/Penyesuaian": str},
            )
            is_indonesian = True

        df.columns = df.columns.str.strip()

        if is_indonesian:
            df = df.rename(columns=self.INCOME_COL_RENAME_ID)

            for extra_col, target_col in [
                ("_affiliate_partner",      "Affiliate Commission"),
                ("_affiliate_partner_ads",  "Affiliate Shop Ads commission"),
            ]:
                if extra_col in df.columns:
                    existing = df[target_col].apply(_to_number) if target_col in df.columns else pd.Series(0.0, index=df.index)
                    df[target_col] = existing + df[extra_col].apply(_to_number)
                    df = df.drop(columns=[extra_col])

            df["Type"] = df["Type"].apply(_clean_tiktok_text)
            df = df[df["Type"] == "Pesanan"].copy()

            # Derive settled_time dari settlement_amount:
            # Kalau settlement_amount != 0 → sudah settle, pakai _payment_time_id sebagai proxy.
            # Kalau 0 → masih pending, settled_time = NaT.
            df["Order settled time"] = pd.NaT
            if "_payment_time_id" in df.columns:
                df["_payment_time_id"] = df["_payment_time_id"].apply(_to_datetime)
                settled_mask = df["Total settlement amount"].apply(_to_number) != 0
                df.loc[settled_mask, "Order settled time"] = df.loc[settled_mask, "_payment_time_id"]
                df = df.drop(columns=["_payment_time_id"])
        else:
            df["Type"] = df["Type"].apply(_clean_tiktok_text)
            df = df[df["Type"] == "Order"].copy()

        for col in df.columns:
            if df[col].dtype == "object":
                df[col] = df[col].apply(_clean_tiktok_text)

        fee_cols = [
            "Total settlement amount",
            "Total Revenue",
            "Total Fees",
            "Platform commission fee",
            "Affiliate Commission",
            "Affiliate Shop Ads commission",
            "Dynamic commission",
            "Bonus cashback service fee",
            "Order processing fee",
            "Shipping cost borne by the platform",
            "Shipping cost paid by the customer",
            "Platform discounts",
        ]
        for col in fee_cols:
            if col in df.columns:
                df[col] = df[col].apply(_to_number)
            else:
                df[col] = 0.0

        for tc in ["Order created time", "Order settled time"]:
            if tc in df.columns and df[tc].dtype == "object":
                df[tc] = df[tc].apply(_to_datetime)

        def _neg_col(col: str) -> pd.Series:
            return df[col].apply(_to_number) if col in df.columns else pd.Series(0.0, index=df.index)

        df["fee_platform"] = _neg_col("Platform commission fee")
        df["fee_dynamic"]  = _neg_col("Dynamic commission")
        df["fee_cashback"] = _neg_col("Bonus cashback service fee")
        df["fee_opf"]      = _neg_col("Order processing fee")
        df["platform_commission"] = (
            df["fee_platform"] + df["fee_dynamic"] + df["fee_cashback"] + df["fee_opf"]
        )

        affiliate_fee_cols = ["Affiliate Commission", "Affiliate Shop Ads commission"]
        df["affiliate_commission"] = (
            sum(df[c].apply(_to_number) for c in affiliate_fee_cols if c in df.columns)
            if any(c in df.columns for c in affiliate_fee_cols)
            else 0.0
        )

        df = df.rename(columns={
            "Order/adjustment ID":    "order_id",
            "Total settlement amount": "settlement_amount",
            "Total Revenue":          "total_revenue",
            "Total Fees":             "total_fees",
            "Platform discounts":     "platform_discounts",
            "Order settled time":     "settled_time",
        })

        df["marketplace"] = "tiktok"

        cols = [
            "order_id",
            "settlement_amount",
            "total_revenue",
            "total_fees",
            "platform_discounts",
            "settled_time",
            "marketplace",
            "platform_commission",
            "affiliate_commission",
            "fee_platform",
            "fee_dynamic",
            "fee_cashback",
            "fee_opf",
        ]

        cols = [c for c in cols if c in df.columns]

        return ParsedIncome(df=df[cols])

    def _muat_detail(self, filepath: Path) -> pd.DataFrame:
        """Sheet detail transaksi dengan nama kolom Inggris kanonik.

        Dulu retur & iklan hanya membaca sheet "Order details" sehingga berkas
        format Indonesia (sejak ±Apr 2026) gagal dan kerugian retur/iklan GMV
        tidak tercatat (audit U5). Pemetaan kolom sama dengan `parse_income`."""
        try:
            df = pd.read_excel(filepath, sheet_name=self.INCOME_SHEET_EN,
                               dtype={"Order/adjustment ID": str})
            df.columns = df.columns.str.strip()
        except ValueError:
            df = pd.read_excel(filepath, sheet_name=self.INCOME_SHEET_ID,
                               dtype={"ID Pesanan/Penyesuaian": str})
            df.columns = df.columns.str.strip()
            df = df.rename(columns=self.INCOME_COL_RENAME_ID)
            if "Order settled time" not in df.columns and "_payment_time_id" in df.columns:
                df["Order settled time"] = df["_payment_time_id"]
        df["Type"] = df["Type"].apply(_clean_tiktok_text)
        df.loc[df["Type"].fillna("").str.lower() == "pesanan", "Type"] = "Order"
        return df

    def parse_ads_cost(self, filepath: Path) -> list[ParsedAdsCost]:
        df = self._muat_detail(filepath)
        # Label EN: "GMV Payment for TikTok Ads". Label versi Indonesia belum pernah
        # terlihat di berkas toko ini, jadi dicocokkan dari kata "GMV".
        df_gmv = df[df["Type"].fillna("").str.contains("gmv", case=False)].copy()

        if df_gmv.empty:
            return []

        df_gmv["Total settlement amount"] = df_gmv["Total settlement amount"].apply(_to_number)
        df_gmv["Order settled time"] = df_gmv["Order settled time"].apply(_to_datetime)
        df_gmv["bulan"] = df_gmv["Order settled time"].dt.to_period("M").astype(str)

        results = []

        for bulan, group in df_gmv.groupby("bulan"):
            if str(bulan) in ("NaT", "nan", "None"):
                continue

            raw_detail = [
                {
                    "order_id": str(row.get("Order/adjustment ID", "")).strip(),
                    "tanggal": row["Order settled time"].isoformat()
                    if pd.notna(row["Order settled time"])
                    else None,
                    "amount": float(row["Total settlement amount"]),
                }
                for _, row in group.iterrows()
            ]

            results.append(
                ParsedAdsCost(
                    bulan=str(bulan),
                    marketplace="tiktok",
                    tipe="gmv_ads",
                    jumlah=len(group),
                    total_amount=float(group["Total settlement amount"].sum()),
                    raw_detail=raw_detail,
                )
            )

        return results

    def parse_returns(self, filepath: Path) -> list[ParsedReturn]:
        df = self._muat_detail(filepath)
        df = df[df["Type"] == "Order"].copy()

        money_cols = [
            "Total settlement amount",
            "Total Revenue",
            "Total Fees",
            "Refund subtotal after seller discounts",
            "Customer refund",
            "Refund of platform discounts",
        ]

        for col in money_cols:
            if col in df.columns:
                df[col] = df[col].apply(_to_number)
            else:
                df[col] = 0.0

        if "Order settled time" in df.columns:
            df["Order settled time"] = df["Order settled time"].apply(_to_datetime)
        else:
            df["Order settled time"] = pd.NaT

        df["bulan"] = df["Order settled time"].dt.to_period("M").astype(str)

        results = []

        for _, row in df.iterrows():
            settlement = float(row.get("Total settlement amount", 0) or 0)
            total_fees = float(row.get("Total Fees", 0) or 0)
            refund_sub = float(row.get("Refund subtotal after seller discounts", 0) or 0)

            bulan = str(row.get("bulan", ""))
            if bulan in ("NaT", "nan", "None", ""):
                bulan = "unknown"

            order_id = str(row.get("Order/adjustment ID", "")).strip()

            if settlement < 0:
                results.append(
                    ParsedReturn(
                        order_id=order_id,
                        bulan=bulan,
                        marketplace="tiktok",
                        tipe_retur="full_return",
                        refund_subtotal=refund_sub,
                        fees_tetap=total_fees,
                        settlement_retur=settlement,
                        kerugian_komisi=abs(total_fees),
                        kerugian_total=abs(settlement),
                    )
                )

            elif refund_sub < 0 and settlement == 0:
                results.append(
                    ParsedReturn(
                        order_id=order_id,
                        bulan=bulan,
                        marketplace="tiktok",
                        tipe_retur="partial_return",
                        refund_subtotal=refund_sub,
                        fees_tetap=total_fees,
                        settlement_retur=settlement,
                        kerugian_komisi=0.0,
                        kerugian_total=abs(refund_sub),
                    )
                )

        return results