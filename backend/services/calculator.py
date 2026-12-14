import re

import pandas as pd
import numpy as np
from config.profil import SKU_DARI_VARIASI


VALID_ORDER_STATUS = {"Selesai", "selesai", "Completed", "completed"}


def calculate_profit(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()

    # Laba hanya dihitung utk order yg SUDAH settle ('lunas'). Order 'selesai' tapi
    # 'belum_turun' (fee belum turun, total_fees=0) kalau dihitung akan overstate
    # laba (net_sales penuh tanpa potong fee). Order belum-settle masuk ke "pending"
    # di aggregate_profit, bukan ke laba. Begitu fee turun di sync berikutnya,
    # order pindah ke 'lunas' dan baru dihitung labanya.
    # net_sales > 0: termasuk penjualan harga sangat rendah (mis. "harga bocor"
    # Smart Growth yg dijual Rp 100) — itu KERUGIAN NYATA (barang terkirim, seller
    # kena fee + rugi HPP), WAJIB dihitung, bukan artefak. Jangan di-exclude.
    mask_bisa_hitung = (
        df["order_status"].isin(VALID_ORDER_STATUS)
        & (df["net_sales"] > 0)
        & (df["settlement_status"] == "lunas")
    )

    df["hpp_total"]   = None
    df["laba_kotor"]  = None
    df["laba_bersih"] = None
    df["margin_pct"]  = None

    if mask_bisa_hitung.any():
        d = df.loc[mask_bisa_hitung].copy()

        d["hpp_per_unit"] = d["hpp_per_unit"].fillna(0)
        d["hpp_total"] = (d["hpp_per_unit"] * d["quantity"]).round(2)

        # laba_kotor DI-ANCHOR ke settlement_amount — uang yang benar-benar masuk
        # rekening. Merakit ulang dari (net_sales + platform_discounts + total_fees)
        # MELESET: diuji atas 92 baris lunas Sep 2026, rakitan itu menghasilkan
        # 13.037.386 sedangkan settlement nyata 12.249.477 → laba kelebihan 6,4%,
        # karena tidak seluruh platform_discounts benar-benar sampai ke seller
        # (hanya ~59%-nya). Shopee sudah menghitung total_fees mundur dari escrow
        # sehingga rakitannya persis sama dengan settlement — untuk Shopee ini
        # tidak mengubah apa pun; yang terkoreksi adalah TikTok.
        #
        # handling_fee = biaya COD yang dibayar pembeli, BUKAN biaya seller → tidak masuk.
        estimasi = (
            d["net_sales"]
            + d["platform_discounts"].fillna(0)
            + d["total_fees"].fillna(0)
        )
        settle = d["settlement_amount"].fillna(0) if "settlement_amount" in d else 0
        # Baris lunas yang settlement-nya kosong (celah data) tetap pakai estimasi,
        # daripada labanya jatuh ke nol dan menghilang dari laporan.
        d["laba_kotor"] = np.where(settle > 0, settle, estimasi).round(2)

        d["laba_bersih"] = (d["laba_kotor"] - d["hpp_total"]).round(2)

        d["margin_pct"] = (
            (d["laba_bersih"] / d["net_sales"].replace(0, np.nan)) * 100
        ).round(2).clip(lower=-99999.99, upper=99999.99)   # cegah overflow NUMERIC(10,2)

        df.loc[mask_bisa_hitung, ["hpp_total", "laba_kotor", "laba_bersih", "margin_pct"]] = \
            d[["hpp_total", "laba_kotor", "laba_bersih", "margin_pct"]]

    return df


_SEPARATOR_SKU = re.compile(r"-|^\d+$|^shopee_", re.I)


def _sku_dari_variasi(peta: dict, variation: str) -> str | None:
    """Old orders with a product-level SKU plus "Set - Cream,LD 110" -> the listing's SKU (config/profil.SKU_DARI_VARIASI),
    so one item's profit is not split between two keys."""
    teks = re.sub(r"^\s*set\s*-\s*", "", variation, flags=re.I)
    bagian = [b.strip().lower() for b in teks.split(",")]
    if len(bagian) != 2:
        return None
    warna, ukuran = peta["warna"].get(bagian[0]), peta["ukuran"].get(bagian[1])
    return f"{peta['awalan']}-{warna}-{ukuran}" if warna and ukuran else None


def _bagian_variasi(variation: str) -> list[str] | None:
    """"Black, All Size" → [Black, All Size]; "Army - One Set" / "Terakota-Nemesia Blouse"
    → [Army, One Set]; "Abu-Abu, XL" → [Abu-Abu, XL]."""
    if "," in variation:
        bagian = [b.strip() for b in variation.split(",") if b.strip()]
        if any(" - " in b for b in bagian):      # "Set - Cream,LD 110": pola khusus, lihat Gardenia
            return None
    elif variation.count(" - ") == 1:
        bagian = [b.strip() for b in variation.split(" - ")]
    elif variation.count("-") == 1:
        bagian = [b.strip() for b in variation.split("-")]
    elif "-" in variation:
        return None
    else:
        bagian = [variation]
    return bagian if 1 <= len(bagian) <= 2 and all(bagian) else None


def _nama_dasar(sku: str, kata_varian: set[str]) -> str:
    """Buang warna/ukuran yang sudah tertulis di ujung SKU judul, mis.
    "Kemeja Kriwul Putih All Size" → "Kemeja Kriwul", supaya tidak jadi
    "Kemeja Kriwul Putih All Size-Hitam-All Size"."""
    dasar = sku
    berubah = True
    while berubah:
        berubah = False
        for k in sorted(kata_varian, key=len, reverse=True):
            if dasar.lower().endswith(" " + k):
                dasar = dasar[: -len(k) - 1].rstrip()
                berubah = True
                break
    return dasar or sku


def sku_berwarna(sku, variation, paksa: bool = False, kata_varian: set[str] | None = None) -> str:
    """SKU polos ("Ixora", "Kirana Blouse") + variation pesanan ("Black, All Size") → "Ixora-Black-All Size".

    Bentuk itu sama dengan SKU di listing (Ixora-Black-All Size), jadi laba, stok, dan
    alias membaca produk yang sama. Hanya SKU polos yang diperluas; yang sudah berwarna,
    angka murni, atau variation yang tidak terbaca dibiarkan.
    Hanya mengubah KUNCI kelompok — HPP sudah menempel per baris sebelum agregasi,
    jadi total laba tidak berubah, hanya terpecah per warna.
    """
    if not isinstance(sku, str) or not isinstance(variation, str):
        return sku
    sku, variation = sku.strip(), variation.strip()
    if sku.lower() in SKU_DARI_VARIASI:
        return _sku_dari_variasi(SKU_DARI_VARIASI[sku.lower()], variation) or sku
    if not sku or not variation or _SEPARATOR_SKU.search(sku):
        return sku
    bagian = _bagian_variasi(variation)
    if not bagian:
        return sku
    # SKU ber-spasi bisa nama model polos ("Kirana Blouse") atau sudah memuat varian
    # ("alena dress coksu l"); yang kedua tidak diperluas lagi.
    # `paksa`: SKU itu terbukti menyatukan ≥2 variasi, jadi tetap dipecah.
    # Variasi yang mengulang nama produk ("Terakota-Nemesia Blouse") cukup warnanya.
    bagian = [b for b in bagian if b.lower() != sku.lower()] or bagian
    kata = {b.lower() for b in bagian} | (kata_varian or set())
    if not paksa and " " in sku and bagian[0].lower() in sku.lower():
        # SKU judul yang sudah memuat varian di ujungnya ("Kemeja Kriwul Lime All Size")
        # diseragamkan jadi "Kemeja Kriwul-Lime-All Size"; selain itu dibiarkan.
        dasar = _nama_dasar(sku, kata)
        return "-".join([dasar, *bagian]) if dasar != sku else sku
    return "-".join([_nama_dasar(sku, kata), *bagian])


def aggregate_profit(df: pd.DataFrame) -> pd.DataFrame:
    if "variation" in df.columns:
        df = df.copy()
        banyak = df.groupby("seller_sku")["variation"].nunique()
        kata: dict[str, set[str]] = {}
        for s, v in zip(df["seller_sku"], df["variation"]):
            if isinstance(s, str) and isinstance(v, str):
                kata.setdefault(s, set()).update(x.lower() for x in (_bagian_variasi(v.strip()) or []))
        df["seller_sku"] = [sku_berwarna(s, v, paksa=banyak.get(s, 0) >= 2, kata_varian=kata.get(s))
                            for s, v in zip(df["seller_sku"], df["variation"])]
    df_settled = df[df["laba_bersih"].notna()].copy()
    df_pending  = df[df["laba_bersih"].isna() & df["order_status"].isin(VALID_ORDER_STATUS)].copy()

    pending_counts = (
        df_pending.groupby(["bulan", "seller_sku", "marketplace"])
        .size()
        .reset_index(name="jumlah_pending")
    )

    if df_settled.empty:
        return pd.DataFrame()

    agg = df_settled.groupby(["bulan", "seller_sku", "marketplace"]).agg(
        nama_produk    = ("product_name",    "first"),
        qty            = ("quantity",         "sum"),
        net_sales      = ("net_sales",        "sum"),
        total_fees     = ("total_fees",       "sum"),
        platform_disc  = ("platform_discounts", "sum"),
        handling_fee   = ("handling_fee",     "sum"),
        hpp_per_unit   = ("hpp_per_unit",     "first"),
        hpp_total      = ("hpp_total",        "sum"),
        laba_kotor     = ("laba_kotor",       "sum"),
        laba_bersih    = ("laba_bersih",      "sum"),
        jumlah_order   = ("order_id",         "nunique"),
    ).reset_index()

    agg["margin_pct"] = (
        (agg["laba_bersih"] / agg["net_sales"].replace(0, np.nan)) * 100
    ).round(2).clip(lower=-99999.99, upper=99999.99)   # cegah overflow NUMERIC(10,2)

    agg = agg.merge(pending_counts, on=["bulan", "seller_sku", "marketplace"], how="left")
    agg["jumlah_pending"] = agg["jumlah_pending"].fillna(0).astype(int)

    for col in ["net_sales", "total_fees", "platform_disc", "handling_fee",
                "hpp_total", "laba_kotor", "laba_bersih"]:
        agg[col] = agg[col].round(2)

    return agg
