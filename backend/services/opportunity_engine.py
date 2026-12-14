from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger

logger = get_logger(__name__)

from models.models import CleanSales, MasterSKU
from services.stock_sync import _kunci

VELO_MIN = 3        # qty/bln minimum agar sebuah SKU dipertimbangkan (buang noise)
VELO_HIGH = 20      # qty/bln → severity high
VELO_MED = 8        # qty/bln → severity medium
PRICE_GAP_HIGH = 0.30   # selisih harga antar-mp > 30% = high
PRICE_GAP_MED = 0.18    # > 18% = medium
STOCK_LOW = 10      # stok <= ini + laku cepat = stockout risk

DROP_WINDOW_DAYS = 14      # bandingkan 14 hari terakhir vs 14 hari sebelumnya
DROP_MIN_BASELINE = 5      # qty minimum di window sebelumnya (buang produk intermiten)
DROP_PCT_MED = 0.30        # turun >= 30% → medium
DROP_PCT_HIGH = 0.60       # turun >= 60% → high

_MP_LABEL = {"tiktok": "TikTok", "shopee": "Shopee", "lazada": "Lazada"}
_OMZET_BULANAN = {"gap_listing", "price_uncompetitive", "no_promo", "stockout_fast", "sales_drop"}


def _rp(x: float) -> str:
    return f"{x:,.0f}".replace(",", ".")


_JUDUL_GABUNGAN = {
    "gap_listing": "{p} belum aktif di {mp}",
    "no_promo": "{p} laku tapi tanpa promo di {mp}",
    "stockout_fast": "{p}: {n} varian laku cepat, stok tipis",
    "sales_drop": "{p}: {n} varian penjualannya turun",
}


def gabung_per_produk(opps: list[dict]) -> list[dict]:
    """Rules run per canonical SKU (variant), so one product used to show up once per colour/size
    ("Aster belum aktif di Shopee" x4). Merge same type + marketplace + product into one card.
    Executable items stay separate: each carries the exact SKU it would write to."""
    grup: dict[tuple, list[dict]] = {}
    hasil: list[dict] = []
    for o in opps:
        if o.get("executable") or not o.get("product_name"):
            hasil.append(o)
            continue
        grup.setdefault((o["type"], o["marketplace"], o["product_name"]), []).append(o)
    rank = {"high": 0, "medium": 1, "low": 2}
    for (tipe, mp, nama), xs in grup.items():
        if len(xs) == 1:
            hasil.append(xs[0])
            continue
        xs.sort(key=lambda o: -o["potensi_omzet_bulan"])
        o = dict(xs[0])
        o["severity"] = min((x["severity"] for x in xs), key=lambda v: rank.get(v, 3))
        o["potensi_omzet_bulan"] = sum(x["potensi_omzet_bulan"] for x in xs)
        o["varian"] = len(xs)
        o["canonical_skus"] = [x.get("canonical_sku") for x in xs]
        if tipe in _JUDUL_GABUNGAN:
            o["title"] = _JUDUL_GABUNGAN[tipe].format(p=nama, mp=_MP_LABEL.get(mp, mp), n=len(xs))
        if tipe == "gap_listing":
            qty = sum(x["metrics"].get("qty_mo", 0) for x in xs)
            o["detail"] = (f"{len(xs)} varian laku total ~{qty:.0f}/bln di kanal lain, "
                           f"belum listing/aktif di {_MP_LABEL.get(mp, mp)}.")
        else:
            o["detail"] = f"{xs[0]['detail']} (+{len(xs) - 1} varian lain)"
        hasil.append(o)
    return hasil


def _sev_from_velo(v: float) -> str:
    if v >= VELO_HIGH:
        return "high"
    if v >= VELO_MED:
        return "medium"
    return "low"


def _sales_drop_stock_message(stock: int | None) -> tuple[str, str]:
    if stock is None:
        return "Stok efektif belum diketahui.", "Periksa stok dan penyebab penurunan penjualan."
    if stock <= STOCK_LOW:
        return f"Sisa stok {stock}, penurunan kemungkinan karena stok menipis.", "Cek & restock: penurunan sejalan dgn stok menipis."
    return "Stok masih ada: cek harga, promo yg berakhir, atau pergeseran demand.", "Analisis penyebab lalu dorong ulang (promo/iklan/harga)."


MIN_UNIT_HARGA_NYATA = 3   # unit terjual 60 hari agar rata-rata harga bayar layak dipakai


async def _harga_nyata_map(db: AsyncSession, sku_to_canon: dict[str, str]) -> dict[tuple[str, str], float]:
    """(marketplace, canonical_sku) -> uang per unit yang diterima toko (net_sales/qty, 60 hari).
    Dipakai untuk POTENSI OMZET (uang), bukan untuk membandingkan harga antar marketplace:
    rata-rata ini mencampur periode campaign, voucher, dan subsidi platform yang berbeda tiap kanal."""
    since = datetime.now(timezone.utc) - timedelta(days=60)
    ts = func.coalesce(CleanSales.paid_time, CleanSales.created_at)
    rows = (await db.execute(
        select(CleanSales.marketplace, CleanSales.seller_sku,
               func.sum(CleanSales.quantity).label("qty"), func.sum(CleanSales.net_sales).label("ns"))
        .where(ts >= since, CleanSales.is_fake_order == False,  # noqa: E712
               CleanSales.order_status != "dibatalkan", CleanSales.net_sales > 0)
        .group_by(CleanSales.marketplace, CleanSales.seller_sku)
    )).all()
    agg: dict[tuple[str, str], list[float]] = {}
    for r in rows:
        if not r.seller_sku:
            continue
        k = (r.marketplace, sku_to_canon.get(r.seller_sku, r.seller_sku))
        a = agg.setdefault(k, [0.0, 0.0])
        a[0] += float(r.qty or 0)
        a[1] += float(r.ns or 0)
    return {k: ns / q for k, (q, ns) in agg.items() if q >= MIN_UNIT_HARGA_NYATA}


async def _harga_tayang_map(db: AsyncSession, items: list[dict]) -> dict[tuple[str, str], float]:
    """(marketplace, canonical_sku) -> harga termurah yang dilihat pembeli HARI INI di listing aktif.

    Tangga harga seller: harga awal -> diskon -> flash sale. Voucher tidak ikut: Shopee/Lazada
    tidak menyimpannya, jadi menyertakan voucher TikTok saja membuat perbandingan berat sebelah.
    Harga campaign platform TikTok tidak ada API-nya, jadi selama campaign harga TikTok bisa
    tampak lebih mahal dari kenyataannya."""
    from services.harga_efektif import harga_efektif_map
    efektif = {mp: await harga_efektif_map(db, mp, termasuk_voucher=False)
               for mp in {it["marketplace"] for it in items}}
    hasil: dict[tuple[str, str], float] = {}
    for it in items:
        if not it["is_active"] or not it.get("price"):
            continue
        h = float(it["price"])
        e = efektif.get(it["marketplace"], {}).get(it["seller_sku"])
        if e:
            h = min(h, e)
        k = (it["marketplace"], it["canonical_sku"])
        hasil[k] = min(hasil.get(k, h), h)
    return hasil


async def _velocity_map(db: AsyncSession) -> dict[str, dict]:
    since = datetime.now(timezone.utc) - timedelta(days=60)
    ts = func.coalesce(CleanSales.paid_time, CleanSales.created_at)
    rows = (await db.execute(
        select(
            CleanSales.seller_sku,
            func.sum(CleanSales.quantity).label("qty"),
            func.sum(CleanSales.net_sales).label("omzet"),
        ).where(
            ts >= since,
            CleanSales.is_fake_order == False,  # noqa: E712
            CleanSales.order_status != "dibatalkan",
        ).group_by(CleanSales.seller_sku)
    )).all()
    out: dict[str, dict] = {}
    for r in rows:
        if not r.seller_sku:
            continue
        out[r.seller_sku] = {
            "qty_mo": round(float(r.qty or 0) / 2.0, 1),
            "omzet_mo": round(float(r.omzet or 0) / 2.0),
        }
    return out


async def _recent_drop_map(db: AsyncSession) -> dict[str, dict]:
    now = datetime.now(timezone.utc)
    d_recent = now - timedelta(days=DROP_WINDOW_DAYS)
    d_prior = now - timedelta(days=DROP_WINDOW_DAYS * 2)
    ts = func.coalesce(CleanSales.paid_time, CleanSales.created_at)
    recent_q = case((ts >= d_recent, CleanSales.quantity), else_=0)
    prior_q = case((and_(ts >= d_prior, ts < d_recent), CleanSales.quantity), else_=0)
    recent_o = case((ts >= d_recent, CleanSales.net_sales), else_=0)
    prior_o = case((and_(ts >= d_prior, ts < d_recent), CleanSales.net_sales), else_=0)
    rows = (await db.execute(
        select(
            CleanSales.seller_sku,
            func.sum(recent_q).label("recent_qty"),
            func.sum(prior_q).label("prior_qty"),
            func.sum(recent_o).label("recent_omzet"),
            func.sum(prior_o).label("prior_omzet"),
        ).where(
            ts >= d_prior,
            CleanSales.is_fake_order == False,  # noqa: E712
            CleanSales.order_status != "dibatalkan",
        ).group_by(CleanSales.seller_sku)
    )).all()
    out: dict[str, dict] = {}
    for r in rows:
        if not r.seller_sku:
            continue
        out[r.seller_sku] = {
            "recent_qty": int(r.recent_qty or 0),
            "prior_qty": int(r.prior_qty or 0),
            "recent_omzet": float(r.recent_omzet or 0),
            "prior_omzet": float(r.prior_omzet or 0),
        }
    return out


async def _stok_efektif(db: AsyncSession) -> dict:
    """Stok efektif per kunci SKU (services/stok_efektif.py); {} bila gagal —
    rule stok dilewati, rule lain tetap jalan."""
    from services.stok_efektif import muat
    try:
        hasil, _ = await muat(db)
        return hasil
    except Exception as e:
        await db.rollback()
        logger.warning("Stok efektif tidak terbaca: %s", str(e)[:120])
        return {}


def _canon_velocity(items: list[dict], velo: dict[str, dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    seen: set[str] = set()
    for it in items:
        sku = it["seller_sku"]
        canon = it["canonical_sku"]
        if sku in seen:
            continue
        seen.add(sku)
        v = velo.get(sku)
        if not v:
            continue
        agg = out.setdefault(canon, {"qty_mo": 0.0, "omzet_mo": 0.0})
        agg["qty_mo"] += v["qty_mo"]
        agg["omzet_mo"] += v["omzet_mo"]
    return out


async def _ads_roi_rules(db: AsyncSession) -> list[dict]:
    """Deteksi iklan yang ROAS-nya di bawah titik impas (per marketplace).

    Titik impas ROAS = 1 / margin. Iklan di bawah itu berarti tiap rupiah belanja
    menghasilkan kontribusi < 1 rupiah → merugi. Bulan berjalan DILEWATI karena
    settlement belum turun penuh (omzet & laba masih understated → ROAS palsu).
    """
    from sqlalchemy import text
    rows = (await db.execute(text("""
        WITH ads AS (
          SELECT marketplace, bulan, ABS(SUM(total_amount)) biaya
          FROM ads_cost GROUP BY 1,2
        ), p AS (
          SELECT marketplace, bulan, SUM(net_sales) omzet, SUM(laba_bersih) laba
          FROM sales_profit_fact GROUP BY 1,2
        )
        SELECT p.marketplace, p.bulan, p.omzet, p.laba, a.biaya
        FROM p JOIN ads a ON a.marketplace=p.marketplace AND a.bulan=p.bulan
        WHERE p.bulan < to_char(now(),'YYYY-MM') AND a.biaya > 0 AND p.omzet > 0
        ORDER BY p.bulan DESC
    """))).all()
    seen, out = set(), []
    for r in rows:
        if r.marketplace in seen:
            continue
        seen.add(r.marketplace)
        omzet, laba, biaya = float(r.omzet), float(r.laba or 0), float(r.biaya)
        margin = laba / omzet if omzet else 0
        if margin <= 0:
            continue
        roas = omzet / biaya
        roas_bep = 1 / margin
        laba_stlh = laba - biaya
        if roas >= roas_bep:
            continue
        out.append({
            "type": "ads_below_breakeven",
            "severity": "high" if laba_stlh < 0 else "medium",
            "marketplace": r.marketplace,
            "canonical_sku": None,
            "product_name": f"Iklan {r.marketplace}",
            "title": f"Iklan {r.marketplace} di bawah titik impas ({r.bulan}), ROAS {roas:.1f} vs impas {roas_bep:.1f}",
            "detail": f"Belanja iklan Rp{biaya:,.0f} menghasilkan omzet Rp{omzet:,.0f} "
                      f"(ROAS {roas:.1f}). Dengan margin {margin*100:.1f}%, impas butuh ROAS "
                      f"{roas_bep:.1f}. Laba setelah iklan: Rp{laba_stlh:,.0f}.",
            "action": ("Turunkan budget / naikkan target ROAS, atau alihkan ke marketplace "
                       "yang ROAS-nya di atas impas."),
            "potensi_omzet_bulan": round(max(0, -laba_stlh)),
            "metrics": {"roas": round(roas, 2), "roas_impas": round(roas_bep, 2),
                        "biaya_iklan": round(biaya), "laba_setelah_iklan": round(laba_stlh),
                        "margin_pct": round(margin * 100, 1), "bulan": r.bulan},
        })
    return out


VOUCHER_BATAS_SHARE = 0.25   # voucher aman: memakan ≤25% dari laba
VOUCHER_AMBANG = 0.30        # peringatkan bila voucher bisa memakan ≥30% laba

# Pemakaian voucher NYATA, diukur dari sebaran harga per SKU pada pesanan sungguhan
# (GET /api/tiktok/sync/probe-voucher-pesanan, 570 pesanan, 30 hari s.d. 2026-10-31).
# celah_pct_omzet = selisih harga terhadap acuan SKU (p75) setelah subsidi platform dikembalikan.
# Perkiraan, bukan catatan per pesanan; ukur ulang bila voucher toko berubah banyak.
# Shopee: voucher_from_seller dibaca LANGSUNG dari detail pesanan (GET /api/shopee/sync/probe-voucher-pesanan):
# 27 pesanan / 90 hari, voucher seller Rp0. Sampel kecil (kanal ±6 pesanan/bulan).
VOUCHER_TERUKUR = {
    "tiktok": {"celah_pct_omzet": 2.04, "porsi_unit": 0.359, "tanggal": "2026-10-31"},
    "shopee": {"celah_pct_omzet": 0.0, "porsi_unit": 0.0, "tanggal": "2026-10-31"},
}


def analisis_voucher(pct: float, ns: float, qty: int, laba: float,
                     celah_pct_omzet: float | None = None) -> dict | None:
    if pct <= 0 or ns <= 0 or qty <= 0 or laba <= 0:
        return None
    margin = laba / ns
    harga, laba_pcs = ns / qty, laba / qty
    pct_aman = max(1, int(margin * 100 * VOUCHER_BATAS_SHARE))        # voucher ≤ 25% dari margin
    terukur = round(celah_pct_omzet / 100 / margin, 3) if celah_pct_omzet is not None else None
    return {
        "margin_pct": round(margin * 100, 1), "share": round(pct / 100 / margin, 3),
        "share_terukur": terukur,
        "harga_pcs": round(harga), "laba_pcs": round(laba_pcs), "pct_aman": pct_aman,
        # Alternatif nominal: potongan ≤ 25% laba per pcs, hanya untuk belanja ≥ 2x harga rata-rata.
        "nominal_aman": int(round(laba_pcs * VOUCHER_BATAS_SHARE, -3)) or 1000,
        "min_belanja": int(round(harga * 2, -4)),
    }


async def _voucher_rules(db: AsyncSession) -> list[dict]:
    """Voucher persen yang memangkas terlalu besar dari laba.

    Dinilai dari 3 bulan LENGKAP terakhir per marketplace (bulan berjalan belum settle
    penuh). Voucher TikTok tak bisa dibuat/diubah lewat API — tindakannya manual."""
    from sqlalchemy import text

    rows = (await db.execute(text("""
        with b as (
          select distinct marketplace, bulan from sales_profit_fact
          where bulan < to_char(now() at time zone 'Asia/Jakarta', 'YYYY-MM')
        ), t as (
          select marketplace, bulan, row_number() over (partition by marketplace order by bulan desc) rn from b
        )
        select f.marketplace, sum(f.net_sales) ns, sum(f.qty) qty, sum(f.laba_bersih) laba, count(distinct f.bulan) n
        from sales_profit_fact f join t on t.marketplace = f.marketplace and t.bulan = f.bulan and t.rn <= 3
        group by f.marketplace
    """))).all()
    data = {r.marketplace: r for r in rows}

    vch = (await db.execute(text("""
        select marketplace, max(diskon_pct) pct, count(*) n
        from promotions
        where tipe = 'voucher' and is_active and diskon_pct > 0
          and mulai_at <= now() and berakhir_at > now()
        group by marketplace
    """))).all()

    opps: list[dict] = []
    rb = lambda x: f"{x:,.0f}".replace(",", ".")
    for v in vch:
        r = data.get(v.marketplace)
        if not r:
            continue
        ukur = VOUCHER_TERUKUR.get(v.marketplace)
        a = analisis_voucher(float(v.pct), float(r.ns or 0), int(r.qty or 0), float(r.laba or 0),
                             ukur["celah_pct_omzet"] if ukur else None)
        if not a:
            continue
        nilai = a["share_terukur"] if a["share_terukur"] is not None else a["share"]
        if nilai < VOUCHER_AMBANG:
            continue
        bulanan = float(v.pct) / 100 * float(r.ns) / max(1, int(r.n))
        opps.append({
            "type": "voucher_terlalu_besar",
            "severity": "high" if nilai >= 0.5 else "medium",
            "marketplace": v.marketplace,
            "canonical_sku": f"voucher-{v.marketplace}",
            "product_name": f"Voucher {float(v.pct):.0f}% ({v.marketplace})",
            "title": f"Voucher {float(v.pct):.0f}% di {v.marketplace} bisa memakan ~{nilai*100:.0f}% laba",
            "detail": (f"Margin bersih {a['margin_pct']}% (harga rata-rata Rp{rb(a['harga_pcs'])}, laba "
                       f"Rp{rb(a['laba_pcs'])}/pcs, 3 bulan lengkap). Tiap order yang memakai voucher "
                       f"{float(v.pct):.0f}% mengambil ±Rp{rb(a['harga_pcs'] * float(v.pct) / 100)}, atau "
                       f"{a['share']*100:.0f}% dari laba per pcs (batas atas, bila semua order memakainya). "
                       + (f"Terukur dari pesanan nyata: ±{nilai*100:.0f}% laba. " if a["share_terukur"] is not None
                          else "Pemakaian nyata belum terukur. ")
                       + f"{v.n} voucher aktif di {v.marketplace}."),
            "action": (f"Turunkan ke ≤{a['pct_aman']}%, atau ganti nominal ±Rp{rb(a['nominal_aman'])} dengan "
                       f"min belanja ±Rp{rb(a['min_belanja'])}. Ubah di Seller Center (voucher tak bisa "
                       f"dibuat/diubah lewat API)."),
            "potensi_omzet_bulan": round(bulanan),
            "metrics": {"voucher_pct": float(v.pct), "voucher_aktif": int(v.n), **a},
            "executable": False, "exec": None,
        })
    return opps


async def _below_breakeven_rules(db: AsyncSession) -> list[dict]:
    """Produk yang harganya TIDAK menutup HPP + fee marketplace.

    Berbeda dari `price_uncompetitive` yang membandingkan harga antar-marketplace:
    di sini pembandingnya titik impas sendiri. Produk bisa saja harganya wajar
    dibanding marketplace lain tapi tetap rugi — mis. markup 5-9% di atas HPP
    mustahil menutup fee 27%.

    Dua hal yang dulu membuat rule ini bisa diam saat harusnya berteriak:
    1. Ia menilai dari harga LISTING. Harga listing TikTok cuma jangkar; yang
       berlaku adalah harga setelah promo yang sedang jalan — termasuk voucher
       `SmartAuto_*` buatan TikTok sendiri. Flamboyan terlihat sehat di Rp370.000
       padahal efektifnya Rp76.930, di bawah HPP Rp90.000.
    2. Ia memakai fee konstan (33%/27%) alih-alih rasio settlement realisasi.
       Konstanta 33% itu setara order berkomisi affiliate 20%, sementara 87%
       order toko ini memakai komisi 15%.

    Kerugiannya BELUM terjadi selama barang tidak laku, jadi ini peringatan
    dini, bukan laporan kerugian.
    """
    from config.settings import settings
    from sqlalchemy import text

    from services.harga_efektif import harga_efektif_map
    from services.settlement_ratio import bulan_terakhir, pilih_rasio, rasio_settlement
    from services.stok_efektif import kecepatan
    from services.stock_sync import _peta_alias

    try:
        penjualan_90 = await kecepatan(db, 90)
        alias = await _peta_alias(db)
    except Exception as e:
        await db.rollback()
        logger.warning("Penjualan 90 hari tidak terbaca: %s", str(e)[:120])
        penjualan_90, alias = {}, {}

    # Komisi yang dipakai sebagai patokan. Bukan angka karangan: 87% order
    # TikTok toko ini lewat affiliate, rata-rata 15,4%.
    AFF_PATOKAN = 15.0

    fee = {"shopee": float(settings.FLASH_FEE_RATE_SHOPEE),
           "tiktok": float(settings.FLASH_FEE_RATE_TIKTOK)}
    opps: list[dict] = []
    # Dikumpulkan per PRODUK, bukan per varian. Satu produk rugi dengan tujuh
    # ukuran dulu muncul tujuh kali dengan angka yang sama persis, dan
    # tindakannya pun sama — menghentikan promo berlaku untuk seluruh produk.
    rugi_per_produk: dict[tuple, dict] = {}

    for mp, tabel, status in (("shopee", "shopee_stock_snapshot", "NORMAL"),
                              ("tiktok", "tiktok_stock_snapshot", "ACTIVATE")):
        # Rasio settlement nyata; kalau datanya terlalu tipis, jatuh kembali ke
        # konstanta lama supaya rule tetap jalan, bukan diam.
        sr = pilih_rasio(
            await rasio_settlement(db, mp, await bulan_terakhir(db, mp, 3)),
            AFF_PATOKAN,
        )
        pakai_realisasi = sr is not None
        if sr is None:
            sr = 1 - fee[mp]

        # Shopee: `price` snapshot sudah harga aktif; peta efektif hanya menambah info promo TikTok.
        efektif = await harga_efektif_map(db, mp) if mp == "tiktok" else {}

        rows = (await db.execute(text(f"""
          select s.seller_sku, max(s.product_name) nama, sum(s.stock_qty) stok,
                 avg(s.price) harga,
                 (select hh.hpp from master_hpp_history hh
                   where hh.seller_sku = coalesce(a.canonical_sku, s.seller_sku)
                   order by hh.berlaku_dari desc limit 1) hpp
          from {tabel} s
          left join sku_alias a on a.alias_sku = s.seller_sku
          where s.status = '{status}' and s.stock_qty > 0
          group by s.seller_sku, a.canonical_sku
        """))).all()

        for r in rows:
            if not r.hpp or not r.harga:
                continue
            listing, hpp, stok = float(r.harga), float(r.hpp), int(r.stok or 0)
            # Harga promo menang atas harga listing — itu yang dibayar pembeli.
            harga = efektif.get(r.seller_sku, listing)
            kena_promo = harga < listing - 1
            laba = harga * sr - hpp
            if laba >= 0:
                continue
            eksposur = round(abs(laba) * stok)
            # Pisahkan pemformatan angka dari teks: `.replace(",", ".")` pada
            # seluruh kalimat ikut mengubah koma kalimat jadi titik.
            rb = lambda x: f"{x:,.0f}".replace(",", ".")
            impas = hpp / sr
            dasar = (f"Harga efektif {rb(harga)} (listing {rb(listing)}, sedang "
                     f"kena promo) " if kena_promo else f"Harga {rb(harga)} ")
            asal = (f"settlement {sr*100:.0f}% realisasi pada komisi {AFF_PATOKAN:.0f}%"
                    if pakai_realisasi else f"fee {fee[mp]*100:.0f}%")
            kunci = (mp, r.nama or r.seller_sku)
            sku_key = _kunci(r.seller_sku)
            terjual = penjualan_90.get(alias.get((mp, sku_key), sku_key), 0) > 0
            g = rugi_per_produk.get(kunci)
            if g is None:
                g = rugi_per_produk[kunci] = {
                    "mp": mp, "nama": r.nama, "sku": r.seller_sku,
                    "laba": laba, "harga": harga, "listing": listing,
                    "hpp": hpp, "impas": impas, "kena_promo": kena_promo,
                    "dasar": dasar, "asal": asal, "stok": 0, "eksposur": 0,
                    "varian": 0, "rb": rb,
                    "terjual_90": False,
                }
            # Varian terburuk jadi wajah temuan; eksposur tetap dijumlah utuh
            # supaya tidak ada kerugian yang hilang saat digabung.
            if laba < g["laba"]:
                g.update(laba=laba, harga=harga, listing=listing, hpp=hpp,
                         impas=impas, kena_promo=kena_promo, dasar=dasar,
                         asal=asal, sku=r.seller_sku)
            g["stok"] += stok
            g["eksposur"] += eksposur
            g["varian"] += 1
            g["terjual_90"] = g["terjual_90"] or terjual

    for g in rugi_per_produk.values():
        rb, laba, eksposur = g["rb"], g["laba"], g["eksposur"]
        varian = (f" ({g['varian']} varian)" if g["varian"] > 1 else "")
        opps.append({
            "type": "below_breakeven",
            "severity": "high" if eksposur >= 1_000_000 else "medium",
            "marketplace": g["mp"],
            "canonical_sku": g["sku"],
            "product_name": g["nama"],
            "title": f"{g['nama'] or g['sku']} dijual rugi Rp{rb(abs(laba))}/pcs",
            "detail": (f"{g['dasar']}vs HPP {rb(g['hpp'])} dengan {g['asal']} "
                       f"→ rugi {rb(abs(laba))}/pcs. Stok {g['stok']} unit{varian} = "
                       f"eksposur Rp{rb(eksposur)} kalau semuanya laku."),
            "action": ("Modal tertahan, pertimbangkan cairkan; penjualan 90 hari tidak terbukti."
                       if not g["terjual_90"] else
                       f"Hentikan promonya: harga impas {rb(g['impas'])}."
                       if g["kena_promo"] else
                       f"Naikkan harga minimal ke {rb(g['impas'])} agar impas, "
                       f"atau hentikan penjualannya."),
            "potensi_omzet_bulan": eksposur,
            "metrics": {"harga": round(g["harga"]), "harga_listing": round(g["listing"]),
                        "kena_promo": g["kena_promo"], "hpp": round(g["hpp"]),
                        "rugi_per_pcs": round(laba), "stok": g["stok"],
                        "varian": g["varian"], "eksposur": eksposur},
            "executable": False, "exec": None,
        })
    return opps


async def _event_upcoming_rules(db: AsyncSession, hari_depan: int = 21) -> list[dict]:
    """Kampanye platform yang mendekat — TikTok tidak punya API untuk mendaftar.

    Semua path `/promotion/.../campaigns` 404, jadi pendaftaran wajib manual di
    Seller Center dan kuotanya terbatas. Satu-satunya yang bisa dilakukan sistem
    adalah mengingatkan sebelum terlambat.

    Daya angkat TIDAK dipatok: dihitung dari riwayat tanggal kembar toko ini
    sendiri, dibandingkan rata-rata harian BULANNYA (bukan rata-rata setahun) —
    penjualan toko menurun sepanjang tahun, jadi pembanding setahun akan
    membuat tanggal kembar terlihat buruk padahal tidak.
    """
    from datetime import date, timedelta
    from sqlalchemy import text

    from services.event_calendar import events_for

    # Daya angkat historis, hanya dari 6 tanggal kembar terakhir: regime toko
    # berubah (Jan-Mar basisnya 30 order/hari, sejak Apr 4-9) sehingga data lama
    # menjawab pertanyaan yang berbeda.
    rows = (await db.execute(text("""
      with harian as (
        select (paid_time at time zone 'Asia/Jakarta')::date tgl,
               to_char(paid_time at time zone 'Asia/Jakarta', 'YYYY-MM') bln,
               sum(net_sales) om
        from clean_sales
        where coalesce(is_fake_order, false) = false and settlement_status = 'lunas'
        group by 1, 2),
      rata as (select bln, avg(om) om_avg from harian group by 1)
      select h.om / nullif(r.om_avg, 0) rasio
      from harian h join rata r on r.bln = h.bln
      where extract(day from h.tgl) = extract(month from h.tgl)
      order by h.tgl desc limit 6
    """))).all()
    rasio = sorted(float(r.rasio) for r in rows if r.rasio)
    angkat = rasio[len(rasio) // 2] if rasio else 1.0

    harian_kini = (await db.execute(text("""
      select avg(om) from (
        select (paid_time at time zone 'Asia/Jakarta')::date, sum(net_sales) om
        from clean_sales
        where coalesce(is_fake_order, false) = false and settlement_status = 'lunas'
          and paid_time >= now() - interval '30 days'
        group by 1) x
    """))).scalar() or 0

    opps: list[dict] = []
    hari_ini = date.today()
    for i in range(1, hari_depan + 1):
        d = hari_ini + timedelta(days=i)
        for jenis, label in await events_for(d):
            if jenis not in ("harbolnas", "lebaran"):
                continue
            potensi = round(max(0.0, angkat - 1) * float(harian_kini))
            opps.append({
                "type": "campaign_upcoming",
                "severity": "high" if i <= 10 else "medium",
                "marketplace": "all",
                "canonical_sku": None,
                "product_name": label,
                "title": f"{label}, {i} hari lagi",
                "detail": (f"Tanggal kembar historis menghasilkan {angkat:.2f}x omzet harian "
                           f"rata-rata bulan berjalan. Kampanye platform tidak bisa didaftarkan "
                           f"lewat API (semua endpoint campaign 404), jadi kuotanya harus "
                           f"diambil manual sebelum habis."),
                "action": ("Daftarkan produk di Seller Center → Campaign sebelum kuota subsidi "
                           "habis, dan pastikan stok varian laris mencukupi."),
                "potensi_omzet_bulan": potensi,
                "metrics": {"hari_lagi": i, "tanggal": d.isoformat(),
                            "angkat_historis": round(angkat, 2),
                            "omzet_harian_kini": round(float(harian_kini))},
                "executable": False, "exec": None,
            })
    return opps


async def compute_opportunities(db: AsyncSession, limit: int = 60) -> dict:
    from api.report import build_listed_items

    data = await build_listed_items(db)
    items = data["items"]
    velo = await _velocity_map(db)
    cvelo = _canon_velocity(items, velo)
    drop = await _recent_drop_map(db)
    sku_to_canon = {it["seller_sku"]: it["canonical_sku"] for it in items}
    stok_ef = await _stok_efektif(db)
    nyata = await _harga_nyata_map(db, sku_to_canon)
    tayang = await _harga_tayang_map(db, items)

    name_rows = (await db.execute(
        select(MasterSKU.seller_sku, MasterSKU.nama_produk)
    )).all()
    short_name = {s: n for s, n in name_rows if n}

    connected = sorted({it["marketplace"] for it in items})

    presence: dict[str, dict] = {}
    for it in items:
        pname = (short_name.get(it["seller_sku"])
                 or short_name.get(it["canonical_sku"])
                 or it["product_name"])
        c = presence.setdefault(it["canonical_sku"], {
            "product_name": pname, "mps": {}, "hpp": None,
        })
        if it.get("hpp") and not c["hpp"]:
            c["hpp"] = it["hpp"]
        prev = c["mps"].get(it["marketplace"])
        cand = {
            "price": it["price"], "is_active": it["is_active"],
            "stock": it["stock"], "from_promo": it["from_promo"],
            "seller_sku": it["seller_sku"],
        }
        if prev is None or (cand["is_active"] and not prev["is_active"]):
            c["mps"][it["marketplace"]] = cand

    opps: list[dict] = []

    for canon, info in presence.items():
        v = cvelo.get(canon)
        qty_mo = v["qty_mo"] if v else 0.0
        if qty_mo < VELO_MIN:
            continue
        mps = info["mps"]
        pname = info["product_name"]

        active_prices = ([nyata[(mp, canon)] for mp in mps if (mp, canon) in nyata]
                         or [m["price"] for m in mps.values() if m["is_active"] and m["price"]])
        ref_price = (sum(active_prices) / len(active_prices)) if active_prices else 0.0

        listed_active = {mp for mp, m in mps.items() if m["is_active"] and m["price"]}
        for mp in connected:
            if mp not in listed_active:
                potensi = round(qty_mo * ref_price)
                opps.append({
                    "type": "gap_listing",
                    "severity": _sev_from_velo(qty_mo),
                    "marketplace": mp,
                    "canonical_sku": canon,
                    "product_name": pname,
                    "title": f"{pname} belum aktif di {_MP_LABEL.get(mp, mp)}",
                    "detail": f"Laku ~{qty_mo:.0f}/bln di {', '.join(_MP_LABEL.get(x, x) for x in sorted(listed_active))} "
                              f"(harga ~{_rp(ref_price)}) tapi belum listing/aktif di {_MP_LABEL.get(mp, mp)}.",
                    "action": f"Listing/aktifkan produk ini di {_MP_LABEL.get(mp, mp)} (mis. via BigSeller).",
                    "potensi_omzet_bulan": potensi,
                    "metrics": {"qty_mo": qty_mo, "ref_price": round(ref_price)},
                })

        priced = {mp: tayang[(mp, canon)] for mp, m in mps.items()
                  if m["is_active"] and (mp, canon) in tayang}
        if len(priced) >= 2:
            lo_mp = min(priced, key=priced.get)
            hi_mp = max(priced, key=priced.get)
            lo, hi = priced[lo_mp], priced[hi_mp]
            gap = (hi / lo - 1) if lo > 0 else 0
            if gap >= PRICE_GAP_MED:
                sev = "high" if gap >= PRICE_GAP_HIGH else "medium"
                potensi = round(qty_mo * (hi - lo))
                # Executable via writer marketplace mahal → turunkan ke harga kompetitor.
                # Lazada: set harga diskon (SalePrice).
                # TikTok SENGAJA TIDAK executable: harga listing TikTok adalah jangkar coret
                # (1,6-2,1x harga Shopee, normal di seluruh katalog); harga yang dibayar
                # pembeli ada di flash sale/diskon. "Turunkan listing ke harga Shopee"
                # menyarankan potongan 37-57% (diukur 2026-10-30, 7 dari 7 kandidat) dan
                # lolos guard lama writer (>= 50% HPP) dengan peringatan saja.
                ex = None
                hi_item = mps[hi_mp]
                if hi_mp == "lazada":
                    ex = {"marketplace": "lazada", "kind": "set_sale_price",
                          "seller_sku": hi_item["seller_sku"], "suggested_price": round(lo)}
                opps.append({
                    "type": "price_uncompetitive",
                    "severity": sev,
                    "marketplace": hi_mp,
                    "canonical_sku": canon,
                    "product_name": pname,
                    "title": f"{pname} {gap*100:.0f}% lebih mahal di {_MP_LABEL.get(hi_mp, hi_mp)}",
                    "detail": f"Harga tayang hari ini (sesudah diskon & flash sale, sebelum voucher): {_MP_LABEL.get(hi_mp, hi_mp)} {_rp(hi)} vs "
                              f"{_MP_LABEL.get(lo_mp, lo_mp)} {_rp(lo)} (selisih {gap*100:.0f}%). Harga tinggi menekan konversi.",
                    "action": f"Turunkan harga {_MP_LABEL.get(hi_mp, hi_mp)} mendekati {_rp(lo)} (cek margin vs HPP).",
                    "potensi_omzet_bulan": potensi,
                    "metrics": {"qty_mo": qty_mo, "harga_tinggi": round(hi),
                                "harga_rendah": round(lo), "gap_pct": round(gap * 100)},
                    "executable": ex is not None,
                    "exec": ex,
                })

        for mp, m in mps.items():
            if m["is_active"] and m["price"] and not m["from_promo"] and qty_mo >= VELO_MED:
                ex = None
                if mp == "lazada":
                    ex = {"marketplace": "lazada", "kind": "discount",
                          "seller_sku": m["seller_sku"],
                          "suggested_price": round((m["price"] or 0) * 0.90)}
                opps.append({
                    "type": "no_promo",
                    "severity": "medium" if qty_mo < VELO_HIGH else "high",
                    "marketplace": mp,
                    "canonical_sku": canon,
                    "product_name": pname,
                    "title": f"{pname} laku tapi tanpa promo di {_MP_LABEL.get(mp, mp)}",
                    "detail": f"Laku ~{qty_mo:.0f}/bln di {_MP_LABEL.get(mp, mp)} tanpa diskon/campaign aktif. "
                              f"Momentum bisa didorong lewat promo.",
                    "action": f"Buat promo diskon / ikut campaign platform di {_MP_LABEL.get(mp, mp)}.",
                    "potensi_omzet_bulan": round(qty_mo * (m["price"] or 0) * 0.15),
                    "metrics": {"qty_mo": qty_mo, "harga": round(m["price"] or 0)},
                    "executable": ex is not None,
                    "exec": ex,
                })
                break

        # ── Rule 4: stockout_fast — laku cepat, STOK EFEKTIF menipis ──
        # Satu peluang per produk, dari stok efektif (gudang bila sudah
        # dihitung, selain itu kanal aktif terbesar). Dulu per marketplace dari
        # stok kanal itu saja, sehingga kanal yang tertinggal (TikTok 0 sementara
        # Lazada 65) dibaca sebagai "harus restock".
        se = stok_ef.get(_kunci(canon))
        if (se is not None and se.stok is not None and listed_active
                and qty_mo >= VELO_MED and se.stok <= STOCK_LOW):
            asal = "Stok Gudang" if se.sumber == "gudang" else "kanal terbanyak"
            opps.append({
                "type": "stockout_fast",
                "severity": "high" if qty_mo >= VELO_HIGH else "medium",
                "marketplace": "all",
                "canonical_sku": canon,
                "product_name": pname,
                "title": f"{pname} laku cepat, stok tipis ({se.stok})",
                "detail": f"Laku ~{qty_mo:.0f}/bln tapi sisa stok {se.stok} (menurut {asal}). "
                          f"Risiko kehilangan omzet bila habis.",
                "action": "Restock segera (prioritas, produk laku cepat).",
                "potensi_omzet_bulan": round(qty_mo * ref_price),
                "metrics": {"qty_mo": qty_mo, "stok": se.stok, "harga": round(ref_price)},
            })

    canon_drop: dict[str, dict] = {}
    for sku, dd in drop.items():
        c = sku_to_canon.get(sku, sku)
        agg = canon_drop.setdefault(c, {"recent_qty": 0, "prior_qty": 0,
                                        "recent_omzet": 0.0, "prior_omzet": 0.0})
        agg["recent_qty"] += dd["recent_qty"]
        agg["prior_qty"] += dd["prior_qty"]
        agg["recent_omzet"] += dd["recent_omzet"]
        agg["prior_omzet"] += dd["prior_omzet"]

    for canon, dd in canon_drop.items():
        prior_qty, recent_qty = dd["prior_qty"], dd["recent_qty"]
        if prior_qty < DROP_MIN_BASELINE or recent_qty >= prior_qty:
            continue
        drop_pct = (prior_qty - recent_qty) / prior_qty
        if drop_pct < DROP_PCT_MED:
            continue
        info = presence.get(canon)
        pname = info["product_name"] if info else canon
        se = stok_ef.get(_kunci(canon))
        stock = se.stok if se is not None else None
        lost_mo = max(0, round((dd["prior_omzet"] - dd["recent_omzet"]) * 30 / DROP_WINDOW_DAYS))
        cause, action = _sales_drop_stock_message(stock)
        opps.append({
            "type": "sales_drop",
            "severity": "high" if drop_pct >= DROP_PCT_HIGH else "medium",
            "marketplace": "all",
            "canonical_sku": canon,
            "product_name": pname,
            "title": f"{pname} penjualan turun {drop_pct*100:.0f}% (14 hari terakhir)",
            "detail": f"Terjual {recent_qty} unit dalam 14 hari terakhir vs {prior_qty} unit "
                      f"14 hari sebelumnya (turun {drop_pct*100:.0f}%). {cause}",
            "action": action,
            "potensi_omzet_bulan": lost_mo,
            "metrics": {"recent_qty": recent_qty, "prior_qty": prior_qty,
                        "drop_pct": round(drop_pct * 100), "stok": stock},
        })

    for o in opps:
        o.setdefault("executable", False)
        o.setdefault("exec", None)

    try:
        opps.extend(await _ads_roi_rules(db))
    except Exception as e:
        logger.warning("Rule ROAS iklan gagal: %s", e)

    # Produk yang harganya tidak menutup HPP + fee. Tidak tertangkap rule
    # price_uncompetitive karena itu membandingkan antar-marketplace, bukan
    # terhadap titik impas sendiri.
    try:
        opps.extend(await _below_breakeven_rules(db))
    except Exception as e:
        logger.warning("Rule di bawah titik impas gagal: %s", e)

    try:
        opps.extend(await _voucher_rules(db))
    except Exception as e:
        logger.warning("Rule voucher terlalu besar gagal: %s", e)

    # Kampanye platform mendekat — tak ada API untuk mendaftar, jadi satu-satunya
    # yang bisa dilakukan sistem adalah mengingatkan sebelum kuotanya habis.
    try:
        opps.extend(await _event_upcoming_rules(db))
    except Exception as e:
        logger.warning("Rule kampanye mendekat gagal: %s", e)

    opps = gabung_per_produk(opps)
    _rank = {"high": 0, "medium": 1, "low": 2}
    opps.sort(key=lambda o: (_rank.get(o["severity"], 3), -o["potensi_omzet_bulan"]))

    by_type: dict[str, int] = {}
    for o in opps:
        by_type[o["type"]] = by_type.get(o["type"], 0) + 1

    return {
        "opportunities": opps[:limit],
        "total": len(opps),
        "by_type": by_type,
        "by_severity": {
            "high": sum(1 for o in opps if o["severity"] == "high"),
            "medium": sum(1 for o in opps if o["severity"] == "medium"),
            "low": sum(1 for o in opps if o["severity"] == "low"),
        },
        "potensi_total_bulan": sum(o["potensi_omzet_bulan"] for o in opps if o["type"] in _OMZET_BULANAN),
        "connected": connected,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


_TYPE_EMOJI = {
    "gap_listing": "🆕", "price_uncompetitive": "💰",
    "no_promo": "🎯", "stockout_fast": "📦",
}
_last_briefing_date = None  # in-memory dedup (briefing mingguan, harm rendah)


async def run_opportunity_briefing(db: AsyncSession, force: bool = False,
                                   top_n: int = 8) -> dict:
    from services.telegram_notify import send_telegram_message
    global _last_briefing_date

    wib = datetime.now(timezone.utc) + timedelta(hours=7)
    today = wib.date()
    if not force:
        if wib.weekday() != 0 or wib.hour < 8:
            return {"sent": False, "reason": "bukan jadwal briefing (Senin >=08 WIB)"}
        if _last_briefing_date == today:
            return {"sent": False, "reason": "sudah dikirim hari ini"}
        from services.jadwal_harian import sudah_hari_ini
        if await sudah_hari_ini(db, "briefing_peluang", today):     # survives a redeploy on Monday
            _last_briefing_date = today
            return {"sent": False, "reason": "sudah dikirim hari ini"}

    data = await compute_opportunities(db, limit=max(top_n, 40))
    opps = data["opportunities"]
    if not opps:
        return {"sent": False, "reason": "tidak ada peluang"}

    from services.opportunity_ai import generate_briefing
    ai = await generate_briefing(data)
    if ai:
        header = (f"📈 *Briefing Peluang Penjualan*, {today.strftime('%a %d %b %Y')}\n"
                  f"_{data['total']} peluang · potensi ~Rp {data['potensi_total_bulan']:,.0f}/bln_\n\n"
                  ).replace(",", ".")
        text = header + ai["briefing"]
        ok = await send_telegram_message(text)
        if ok and not force:
            _last_briefing_date = today
            from services.jadwal_harian import tandai
            await tandai(db, "briefing_peluang", today)
        return {"sent": ok, "source": "ai", "total": data["total"]}

    sev = data["by_severity"]
    lines = [
        f"📈 *Briefing Peluang Penjualan*, {today.strftime('%a %d %b %Y')}",
        f"{data['total']} peluang ({sev['high']} tinggi · {sev['medium']} sedang) · "
        f"potensi ~Rp {data['potensi_total_bulan']:,.0f}/bln".replace(",", "."),
        "",
        f"*Top {min(top_n, len(opps))} prioritas:*",
    ]
    for i, o in enumerate(opps[:top_n], 1):
        em = _TYPE_EMOJI.get(o["type"], "•")
        lines.append(
            f"{i}. {em} {o['title']}\n"
            f"   _{o['action']}_"
        )
    lines.append("\n👉 Buka *Peluang Penjualan* di dashboard untuk detail & aksi.")

    ok = await send_telegram_message("\n".join(lines))
    if ok and not force:
        _last_briefing_date = today
        from services.jadwal_harian import tandai
        await tandai(db, "briefing_peluang", today)
    return {"sent": ok, "count": len(opps), "total": data["total"]}
