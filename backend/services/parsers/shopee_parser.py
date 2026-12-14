from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from services.parsers.base_parser import (
    BaseMarketplaceParser, ParsedOrders, ParsedIncome, ParsedReturn,
)
from services.key_helpers import (
    phone_key as canonical_phone_key,
    address_key as canonical_address_key,
    recipient_key as canonical_recipient_key,
)


INCOME_HEADER_ROW = 5   # baris index 5 = baris ke-6 di Excel

FEE_COLS = [
    "Biaya Administrasi",
    "Biaya Layanan",
    "Biaya Proses Pesanan",
    "Biaya Transaksi",
    "Biaya Program Hemat Biaya Kirim",
    "Biaya Kampanye",
    "Biaya Komisi AMS",
    "Premi",
]


def _clean(val) -> str | None:
    if val is None:
        return None
    try:
        if pd.isna(val):
            return None
    except Exception:
        pass
    text = str(val).replace("\t", " ").strip()
    if not text or text.lower() in ("nan", "none", "nat", "null", "-"):
        return None
    return text


def _shopee_price(val) -> float:
    text = _clean(val)
    if not text:
        return 0.0
    if "," in text:
        # Format Indonesia penuh: titik ribuan, koma desimal ("1.250.000,50")
        text = text.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", text):
        # Titik sebagai pemisah ribuan ("179.900")
        text = text.replace(".", "")
    # Selain itu titik = desimal ("179900.5") — dulu dihapus jadi 10× (audit U13)
    try:
        return float(text)
    except ValueError:
        return 0.0


def _dt(val):
    text = _clean(val)
    if not text:
        return pd.NaT
    return pd.to_datetime(text, dayfirst=False, errors="coerce")


def _get(df: pd.DataFrame, col: str, default=None) -> pd.Series:
    if col in df.columns:
        return df[col]
    return pd.Series([default] * len(df), index=df.index)


class ShopeeParser(BaseMarketplaceParser):
    marketplace_name = "shopee"

    REQUIRED_ORDER_COLS = [
        "No. Pesanan",
        "Status Pesanan",
        "Nomor Referensi SKU",
        "Jumlah",
        "Dibayar Pembeli",
        "Waktu Pembayaran Dilakukan",
    ]

    REQUIRED_INCOME_COLS = [
        "No. Pesanan",
        "Total Penghasilan",
        "Harga Asli Produk",
        "Tanggal Dana Dilepaskan",
    ]

    def validate_order_file(self, filepath: Path) -> list[str]:
        errors: list[str] = []
        try:
            df = pd.read_excel(filepath, nrows=3, dtype=str)
            df.columns = df.columns.str.strip()
            missing = [c for c in self.REQUIRED_ORDER_COLS if c not in df.columns]
            if missing:
                errors.append(f"Kolom tidak ditemukan di file pesanan Shopee: {missing}")
        except Exception as e:
            errors.append(f"File pesanan tidak bisa dibaca: {e}")
        return errors

    def validate_income_file(self, filepath: Path) -> list[str]:
        errors: list[str] = []
        try:
            df = pd.read_excel(filepath, sheet_name="Income", header=INCOME_HEADER_ROW, nrows=3, dtype=str)
            df.columns = df.columns.str.strip()
            missing = [c for c in self.REQUIRED_INCOME_COLS if c not in df.columns]
            if missing:
                errors.append(
                    f"Kolom tidak ditemukan di sheet 'Income' file income Shopee: {missing}"
                )
        except Exception as e:
            errors.append(
                f"File income tidak bisa dibaca atau sheet 'Income' tidak ada: {e}"
            )
        return errors

    def parse_orders(self, filepath: Path) -> ParsedOrders:
        raw = pd.read_excel(filepath, dtype=str, keep_default_na=False)
        raw.columns = raw.columns.str.strip()

        for col in raw.columns:
            raw[col] = raw[col].apply(_clean)

        out = pd.DataFrame(index=raw.index)

        out["order_id"]      = _get(raw, "No. Pesanan").apply(_clean)
        out["order_status"]  = _get(raw, "Status Pesanan").apply(_clean).str.lower()
        out["product_name"]  = _get(raw, "Nama Produk").apply(_clean)
        out["variation"]     = _get(raw, "Nama Variasi").apply(_clean)
        out["quantity"]      = _get(raw, "Jumlah", "0").apply(
            lambda v: int(_shopee_price(v)) if _clean(v) else 1
        )

        out["seller_sku"] = _get(raw, "Nomor Referensi SKU").apply(_clean)
        mask_empty = out["seller_sku"].isna() | (out["seller_sku"].astype(str).str.strip() == "")
        if mask_empty.any():
            out.loc[mask_empty, "seller_sku"] = _get(raw, "SKU Induk").apply(_clean)[mask_empty]
        mask_empty = out["seller_sku"].isna() | (out["seller_sku"].astype(str).str.strip() == "")
        if mask_empty.any():
            out.loc[mask_empty, "seller_sku"] = "UNKNOWN__" + out.loc[mask_empty, "order_id"].astype(str)

        out["net_sales"]    = _get(raw, "Dibayar Pembeli", "0").apply(_shopee_price)
        out["handling_fee"] = 0.0  # Shopee tidak punya handling fee

        out["paid_time"]    = _get(raw, "Waktu Pembayaran Dilakukan").apply(_dt)
        out["created_time"] = _get(raw, "Waktu Pesanan Dibuat").apply(_dt)

        out["bulan"] = out["paid_time"].dt.to_period("M").astype(str)
        mask_no_paid = out["paid_time"].isna() | out["bulan"].isin(["NaT", "nan", "None"])
        out.loc[mask_no_paid, "bulan"] = (
            out.loc[mask_no_paid, "created_time"].dt.to_period("M").astype(str)
        )

        out["buyer_username"] = _get(raw, "Username (Pembeli)").apply(_clean)
        out["payment_method"] = _get(raw, "Metode Pembayaran").apply(_clean)

        out["cancel_reason"]  = _get(raw, "Alasan Pembatalan").apply(_clean)
        out["order_substatus"] = _get(raw, "Status Pembatalan/ Pengembalian").apply(_clean)
        out["cancelation_return_type"] = None
        out["cancel_by"]      = None

        out["tracking_id"]           = _get(raw, "No. Resi").apply(_clean)
        out["delivery_option"]       = _get(raw, "Opsi Pengiriman").apply(_clean)
        out["shipping_provider_name"] = _get(raw, "Opsi Pengiriman").apply(_clean)
        out["fulfillment_type"]      = None
        out["warehouse_name"]        = None

        out["order_amount"] = _get(raw, "Total Pembayaran", "0").apply(_shopee_price)
        out["original_shipping_fee"] = _get(raw, "Ongkos Kirim Dibayar oleh Pembeli", "0").apply(_shopee_price)
        out["shipping_fee_after_discount"] = _get(raw, "Estimasi Potongan Biaya Pengiriman", "0").apply(_shopee_price)
        out["shipping_fee_seller_discount"] = 0.0
        out["shipping_fee_platform_discount"] = 0.0

        out["rts_time"]       = pd.NaT
        out["shipped_time"]   = pd.NaT
        out["delivered_time"] = _get(raw, "Waktu Pesanan Selesai").apply(_dt)
        out["cancelled_time"] = pd.NaT

        out["recipient_name"]  = _get(raw, "Nama Penerima").apply(_clean)
        out["recipient_phone"] = _get(raw, "No. Telepon").apply(_clean)
        out["province"]        = _get(raw, "Provinsi").apply(_clean)
        out["city"]            = _get(raw, "Kota/Kabupaten").apply(_clean)
        out["district"]        = None
        out["village"]         = None
        out["zipcode"]         = None
        out["country"]         = "Indonesia"

        out["detail_address"]         = _get(raw, "Alamat Pengiriman").apply(_clean)
        out["additional_address_info"] = None

        # Hash address, phone, recipient untuk COD risk — pakai canonical helper
        # supaya konsisten dengan tiktok parser + API sync.
        def _address_hash(row) -> str | None:
            return canonical_address_key(
                country=row.get("country"),
                province=row.get("province"),
                city=row.get("city"),
                detail_address=row.get("detail_address"),
            )

        out["address_key"]   = out.apply(_address_hash, axis=1)
        out["phone_key"]     = out["recipient_phone"].apply(canonical_phone_key)
        out["recipient_key"] = out["recipient_name"].apply(canonical_recipient_key)

        out["marketplace"] = "shopee"

        out["order_item_key"] = (
            out["order_id"].astype(str) + "__" + out["seller_sku"].astype(str)
        )

        dup_mask = out["order_item_key"].duplicated(keep=False)
        if dup_mask.any():
            dup_no = out.groupby("order_item_key").cumcount() + 1
            out.loc[dup_mask, "order_item_key"] = (
                out.loc[dup_mask, "order_item_key"]
                + "__"
                + dup_no.loc[dup_mask].astype(str)
            )

        cols = [
            "order_item_key", "order_id", "seller_sku", "variation", "product_name",
            "quantity", "net_sales", "handling_fee", "order_status",
            "paid_time", "bulan", "marketplace",
            "buyer_username", "payment_method",
            "order_substatus", "cancelation_return_type", "cancel_by", "cancel_reason",
            "fulfillment_type", "warehouse_name", "tracking_id",
            "delivery_option", "shipping_provider_name",
            "recipient_name", "recipient_phone",
            "zipcode", "country", "province", "city", "district", "village",
            "detail_address", "additional_address_info",
            "address_key", "phone_key", "recipient_key",
            "order_amount", "original_shipping_fee",
            "shipping_fee_after_discount",
            "shipping_fee_seller_discount", "shipping_fee_platform_discount",
            "rts_time", "shipped_time", "delivered_time", "cancelled_time",
        ]
        cols = [c for c in cols if c in out.columns]

        return ParsedOrders(df=out[cols])

    def parse_income(self, filepath: Path) -> ParsedIncome:
        df = pd.read_excel(
            filepath,
            sheet_name="Income",
            header=INCOME_HEADER_ROW,
        )
        df.columns = df.columns.str.strip()

        df = df[df["No. Pesanan"].apply(_clean).notna()].copy()

        for col in ["Harga Asli Produk", "Total Diskon Produk", "Diskon Produk dari Shopee",
                    "Total Penghasilan"] + FEE_COLS:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
            else:
                df[col] = 0.0

        df["total_fees"] = sum(df[col] for col in FEE_COLS if col in df.columns)

        SHOPEE_PLATFORM_FEE_COLS = [
            "Biaya Administrasi", "Biaya Layanan", "Biaya Proses Pesanan",
            "Biaya Transaksi", "Biaya Kampanye",
            "Biaya Program Hemat Biaya Kirim", "Premi",
        ]
        df["platform_commission"] = sum(
            df[c] for c in SHOPEE_PLATFORM_FEE_COLS if c in df.columns
        ) if any(c in df.columns for c in SHOPEE_PLATFORM_FEE_COLS) else 0.0

        df["affiliate_commission"] = df["Biaya Komisi AMS"] if "Biaya Komisi AMS" in df.columns else 0.0

        df["platform_discounts"] = df["Diskon Produk dari Shopee"].fillna(0.0)

        df["settlement_amount"] = df["Total Penghasilan"].fillna(0.0)

        if "Tanggal Dana Dilepaskan" in df.columns:
            df["settled_time"] = pd.to_datetime(df["Tanggal Dana Dilepaskan"], errors="coerce")
        else:
            df["settled_time"] = pd.NaT

        df = df.rename(columns={"No. Pesanan": "order_id"})
        df["marketplace"] = "shopee"

        cols = ["order_id", "settlement_amount", "total_fees", "platform_discounts",
                "settled_time", "marketplace", "platform_commission", "affiliate_commission"]
        cols = [c for c in cols if c in df.columns]

        return ParsedIncome(df=df[cols])

    def parse_returns(self, filepath: Path) -> list[ParsedReturn]:
        """
        Parse retur dari income file Shopee (sheet "Income").

        Logika deteksi retur:
        - Full return  : Total Penghasilan < 0
                         (settlement negatif — seller tidak dapat uang, malah dikurangi)
        - Partial return: Jumlah Pengembalian Dana ke Pembeli > 0
                         AND Total Penghasilan == 0
                         (ada refund parsial tapi settlement nol)
        """
        df = pd.read_excel(
            filepath,
            sheet_name="Income",
            header=INCOME_HEADER_ROW,
        )
        df.columns = df.columns.str.strip()

        df = df[df["No. Pesanan"].apply(_clean).notna()].copy()

        NUM_COLS = ["Total Penghasilan", "Jumlah Pengembalian Dana ke Pembeli"] + FEE_COLS

        for col in NUM_COLS:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
            else:
                df[col] = 0.0

        if "Tanggal Dana Dilepaskan" in df.columns:
            df["_settled"] = pd.to_datetime(df["Tanggal Dana Dilepaskan"], errors="coerce")
        else:
            df["_settled"] = pd.NaT

        df["_bulan"] = df["_settled"].dt.to_period("M").astype(str)

        df["_total_fees"] = sum(df[col] for col in FEE_COLS if col in df.columns)

        results: list[ParsedReturn] = []

        for _, row in df.iterrows():
            order_id = _clean(row.get("No. Pesanan")) or ""
            if not order_id:
                continue

            settlement = float(row.get("Total Penghasilan", 0) or 0)
            refund_to_buyer = float(row.get("Jumlah Pengembalian Dana ke Pembeli", 0) or 0)
            total_fees = float(row.get("_total_fees", 0) or 0)

            bulan = str(row.get("_bulan", ""))
            if bulan in ("NaT", "nan", "None", ""):
                bulan = "unknown"

            if settlement < 0:
                # Full return: seller rugi sebesar abs(settlement)
                # Fee yang tetap ditagih = abs(total_fees) karena biasanya negatif
                results.append(ParsedReturn(
                    order_id=order_id,
                    bulan=bulan,
                    marketplace="shopee",
                    tipe_retur="full_return",
                    refund_subtotal=refund_to_buyer,
                    fees_tetap=total_fees,
                    settlement_retur=settlement,
                    kerugian_komisi=abs(total_fees),
                    kerugian_total=abs(settlement),
                ))

            elif refund_to_buyer > 0 and settlement == 0:
                # Partial return: ada refund ke pembeli tapi seller tidak dapat/kehilangan settlement
                results.append(ParsedReturn(
                    order_id=order_id,
                    bulan=bulan,
                    marketplace="shopee",
                    tipe_retur="partial_return",
                    refund_subtotal=refund_to_buyer,
                    fees_tetap=total_fees,
                    settlement_retur=0.0,
                    kerugian_komisi=0.0,
                    kerugian_total=refund_to_buyer,
                ))

        return results
