"""Rincian biaya per pesanan dari data dana marketplace → kolom `clean_sales.rincian_biaya`.

Bentuk: {"pendapatan": n, "biaya": {kode: nilai}} — nilai biaya NEGATIF (potongan), dibagi per
item dengan bobot net_sales seperti kolom fee lain. `pendapatan` = dasar potongan marketplace
(TikTok: revenue setelah diskon seller; Shopee: harga deal; Lazada: Item Price Credit).
`lain` menampung selisih sehingga pendapatan + Σbiaya = uang cair persis.
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import CleanSales

LAIN = "lain"

# kode → (label, keterangan). Kode tak dikenal tampil dengan nama aslinya.
LABEL: dict[str, dict[str, tuple[str, str | None]]] = {
    "tiktok": {
        "platform_commission_amount": ("Komisi platform", "Komisi dasar TikTok"),
        "dynamic_commission_amount": ("Komisi dinamis", "Komisi tambahan TikTok per kategori/kampanye"),
        "bonus_cashback_service_fee_amount": ("Biaya program Bonus Cashback", "Ikut program cashback TikTok"),
        "voucher_xtra_service_fee_amount": ("Biaya program Voucher Xtra", "Ikut program voucher TikTok"),
        "sfp_service_fee_amount": ("Biaya program Gratis Ongkir", "Ikut program gratis ongkir TikTok"),
        "pre_order_service_fee_amount": ("Biaya layanan pre-order", "Khusus produk pre-order"),
        "vn_fix_infrastructure_fee": ("Biaya infrastruktur", "Biaya tetap per pesanan"),
        "affiliate_commission_amount": ("Komisi affiliate", "Untuk kreator yang menjualkan"),
        "affiliate_ads_commission_amount": ("Komisi iklan affiliate", "Shop Ads lewat kreator"),
        "affiliate_partner_commission_amount": ("Komisi partner affiliate", "Agensi affiliate"),
        "tap_shop_ads_commission": ("Komisi Shop Ads affiliate (TAP)", "Iklan toko lewat program affiliate"),
        "article_22_income_tax_withheld": ("PPh 22 dipotong", "Pajak dipotong TikTok"),
        "logistics_service_fee": ("Biaya layanan logistik", None),
        "ongkir_seller": ("Ongkir ditanggung Anda", None),
        LAIN: ("Penyesuaian lain", None),
    },
    "shopee": {
        "commission_fee": ("Biaya administrasi", "Komisi dasar Shopee"),
        "service_fee": ("Biaya layanan", "Program Gratis Ongkir XTRA / Cashback XTRA"),
        "seller_transaction_fee": ("Biaya transaksi", "Biaya metode pembayaran"),
        "campaign_fee": ("Biaya kampanye", "Ikut kampanye Shopee"),
        "order_ams_commission_fee": ("Komisi affiliate (AMS)", "Untuk affiliate yang menjualkan"),
        "seller_order_processing_fee": ("Biaya proses pesanan", "Biaya tetap per pesanan"),
        "delivery_seller_protection_fee_premium_amount": ("Premi perlindungan", None),
        "voucher_from_seller": ("Voucher dari Anda", "Voucher toko yang Anda tanggung"),
        "seller_coin_cash_back": ("Cashback koin dari Anda", None),
        LAIN: ("Ongkir & penyesuaian lain", None),
    },
    "lazada": {
        "commission": ("Komisi", "Komisi dasar Lazada"),
        "payment fee": ("Biaya pembayaran", None),
        "order processing fee": ("Biaya proses pesanan", None),
        "free shipping max fee": ("Biaya program Gratis Ongkir Max", None),
        "lazcoins": ("Biaya promo LazCoins", None),
        "affiliate": ("Komisi affiliate", None),
        "promotional charges vouchers": ("Voucher dari Anda", None),
        LAIN: ("Penyesuaian lain", None),
    },
}

AFILIASI = {"tiktok": "affiliate_commission_amount", "shopee": "order_ams_commission_fee", "lazada": "affiliate"}

_TIKTOK_DIABAIKAN = {"affiliate_commission_amount_before_pit"}   # rincian dari komisi affiliate, bukan potongan sendiri
_SHOPEE_BIAYA = ("commission_fee", "service_fee", "seller_transaction_fee", "campaign_fee",
                 "order_ams_commission_fee", "seller_order_processing_fee",
                 "delivery_seller_protection_fee_premium_amount", "voucher_from_seller",
                 "seller_coin_cash_back")
# Biaya marketplace Shopee (platform_commission, CLAUDE.md: admin + layanan + proses +
# transaksi + kampanye + hemat kirim/premi). Voucher & koin seller BUKAN biaya marketplace.
_SHOPEE_PLATFORM = ("commission_fee", "service_fee", "seller_transaction_fee", "campaign_fee",
                    "seller_order_processing_fee", "delivery_seller_protection_fee_premium_amount")


def komisi_shopee(order_income: dict) -> tuple[float, float]:
    """(platform_commission, affiliate_commission) dari `order_income` escrow Shopee, negatif.
    Nama kunci dari data nyata (16 Nov 2026: commission_fee, service_fee,
    seller_transaction_fee, seller_order_processing_fee, order_ams_commission_fee)."""
    platform = -sum(abs(angka(order_income.get(k))) for k in _SHOPEE_PLATFORM)
    ams = angka(order_income.get("order_ams_commission_fee")) or angka(order_income.get("ams_commission_fee"))
    return round(platform, 2), round(-abs(ams), 2)


_LAZADA_GRUP = ("commission", "payment fee", "order processing fee", "free shipping max fee", "lazcoins")


def angka(v) -> float:
    try:
        return float(str(v if v is not None else 0).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def label(marketplace: str, kode: str) -> tuple[str, str | None]:
    return LABEL.get(marketplace, {}).get(kode) or (kode, None)


def _tutup(pendapatan: float, biaya: dict[str, float], cair: float) -> dict:
    biaya = {k: round(v, 2) for k, v in biaya.items() if abs(v) >= 0.005}
    sisa = round(cair - pendapatan - sum(biaya.values()), 2)
    if abs(sisa) >= 1:
        biaya[LAIN] = round(biaya.get(LAIN, 0.0) + sisa, 2)
    return {"pendapatan": round(pendapatan, 2), "biaya": biaya}


def dari_tiktok(txn: dict) -> dict:
    ftb = txn.get("fee_tax_breakdown") or {}
    biaya: dict[str, float] = {}
    for grup in ("fee", "tax"):
        for k, v in (ftb.get(grup) or {}).items():
            if k not in _TIKTOK_DIABAIKAN and not isinstance(v, (dict, list)):
                biaya[k] = biaya.get(k, 0.0) + angka(v)
    logistik = angka((txn.get("shipping_cost_breakdown") or {}).get("logistics_service_fee"))
    if logistik:
        biaya["logistics_service_fee"] = logistik
    ongkir = angka(txn.get("shipping_cost_amount")) - logistik
    if abs(ongkir) >= 1:
        biaya["ongkir_seller"] = ongkir
    return _tutup(angka(txn.get("revenue_amount")), biaya, angka(txn.get("settlement_amount")))


def dari_shopee(order_income: dict, pendapatan: float, cair: float) -> dict:
    biaya = {k: -abs(angka(order_income.get(k))) for k in _SHOPEE_BIAYA}
    if not biaya["order_ams_commission_fee"]:
        biaya["order_ams_commission_fee"] = -abs(angka(order_income.get("ams_commission_fee")))
    return _tutup(pendapatan, biaya, cair)


def dari_lazada(baris: list[dict]) -> dict:
    harga = 0.0
    biaya: dict[str, float] = defaultdict(float)
    for b in baris:
        nama = " ".join(str(b.get("fee_name") or "").lower().split())
        n = angka(b.get("amount"))
        if nama == "item price credit":
            harga += n
            continue
        if "affiliate" in nama:
            kode = "affiliate"
        else:
            kode = next((g for g in _LAZADA_GRUP if g in nama), nama)
        biaya[kode] += n
    return _tutup(harga, biaya, harga + sum(biaya.values()))


def bagi(rincian: dict | None, bobot: float) -> dict | None:
    if not rincian:
        return None
    return {"pendapatan": round(rincian["pendapatan"] * bobot, 2),
            "biaya": {k: round(v * bobot, 2) for k, v in rincian["biaya"].items()}}


MIN_PESANAN = 10      # di bawah ini satu pesanan aneh sudah menggeser persennya → pakai rata-rata toko
_RINGKAS_LABEL = {
    "platform": ("Komisi & biaya platform", None),
    "affiliate": ("Komisi affiliate", None),
    LAIN: ("Biaya lain", None),
}


def _cv(xs: list[float]) -> float:
    m = statistics.fmean(xs)
    return statistics.pstdev(xs) / abs(m) if m else float("inf")


def susun_ringkasan(marketplace: str, baris: list[tuple[float, float, dict[str, float]]],
                    label_fn=label, afiliasi: str | None = None) -> dict:
    """baris = (pendapatan, qty, {kode: nilai}). Persen = potongan / pendapatan saat biaya itu
    muncul; porsi = bagian baris yang terkena. Biaya yang Rupiah-nya lebih stabil daripada
    persennya (mis. biaya infrastruktur Rp1.250) dihitung sebagai biaya tetap."""
    afiliasi = afiliasi if afiliasi is not None else AFILIASI.get(marketplace)
    per: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for dasar, _qty, biaya in baris:
        for k, v in biaya.items():
            if v:
                per[k].append((v, dasar))
    n = len(baris)
    hasil = []
    for kode, isi in per.items():
        rp = [-v for v, _ in isi]
        pct = [-v / d * 100 for v, d in isi]
        tetap = len(isi) >= 3 and kode != afiliasi and _cv(rp) < _cv(pct)
        nama, ket = label_fn(marketplace, kode)
        hasil.append({
            "kode": kode, "label": nama, "keterangan": ket,
            "jenis": "tetap" if tetap else "persen",
            "persen": round(sum(rp) / sum(d for _, d in isi) * 100, 2),
            "rp": round(statistics.fmean(rp)),
            "porsi": round(len(isi) / n, 3),
            "afiliasi": kode == afiliasi,
        })
    dasar_rata = statistics.fmean(d for d, _, _ in baris)
    hasil.sort(key=lambda b: -(b["rp"] if b["jenis"] == "tetap" else b["persen"] / 100 * dasar_rata) * b["porsi"])
    return {
        "biaya": hasil,
        "harga_median": round(statistics.median(d / max(q, 1) for d, q, _ in baris)),
    }


async def ringkasan_produk(db: AsyncSession, marketplace: str, sku: str | None, hari: int) -> dict:
    sejak = datetime.now(timezone.utc) - timedelta(days=hari)
    produk = sku.split("-")[0].strip().lower() if sku else None
    kunci = func.lower(func.split_part(CleanSales.seller_sku, "-", 1))
    dasar_q = [CleanSales.marketplace == marketplace, CleanSales.settlement_status == "lunas",
               CleanSales.is_fake_order.is_not(True), CleanSales.settlement_amount > 0,
               CleanSales.paid_time >= sejak]

    async def ambil(*syarat):
        return (await db.execute(
            select(CleanSales.order_id, CleanSales.quantity, CleanSales.rincian_biaya)
            .where(*dasar_q, CleanSales.rincian_biaya.is_not(None), *syarat)
        )).all()

    sumber, rows = "toko", []
    if produk:
        rows = await ambil(kunci == produk)
        if len({r.order_id for r in rows}) >= MIN_PESANAN:
            sumber = "produk"
        else:
            rows = []
    if not rows:
        rows = await ambil()
    baris = [(float(r.rincian_biaya["pendapatan"]), int(r.quantity or 1), r.rincian_biaya.get("biaya") or {})
             for r in rows if float(r.rincian_biaya.get("pendapatan") or 0) > 0]

    if not baris:
        # Belum ada rincian (data sebelum kolom ini terisi): ringkas dari kolom fee gabungan.
        legacy = (await db.execute(
            select(CleanSales.quantity, CleanSales.net_sales, CleanSales.platform_discounts,
                   CleanSales.total_fees, CleanSales.platform_commission, CleanSales.affiliate_commission)
            .where(*dasar_q, CleanSales.net_sales > 0)
        )).all()
        for r in legacy:
            pf, af, tf = (float(x or 0) for x in (r.platform_commission, r.affiliate_commission, r.total_fees))
            baris.append((float(r.net_sales) + float(r.platform_discounts or 0), int(r.quantity or 1),
                          {"platform": pf, "affiliate": af, LAIN: tf - pf - af}))
        if not baris:
            return {"marketplace": marketplace, "sumber": "kosong", "baris": 0, "hari": hari, "biaya": []}
        return {"marketplace": marketplace, "sumber": "ringkas", "baris": len(baris), "hari": hari,
                **susun_ringkasan(marketplace, baris, lambda _m, k: _RINGKAS_LABEL[k], "affiliate")}

    return {"marketplace": marketplace, "sumber": sumber, "produk": produk if sumber == "produk" else None,
            "baris": len(baris), "pesanan": len({r.order_id for r in rows}), "hari": hari,
            **susun_ringkasan(marketplace, baris)}
