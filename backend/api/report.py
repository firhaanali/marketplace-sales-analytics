import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from config.database import get_db
from deps.auth import require_role, get_current_user
from config.settings import settings
from models.models import (
    CleanSales,
    AdsCost,
    Promotion,
    OAuthToken,
    ApiSyncLog,
    TikTokStockSnapshot,
    ShopeeStockSnapshot,
    User,
)

router = APIRouter(prefix="/report", tags=["report"])

# Pemicu uji di halaman Pengaturan MENGIRIM pesan sungguhan (Telegram, briefing)
# dan router ini terbuka untuk semua user yang login, termasuk viewer. Tanpa
# penjaga, akun yang seharusnya hanya melihat bisa membanjiri notifikasi.
_superadmin = Depends(require_role("superadmin"))


@router.get("/ads-cost")
async def get_ads_cost(
    bulan: str | None = Query(None),
    marketplace: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    q = select(AdsCost).order_by(AdsCost.bulan.desc())

    if bulan:
        q = q.where(AdsCost.bulan == bulan)

    if marketplace:
        q = q.where(AdsCost.marketplace == marketplace)

    rows = (await db.execute(q)).scalars().all()

    return [
        {
            "bulan": r.bulan,
            "marketplace": r.marketplace,
            "tipe": r.tipe,
            "shop_id": r.shop_id,
            "jumlah": r.jumlah,
            "total_amount": float(r.total_amount or 0),
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        }
        for r in rows
    ]


@router.post("/telegram-test", dependencies=[_superadmin])
async def trigger_telegram_test():
    from services.telegram_notify import send_test_message
    return await send_test_message()


@router.post("/broadcast-reminder-test", dependencies=[_superadmin])
async def trigger_broadcast_reminder_test(db: AsyncSession = Depends(get_db)):
    from services.broadcast_reminder import run_broadcast_reminder
    return await run_broadcast_reminder(db, force=True)


@router.post("/opportunity-briefing-test", dependencies=[_superadmin])
async def trigger_opportunity_briefing_test(db: AsyncSession = Depends(get_db)):
    from services.opportunity_engine import run_opportunity_briefing
    return await run_opportunity_briefing(db, force=True)


_URL = re.compile(r"https?://\S+")
_RAHASIA = re.compile(r"(?i)(access_token|refresh_token|token|sign|secret|password|key)=[^&\s]+")


def _galat_aman(teks: str | None) -> str | None:
    """Pesan galat sinkron tanpa URL/token (pesan httpx memuat URL lengkap beserta access_token)."""
    if not teks:
        return None
    return _RAHASIA.sub(r"\1=***", _URL.sub("[url]", teks))[:200]


# Sync-overview is polled every minute by the badge on every dashboard page. Reading api_sync_log each time
# kept Neon awake 24/7 while a tab was open (Dec 2026: ~5 CU-hours/day). The rows only change when a sync
# starts or finishes, so they are cached and invalidated by ORM events on ApiSyncLog; minutes_ago is computed
# per request. The 30-minute cap covers writes outside the ORM (startup clean-up).
_SINKRON_VERSI = [0]
_SINKRON_CACHE: dict = {"versi": -1, "waktu": 0.0, "baris": None}
_SINKRON_CACHE_DETIK = 1800


def _sinkron_berubah(*_args) -> None:
    _SINKRON_VERSI[0] += 1


from sqlalchemy import event as _event  # noqa: E402
_event.listen(ApiSyncLog, "after_insert", _sinkron_berubah)
_event.listen(ApiSyncLog, "after_update", _sinkron_berubah)


async def _baris_sinkron(db: AsyncSession, now: datetime) -> list[dict]:
    import time as _time
    c = _SINKRON_CACHE
    if c["baris"] is not None and c["versi"] == _SINKRON_VERSI[0] and _time.monotonic() - c["waktu"] < _SINKRON_CACHE_DETIK:
        return c["baris"]
    versi = _SINKRON_VERSI[0]
    active_shops = (await db.execute(
        select(OAuthToken.marketplace, OAuthToken.shop_id)
        .where(OAuthToken.is_active == True,  # noqa: E712
               OAuthToken.marketplace.in_(("tiktok", "shopee", "lazada")))
    )).all()
    baris = []
    for row in active_shops:
        mp, sid = row.marketplace, row.shop_id
        # Sync terakhir yang SELESAI. Baris 'running' terbaru dilaporkan terpisah: sinkron
        # riwayat penuh bisa berjalan lama dan dulu membuat toko tampak "belum pernah sync".
        last_sync = (await db.execute(
            select(ApiSyncLog)
            .where(ApiSyncLog.marketplace == mp, ApiSyncLog.shop_id == sid,
                   ApiSyncLog.finished_at.is_not(None),
                   ApiSyncLog.status != "terputus")   # terputus karena deploy ≠ gagal
            .order_by(ApiSyncLog.finished_at.desc())
            .limit(1)
        )).scalar_one_or_none()
        berjalan = (await db.execute(
            select(ApiSyncLog)
            .where(ApiSyncLog.marketplace == mp, ApiSyncLog.shop_id == sid,
                   ApiSyncLog.status == "running",
                   ApiSyncLog.started_at > now - timedelta(hours=1))
            .order_by(ApiSyncLog.id.desc())
            .limit(1)
        )).scalar_one_or_none()
        baris.append({
            "marketplace": mp, "shop_id": sid,
            "selesai": last_sync.finished_at if last_sync else None,
            "status": last_sync.status if last_sync else None,
            "periode": last_sync.periode if last_sync else None,
            "galat": last_sync.error_message if last_sync and last_sync.status == "error" else None,
            "berjalan_periode": berjalan.periode if berjalan else None,
            "berjalan_mulai": berjalan.started_at if berjalan else None,
        })
    c.update(versi=versi, waktu=_time.monotonic(), baris=baris)
    return baris


@router.get("/sync-overview")
async def get_sync_overview(db: AsyncSession = Depends(get_db),
                            user: User = Depends(get_current_user)):
    now = datetime.now(timezone.utc)
    shops_info: list[dict] = []
    oldest: datetime | None = None
    for b in await _baris_sinkron(db, now):
        selesai = b["selesai"]
        if selesai:
            if oldest is None or selesai < oldest:
                oldest = selesai
        berjalan = b["berjalan_periode"] if (b["berjalan_mulai"] and b["berjalan_mulai"] > now - timedelta(hours=1)) else None
        shops_info.append({
            "marketplace":      b["marketplace"],
            "shop_id":          b["shop_id"],
            "last_sync_at":     selesai.isoformat() if selesai else None,
            "last_sync_status": b["status"],
            "last_periode":     b["periode"],
            "last_error":       _galat_aman(b["galat"]) if b["galat"] and user.role in ("superadmin", "staff") else None,
            "minutes_ago":      int((now - selesai).total_seconds() / 60) if selesai else None,
            "sedang_sync_periode": berjalan,
        })

    # Jeda sinkron ikut dikirim supaya badge "sinkron berikutnya" tidak memakai angka yang ditulis ulang
    # di frontend.
    return {
        "shops":                shops_info,
        "oldest_sync_at":       oldest.isoformat() if oldest else None,
        "minutes_since_oldest": int((now - oldest).total_seconds() / 60) if oldest else None,
        "interval_menit":       max(5, int(settings.SYNC_PESANAN_MENIT or 120)),
    }


def _remark(stok: int, qty_mo: float, cover: float | None) -> tuple[str, str]:
    """(kode, label) — dasar keputusan restock / pertahankan / cairkan.

    Urutan penting: semua kasus stok 0 ditangani DULU. Kalau tidak, SKU yang
    laku < 1/bulan (mis. 0,3) lolos dari aturan restock dan SKU tanpa stok &
    tanpa penjualan jatuh ke "Pertahankan" — dua-duanya menyesatkan.
    """
    if stok == 0:
        if qty_mo >= 1:
            return "restock_urgent", "Restock segera: habis tapi masih laku"
        if qty_mo > 0:
            return "restock", f"Restock: habis, laku {qty_mo:.1f}/bln"
        return "habis", "Kosong: tak ada stok & tak laku 90 hari"
    if qty_mo >= 1 and cover is not None and cover < 30:
        return "restock", f"Restock: stok tinggal {cover:.0f} hari"
    if qty_mo == 0:
        return "cairkan", ("Cairkan: tidak laku 90 hari, stok menumpuk"
                           if stok >= 20 else "Cairkan/bundle: tidak laku 90 hari")
    if cover is not None and cover > 180:
        return "overstock", f"Overstock: cukup {cover:.0f} hari"
    return "sehat", "Pertahankan"


_RANK_REMARK = {"restock_urgent": 0, "restock": 1, "pre_order": 2, "sehat": 3, "overstock": 4, "cairkan": 5, "habis": 6}


@router.get("/inventory-status")
async def get_inventory_status(
    q: str | None = Query(None, description="Search seller_sku atau nama"),
    filter_status: str | None = Query(None, description="all|stockout|timpang|low|healthy|mismatched"),
    filter_remark: str | None = Query(None, description="all|restock_urgent|restock|sehat|overstock|cairkan|habis"),
    group_by: str | None = Query(None, description="sku (default) | product, kelompokkan per produk, varian jadi nested"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    from services.stok_efektif import kanal_kosong, kecepatan, muat, pre_order, status as status_stok

    data, label = await muat(db)
    velo = await kecepatan(db, 90)
    po = await pre_order(db, 90)
    kata = (q or "").strip().lower()

    items: list[dict] = []
    for s in data.values():
        if s.stok is None:
            continue
        if kata and kata not in s.sku and kata not in (s.nama or "").lower():
            continue
        tt, sh, lz = (s.per_mp.get("tiktok"), s.per_mp.get("shopee"), s.per_mp.get("lazada"))
        qty_mo = velo.get(s.sku, 0.0)
        cover = (s.stok / qty_mo * 30) if qty_mo > 0 else None
        remark_code, remark_text = _remark(s.stok, qty_mo, cover)
        p = po.get(s.sku) or {}
        # Pre-order dibuat setelah dipesan — stok listing = kuota, bukan alasan restock.
        if p.get("qty") and p["po"] / p["qty"] >= 0.5 and remark_code in ("restock_urgent", "restock", "habis"):
            remark_code = "pre_order"
            remark_text = f"Pre-order: {int(p['tunggu'])} unit menunggu dibuat"
        items.append({
            "seller_sku":   s.tampil,
            "product_name": s.nama,
            "tiktok_stock": tt,
            "shopee_stock": sh,
            "lazada_stock": lz,
            "stok":         s.stok,
            "sumber_stok":  s.sumber,
            "gudang":       s.gudang,
            "terkunci":     sum(s.terkunci.values()),
            "kanal_kosong": [label.get(kk, kk) for kk in kanal_kosong(s)],
            "diff":         (tt - sh) if tt is not None and sh is not None else None,
            "status":       status_stok(s),
            "qty_mo":       round(qty_mo, 1),
            "cover_hari":   round(cover) if cover is not None else None,
            "remark":       remark_code,
            "remark_text":  remark_text,
            "tt_fetched":   s.dilihat.get("tiktok"),
            "sh_fetched":   s.dilihat.get("shopee"),
            "lz_fetched":   s.dilihat.get("lazada"),
        })

    # Hitungan chip = faset: tiap baris chip dihitung dengan filter LAIN yang
    # sedang aktif, bukan dengan dirinya sendiri — kalau tidak, memilih satu
    # chip membuat semua chip lain di barisnya jadi 0.
    pakai_status = bool(filter_status and filter_status != "all")
    pakai_remark = bool(filter_remark and filter_remark != "all")
    lolos_remark = [it for it in items if not pakai_remark or it["remark"] == filter_remark]
    lolos_status = [it for it in items if not pakai_status or it["status"] == filter_status]
    counts = {"all": len(lolos_remark), "stockout": 0, "timpang": 0, "low": 0,
              "mismatched": 0, "healthy": 0}
    for it in lolos_remark:
        counts[it["status"]] = counts.get(it["status"], 0) + 1
    counts_remark: dict[str, int] = {}
    for it in lolos_status:
        counts_remark[it["remark"]] = counts_remark.get(it["remark"], 0) + 1
    items = [it for it in lolos_status if not pakai_remark or it["remark"] == filter_remark]

    items.sort(key=lambda x: (_RANK_REMARK.get(x["remark"], 99),
                              x["cover_hari"] if x["cover_hari"] is not None else 9999,
                              -x["qty_mo"]))

    def _terakhir(mp: str) -> str | None:
        return max((s.dilihat[mp] for s in data.values() if mp in s.dilihat), default=None)

    last_tt, last_sh, last_lz = _terakhir("tiktok"), _terakhir("shopee"), _terakhir("lazada")
    meta = {
        "tiktok_last_fetched": last_tt,
        "shopee_last_fetched": last_sh,
        "lazada_last_fetched": last_lz,
        "shopee_synced":       last_sh is not None,
        "gudang_dihitung":     sum(1 for s in data.values() if s.sumber == "gudang"),
        # Jadwal dikirim dari sini supaya halaman tidak menulis ulang angkanya.
        "segar_terjual_menit": max(5, int(settings.SYNC_PESANAN_MENIT or 120)),
        "segar_penuh_jam":     settings.JEDA_STOK_JAM,
    }

    # Mode per-produk: varian di-nest supaya bisa di-expand (seperti Seller Center).
    # Pengelompokan HARUS di server — kalau di client, varian satu produk bisa
    # terpotong antar halaman.
    if group_by == "product":
        groups: dict[str, dict] = {}
        for it in items:
            awalan = (it["seller_sku"] or "").split("-")[0].strip() or "(tanpa nama)"
            g = groups.setdefault(awalan.lower(), {
                "produk": awalan, "product_name": it["product_name"],
                "tiktok_stock": None, "shopee_stock": None, "lazada_stock": None,
                "stok": 0, "qty_mo": 0.0, "sku_count": 0, "perlu_restock": 0,
                "timpang": 0, "skus": [],
            })
            for kol in ("tiktok_stock", "shopee_stock", "lazada_stock"):
                if it[kol] is not None:
                    g[kol] = (g[kol] or 0) + it[kol]
            g["stok"] += it["stok"]
            g["qty_mo"] += it["qty_mo"]
            g["sku_count"] += 1
            g["timpang"] += it["status"] == "timpang"
            if it["remark"] in ("restock_urgent", "restock"):
                g["perlu_restock"] += 1
            if not g["product_name"] and it["product_name"]:
                g["product_name"] = it["product_name"]
            g["skus"].append(it)

        produk_items = []
        for g in groups.values():
            g["qty_mo"] = round(g["qty_mo"], 1)
            g["cover_hari"] = round(g["stok"] / g["qty_mo"] * 30) if g["qty_mo"] > 0 else None
            # Remark produk = varian PALING mendesak — agregat produk bisa terlihat
            # aman padahal varian terlarisnya kosong.
            g["remark"] = min((sk["remark"] for sk in g["skus"]),
                              key=lambda r: _RANK_REMARK.get(r, 99), default="sehat")
            g["remark_text"] = next((sk["remark_text"] for sk in g["skus"]
                                     if sk["remark"] == g["remark"]), "")
            g["skus"].sort(key=lambda x: (_RANK_REMARK.get(x["remark"], 99), -x["qty_mo"]))
            produk_items.append(g)

        produk_items.sort(key=lambda g: (_RANK_REMARK.get(g["remark"], 99),
                                         g["cover_hari"] if g["cover_hari"] is not None else 9999,
                                         -g["qty_mo"]))
        return {
            "total": len(produk_items),
            "items": produk_items[offset:offset + limit],
            "group_by": "product",
            "counts_remark": counts_remark,
            "counts_by_status": counts,
            "limit": limit, "offset": offset,
            "meta": meta,
        }

    return {
        "total":            len(items),
        "items":            items[offset:offset + limit],
        "counts_remark":    counts_remark,
        "limit":            limit,
        "offset":           offset,
        "counts_by_status": counts,
        "meta":             meta,
    }


@router.get("/financial")
async def get_financial_statement(
    db: AsyncSession = Depends(get_db),
    bulan: str | None = Query(None),
    marketplace: str | None = Query(None),
):
    from sqlalchemy import text

    fb = "AND bulan = :bulan" if bulan else ""
    fm = "AND marketplace = :mp" if marketplace else ""
    params: dict = {}
    if bulan: params["bulan"] = bulan
    if marketplace: params["mp"] = marketplace

    isr = (await db.execute(text(f"""
        SELECT COALESCE(SUM(net_sales),0) rev, COALESCE(SUM(hpp_total),0) cogs,
               COALESCE(SUM(total_fees),0) fees, COALESCE(SUM(laba_bersih),0) laba_sku
        FROM sales_profit_fact WHERE 1=1 {fb} {fm}
    """), params)).mappings().one()
    revenue = float(isr["rev"]); cogs = float(isr["cogs"])
    fees = abs(float(isr["fees"])); laba_sku = float(isr["laba_sku"])

    ads = abs(float((await db.execute(text(
        f"SELECT COALESCE(SUM(total_amount),0) v FROM ads_cost WHERE 1=1 {fb} {fm}"), params)).scalar() or 0))
    # Bulan+marketplace yang ada penjualan tetapi tak punya catatan iklan sama sekali
    # (Lazada tak diambil dari API; TikTok bulan berjalan menunggu statement) — Rp 0 di
    # sini berarti "belum tercatat", bukan "tidak beriklan".
    iklan_kosong = [
        {"bulan": r["bulan"], "marketplace": r["marketplace"]}
        for r in (await db.execute(text(f"""
            SELECT bulan, marketplace FROM sales_profit_fact
            WHERE net_sales > 0 {fb} {fm} GROUP BY bulan, marketplace HAVING SUM(net_sales) > 0
            EXCEPT SELECT bulan, marketplace FROM ads_cost WHERE 1=1 {fb} {fm}
            ORDER BY 1 DESC, 2 LIMIT 12
        """), params)).mappings().all()
    ]
    returns = float((await db.execute(text(
        f"SELECT COALESCE(SUM(kerugian_total),0) v FROM return_losses WHERE 1=1 {fb} {fm}"), params)).scalar() or 0)
    opex = 0.0
    if not marketplace:  # beban operasional = bersama, hanya di tampilan semua marketplace
        opex = float((await db.execute(text(
            f"SELECT COALESCE(SUM(nominal),0) v FROM expense_logs WHERE 1=1 {fb}"),
            {"bulan": bulan} if bulan else {})).scalar() or 0)

    from api.report_profit import _omzet, _status_pencairan
    omzet = await _omzet(db, bulan, marketplace)
    pencairan = await _status_pencairan(db, bulan, marketplace)

    gross_profit = revenue - cogs
    net_profit = laba_sku - ads - returns - opex
    # Estimasi PPh Final UMKM 0,5% × omzet (peredaran bruto). Estimasi saja —
    # setor/lapor manual via DJP. PPN tak dihitung (sudah include di fee; faktur manual).
    pph_final_est = round(revenue * 0.005)
    laba_setelah_pajak = net_profit - pph_final_est

    ar = float((await db.execute(text(f"""
        SELECT COALESCE(SUM(net_sales),0) v FROM clean_sales
        WHERE order_status='selesai' AND settlement_status='belum_turun' AND is_fake_order=false {fb} {fm}
    """), params)).scalar() or 0)

    # Persediaan = stok × HPP terkini. Tiga hal yang wajib dijaga:
    #  1. HANYA listing AKTIF — listing DELETED/FAILED/FREEZE menyimpan angka stok
    #     BEKU dari saat listing mati, dan produk yang di-relist punya listing lama
    #     yang ikut terhitung.
    #  2. Nama SKU dinormalisasi lewat sku_alias SEBELUM dedup — tanpa ini SKU yang
    #     sama dgn penamaan beda antar marketplace terhitung sebagai barang berbeda.
    #  3. MAX antar marketplace, BUKAN dijumlah — BigSeller menyinkronkan gudang
    #     yang SAMA, jadi menjumlah = dobel hitung.
    # Lazada DIKECUALIKAN saat melihat gabungan: belum ada satu pun sku_alias utk
    # Lazada (penamaannya beda, mis. "Edelweis-Beige-Int: Standar") sehingga tak bisa
    # dideduplikasi, dan stoknya tidak sinkron dgn kanal lain (basi — Lazada nyaris
    # tak ada penjualan). Kalau user memfilter Lazada saja, barulah dipakai.
    inv_sql_parts = []
    if marketplace == "lazada":
        inv_sql_parts.append("SELECT seller_sku, SUM(COALESCE(stock_available,0)) q "
                             "FROM lazada_stock_snapshot WHERE status='active' GROUP BY 1")
    else:
        if marketplace in (None, "tiktok"):
            inv_sql_parts.append("SELECT seller_sku, SUM(COALESCE(stock_available,0)) q "
                                 "FROM tiktok_stock_snapshot WHERE status='ACTIVATE' GROUP BY 1")
        if marketplace in (None, "shopee"):
            inv_sql_parts.append("SELECT seller_sku, SUM(COALESCE(stock_available,0)) q "
                                 "FROM shopee_stock_snapshot WHERE status='NORMAL' GROUP BY 1")
    inventory = 0.0
    if inv_sql_parts:
        union = " UNION ALL ".join(inv_sql_parts)
        inventory = float((await db.execute(text(f"""
            WITH hpp AS (SELECT DISTINCT ON (seller_sku) seller_sku, hpp::numeric h
                         FROM master_hpp_history ORDER BY seller_sku, berlaku_dari DESC),
                 raw AS ({union}),
                 norm AS (SELECT COALESCE(al.canonical_sku, raw.seller_sku) sku, raw.q
                          FROM raw LEFT JOIN sku_alias al ON al.alias_sku = raw.seller_sku),
                 stok AS (SELECT sku, MAX(q) q FROM norm GROUP BY sku)
            SELECT COALESCE(SUM(stok.q * hpp.h),0) v
            FROM stok JOIN hpp ON hpp.seller_sku = stok.sku
        """))).scalar() or 0)

    cash_in = float((await db.execute(text(f"""
        SELECT COALESCE(SUM(settlement_amount),0) v FROM clean_sales
        WHERE settlement_status='lunas' AND is_fake_order=false {fb} {fm}
    """), params)).scalar() or 0)
    cash_out = ads + returns + opex
    cash_net = cash_in - cash_out

    return {
        "bulan": bulan or "all", "marketplace": marketplace or "all",
        "laba_rugi": {
            "pendapatan": revenue, "hpp": cogs, "laba_kotor": gross_profit,
            "biaya_marketplace": fees, "laba_setelah_fee": laba_sku,
            "biaya_iklan": ads, "kerugian_retur": returns, "beban_operasional": opex,
            "laba_bersih": net_profit,
        },
        "pajak": {
            "pph_final_est": pph_final_est,
            "laba_setelah_pajak": laba_setelah_pajak,
        },
        "neraca_parsial": {
            "piutang_usaha": ar,
            "persediaan": inventory,
        },
        "arus_kas": {"masuk": cash_in, "keluar": cash_out, "bersih": cash_net},
        "iklan_belum_tercatat": iklan_kosong,
        # Sama dengan Dashboard: laba rugi berbasis pesanan CAIR; bila >10% pesanan bulan ini
        # belum cair, angkanya sementara dan omzet yang belum cair ditampilkan terpisah.
        "pencairan": {**pencairan, "omzet": omzet, "omzet_belum_cair": round(max(0.0, omzet - revenue), 2)},
        "catatan": "Basis kas (settlement). Bukan akuntansi double-entry; neraca tidak termasuk kas/modal/hutang.",
    }


async def build_listed_items(db: AsyncSession) -> dict:
    tt_rows = (await db.execute(
        select(
            TikTokStockSnapshot.tiktok_sku_id,
            TikTokStockSnapshot.tiktok_product_id,
            TikTokStockSnapshot.seller_sku,
            TikTokStockSnapshot.product_name,
            TikTokStockSnapshot.price,
            TikTokStockSnapshot.original_price,
            TikTokStockSnapshot.stock_available,
            TikTokStockSnapshot.status,
            TikTokStockSnapshot.fetched_at,
        ).where(TikTokStockSnapshot.price.isnot(None))
    )).all()
    sh_rows = (await db.execute(
        select(
            ShopeeStockSnapshot.seller_sku,
            ShopeeStockSnapshot.product_name,
            ShopeeStockSnapshot.price,
            ShopeeStockSnapshot.original_price,
            ShopeeStockSnapshot.stock_available,
            ShopeeStockSnapshot.status,
            ShopeeStockSnapshot.fetched_at,
        ).where(ShopeeStockSnapshot.price.isnot(None))
    )).all()
    from models.models import LazadaStockSnapshot
    lz_rows = (await db.execute(
        select(
            LazadaStockSnapshot.seller_sku,
            LazadaStockSnapshot.product_name,
            LazadaStockSnapshot.price,
            LazadaStockSnapshot.original_price,
            LazadaStockSnapshot.stock_available,
            LazadaStockSnapshot.status,
            LazadaStockSnapshot.fetched_at,
        ).where(LazadaStockSnapshot.price.isnot(None))
    )).all()

    # ── Harga BERLAKU TikTok = activity_price dari promo "Diskon Tetap" aktif ──
    # Harga di snapshot = harga DASAR yg seller input saat upload. Harga yg
    # benar-benar berlaku ke pembeli ada di Promosi (tipe diskon). Build map
    # tiktok_sku_id / tiktok_product_id → harga promo terendah yg aktif.
    now = datetime.now(timezone.utc)

    def _tz(dt):
        if dt is None:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    def _amt(obj):
        ap = (obj or {}).get("activity_price") or {}
        try:
            v = float(ap.get("amount"))
            return v if v > 0 else None
        except (TypeError, ValueError):
            return None

    promo_rows = (await db.execute(
        select(Promotion).where(
            Promotion.tipe == "diskon",
            Promotion.is_active == True,  # noqa: E712
            Promotion.synced_products.isnot(None),
        )
    )).scalars().all()

    sku_promo: dict[str, float] = {}
    prod_promo: dict[str, float] = {}
    # Sifat promo per SKU/produk: flash sale itu SEMENTARA (habis dalam
    # hitungan jam) sedangkan Diskon Tetap adalah harga yang sesungguhnya.
    # Menyamakan keduanya membuat seller memutuskan harga berdasarkan angka
    # yang beberapa jam lagi sudah tidak ada.
    sku_sifat: dict[str, dict] = {}
    prod_sifat: dict[str, dict] = {}
    for p in promo_rows:
        mulai, akhir = _tz(p.mulai_at), _tz(p.berakhir_at)
        if (mulai and mulai > now) or (akhir and akhir < now):
            continue
        sementara = "flash" in (p.nama or "").lower()
        sifat = {"promo_nama": p.nama,
                 "promo_sementara": sementara,
                 "promo_berakhir": akhir.isoformat() if akhir else None}
        for prod in (p.synced_products or []):
            if not isinstance(prod, dict):
                continue
            pid = str(prod.get("tiktok_product_id") or "")
            skus = prod.get("skus") or []
            if skus:
                for s in skus:
                    sid = str(s.get("tiktok_sku_id") or "")
                    amt = _amt(s)
                    if sid and amt:
                        if amt <= sku_promo.get(sid, amt):
                            sku_sifat[sid] = sifat
                        sku_promo[sid] = min(amt, sku_promo.get(sid, amt))
            else:
                amt = _amt(prod)
                if pid and amt:
                    if amt <= prod_promo.get(pid, amt):
                        prod_sifat[pid] = sifat
                    prod_promo[pid] = min(amt, prod_promo.get(pid, amt))

    # HPP terbaru per seller_sku → utk estimasi laba. Pakai get_hpp_bulk yg
    # alias-aware (direct match + fallback sku_alias → canonical) supaya coverage
    # konsisten dgn perhitungan profit di seluruh app.
    from services.hpp_lookup import get_hpp_bulk
    today = now.date()
    all_skus = ({r.seller_sku for r in tt_rows if r.seller_sku}
                | {r.seller_sku for r in sh_rows if r.seller_sku}
                | {r.seller_sku for r in lz_rows if r.seller_sku})
    hpp_resolved = await get_hpp_bulk(db, [(s, today) for s in all_skus])
    hpp_map: dict[str, float] = {s: hpp_resolved.get((s, today)) for s in all_skus if hpp_resolved.get((s, today)) is not None}

    # Fee marketplace EFEKTIF per marketplace (NON-affiliate), dari data settled
    # aktual: (|total_fees| − |affiliate_commission|) / net_sales. Affiliate
    # dipisah karena variabel (di-set seller per produk/campaign). Dipakai sbg
    # default fee di estimasi laba — tiap marketplace beda strukturnya.
    # Jendela 120 hari tanpa pesanan palsu (sama dengan /report/distribusi-fee). Rata-rata seluruh
    # riwayat menyeret fee TikTok ke 24% padahal potongan terbaru 35%; marketplace dengan
    # < 100 pesanan cair di jendela itu memakai 365 hari.
    fee_rates: dict[str, float] = {}
    affiliate_rates: dict[str, float] = {}
    waktu = func.coalesce(CleanSales.paid_time, CleanSales.created_at)
    sekarang = datetime.now(timezone.utc)
    for hari, min_n in ((120, 100), (365, 1)):
        fee_rows = (await db.execute(
            select(
                CleanSales.marketplace,
                func.sum(func.abs(CleanSales.total_fees)).label("tf"),
                func.sum(func.abs(CleanSales.affiliate_commission)).label("af"),
                func.sum(CleanSales.net_sales).label("ns"),
                func.count().label("n"),
            ).where(
                CleanSales.settlement_status == "lunas",
                CleanSales.is_fake_order.is_not(True),
                CleanSales.net_sales > 0,
                waktu >= sekarang - timedelta(days=hari),
            ).group_by(CleanSales.marketplace)
        )).all()
        for r in fee_rows:
            ns = float(r.ns or 0)
            if ns <= 0 or r.marketplace in fee_rates or int(r.n or 0) < min_n:
                continue
            non_aff = float(r.tf or 0) - float(r.af or 0)
            fee_rates[r.marketplace] = round(max(0.0, non_aff) / ns * 100, 2)
            affiliate_rates[r.marketplace] = round(float(r.af or 0) / ns * 100, 2)
    fee_rates.setdefault("tiktok", 20.0)
    fee_rates.setdefault("shopee", 11.0)
    fee_rates.setdefault("lazada", 8.0)

    # Status aktif per marketplace: TikTok ACTIVATE, Shopee NORMAL. Status null
    # (data lama sebelum capture) dianggap aktif supaya tidak hilang dari default.
    _ACTIVE = {"tiktok": "ACTIVATE", "shopee": "NORMAL"}

    def _shopee(rows):
        out = []
        for r in rows:
            status = r.status
            out.append({
                "marketplace":    "shopee",
                "seller_sku":     r.seller_sku or "",
                "product_name":   r.product_name or r.seller_sku or "",
                "price":          float(r.price) if r.price is not None else None,
                "original_price": float(r.original_price) if r.original_price is not None else None,
                "hpp":            hpp_map.get(r.seller_sku) if r.seller_sku else None,
                "stock":          int(r.stock_available) if r.stock_available is not None else 0,
                "status":         status,
                "is_active":      (status is None) or (status == _ACTIVE["shopee"]),
                "from_promo":     False,
                "fetched_at":     r.fetched_at.isoformat() if r.fetched_at else None,
            })
        return out

    def _tiktok(rows):
        out = []
        for r in rows:
            base = float(r.price) if r.price is not None else None
            promo = sku_promo.get(r.tiktok_sku_id) or prod_promo.get(r.tiktok_product_id)
            from_promo = promo is not None and base is not None and promo < base
            eff = promo if from_promo else base
            original = base if from_promo else (
                float(r.original_price) if r.original_price is not None else None)
            status = r.status
            out.append({
                "marketplace":    "tiktok",
                "seller_sku":     r.seller_sku or "",
                "product_name":   r.product_name or r.seller_sku or "",
                "price":          eff,
                "original_price": original,
                "hpp":            hpp_map.get(r.seller_sku) if r.seller_sku else None,
                "stock":          int(r.stock_available) if r.stock_available is not None else 0,
                "status":         status,
                "is_active":      (status is None) or (status == _ACTIVE["tiktok"]),
                "from_promo":     from_promo,
                **((sku_sifat.get(str(r.tiktok_sku_id))
                    or prod_sifat.get(str(r.tiktok_product_id)) or {})
                   if from_promo else {}),
                "fetched_at":     r.fetched_at.isoformat() if r.fetched_at else None,
            })
        return out

    def _lazada(rows):
        # Lazada snapshot: price=harga NORMAL, original_price=harga DISKON (SalePrice).
        # Efektif (dilihat pembeli) = diskon bila ada & lebih murah, else normal.
        out = []
        for r in rows:
            normal = float(r.price) if r.price is not None else None
            special = float(r.original_price) if r.original_price is not None else None
            from_promo = special is not None and normal is not None and special < normal
            eff = special if from_promo else normal
            coret = normal if from_promo else None
            status = r.status
            out.append({
                "marketplace":    "lazada",
                "seller_sku":     r.seller_sku or "",
                "product_name":   r.product_name or r.seller_sku or "",
                "price":          eff,
                "original_price": coret,
                "hpp":            hpp_map.get(r.seller_sku) if r.seller_sku else None,
                "stock":          int(r.stock_available) if r.stock_available is not None else 0,
                "status":         status,
                "is_active":      (status is None) or (str(status).lower() == "active"),
                "from_promo":     from_promo,
                "fetched_at":     r.fetched_at.isoformat() if r.fetched_at else None,
            })
        return out

    items = _tiktok(tt_rows) + _shopee(sh_rows) + _lazada(lz_rows)

    # ── Alias-aware: resolve seller_sku → canonical (sku_alias) supaya produk yg
    # di-rename beda platform (mis. Shopee 'Larkspur-*-All Size' = TikTok 'Violet-*-All
    # Size') tergabung benar & terpisah dari produk lain yg kebetulan se-prefix.
    from models.models import SKUAlias
    alias_rows = (await db.execute(select(SKUAlias.alias_sku, SKUAlias.canonical_sku))).all()
    alias_map = {a: c for a, c in alias_rows}
    for it in items:
        it["canonical_sku"] = alias_map.get(it["seller_sku"], it["seller_sku"])

    # ── Normalisasi harga per produk: varian yg BELUM kena diskon (price==original,
    # mis. SKU baru / stok habis di Shopee yg balik ke harga upload) disamakan ke
    # harga diskon yg dominan di produk+marketplace yg sama. Hanya menyentuh varian
    # undiscounted — TIDAK menimpa diskon yg memang beda. Transparan via flag.
    import re as _re
    from collections import Counter as _Counter, defaultdict as _dd

    def _prefix(sku: str | None):
        if not sku:
            return None
        base = _re.split(r"[-\s]", sku, maxsplit=1)[0]
        base = _re.sub(r"\d+$", "", base).lower()
        return base or None

    disc_prices: dict[tuple, list] = _dd(list)
    for it in items:
        pre = _prefix(it["canonical_sku"])
        if pre and it["price"] is not None and it["original_price"] and it["price"] < it["original_price"]:
            disc_prices[(pre, it["marketplace"])].append(it["price"])
    target_price = {k: _Counter(v).most_common(1)[0][0] for k, v in disc_prices.items() if v}

    for it in items:
        it["normalized"] = False
        it["listed_price"] = it["price"]
        if it["price"] is None:
            continue
        t = target_price.get((_prefix(it["canonical_sku"]), it["marketplace"]))
        is_undiscounted = it["original_price"] is not None and it["price"] >= it["original_price"]
        if t is not None and is_undiscounted and it["price"] != t:
            it["listed_price"] = it["price"]
            it["price"] = t
            it["normalized"] = True

    # ── Harga TRANSAKSI: yang benar-benar dibayar pembeli ───────────────────
    # `price` di atas = harga listing setelah promo "Diskon Tetap" saja. Flash
    # sale, voucher, dan promo live/afiliasi memotong lagi di atasnya dan tidak
    # terlihat di sana sama sekali — Aster tercatat 174.900 padahal 202 dari
    # 300 pesanannya bernilai 103.900. Selisihnya tidak bisa ditebak dari harga
    # listing; satu-satunya sumber yang jujur adalah pesanan yang sudah terjadi.
    #
    # Ditambahkan sebagai field BARU, bukan menimpa `price`: beberapa fitur
    # lain (Peluang Penjualan, perbandingan harga) sudah membaca `price`, dan
    # mengubah artinya diam-diam akan menggeser kesimpulan mereka tanpa ada
    # yang tahu.
    from services.status_pesanan import STATUS_BUCKET as _BUCKET
    sejak_tx = datetime.now(timezone.utc) - timedelta(days=90)
    tx_rows = (await db.execute(
        select(CleanSales.marketplace, CleanSales.seller_sku,
               CleanSales.net_sales, CleanSales.quantity)
        .where(func.coalesce(CleanSales.paid_time, CleanSales.created_at) >= sejak_tx,
               CleanSales.is_fake_order.is_not(True),
               _BUCKET != "dibatalkan",
               CleanSales.net_sales > 0, CleanSales.quantity > 0)
    )).all()
    per_sku: dict[tuple, list[float]] = {}
    for r in tx_rows:
        per_sku.setdefault((r.marketplace, str(r.seller_sku or "").lower()), []).append(
            float(r.net_sales) / int(r.quantity))
    for it in items:
        harga_tx = None
        nilai = per_sku.get((it["marketplace"], str(it["seller_sku"] or "").lower()))
        if nilai:
            nilai = sorted(nilai)
            harga_tx = round(nilai[len(nilai) // 2])
        it["harga_transaksi"] = harga_tx
        it["transaksi_dipakai"] = len(nilai) if nilai else 0
        it["selisih_pct"] = (round((it["price"] - harga_tx) / it["price"] * 100, 1)
                             if harga_tx and it.get("price") else None)

    def _last(rows):
        ts = [r.fetched_at for r in rows if r.fetched_at]
        return max(ts).isoformat() if ts else None

    items.sort(key=lambda i: (i["product_name"].lower(), i["seller_sku"].lower(), i["marketplace"]))
    return {
        "items":   items,
        "count":   len(items),
        "tiktok_synced_at": _last(tt_rows),
        "shopee_synced_at": _last(sh_rows),
        "lazada_synced_at": _last(lz_rows),
        "fee_rates":       fee_rates,
        "affiliate_rates": affiliate_rates,
    }


@router.get("/listed-prices")
async def listed_prices(
    q: str | None = Query(None, description="Filter cari produk/SKU"),
    db: AsyncSession = Depends(get_db),
):
    data = await build_listed_items(db)
    if q:
        ql = q.lower().strip()
        data["items"] = [i for i in data["items"]
                         if ql in i["seller_sku"].lower() or ql in i["product_name"].lower()]
        data["count"] = len(data["items"])
    return data


@router.get("/hasil-aksi")
async def hasil_aksi(segar: bool = False, db: AsyncSession = Depends(get_db)):
    from services.hasil_aksi import muat
    return await muat(db, segar)


@router.get("/kanal-asal")
async def kanal_asal(hari: int = Query(30, ge=7, le=180), db: AsyncSession = Depends(get_db)):
    """TikTok Shop orders by where they were placed (TikTok vs Tokopedia), valid orders only.
    Orders stored before migration 066 have no origin; they count as TIKTOK_SHOP (owner decision 26 Nov 2026:
    1 of 1,500 was Tokopedia — not worth a re-sync)."""
    from sqlalchemy import text
    rows = (await db.execute(text("""
        select coalesce(kanal_asal, 'TIKTOK_SHOP') kanal, count(distinct order_id) pesanan,
               coalesce(sum(quantity), 0) pcs, coalesce(sum(net_sales), 0) omzet
        from clean_sales
        where marketplace = 'tiktok' and is_fake_order is not true and cancelled_time is null
          and coalesce(paid_time, created_at) >= now() - make_interval(days => :h)
        group by 1"""), {"h": hari})).all()
    return {"hari": hari, "kanal": {r.kanal: {"pesanan": int(r.pesanan), "pcs": int(r.pcs), "omzet": round(float(r.omzet))}
                                    for r in rows}}


@router.get("/agenda-harian")
async def agenda_harian(db: AsyncSession = Depends(get_db), _user=_superadmin):
    from services import agenda_harian as ah
    isi = await ah.susun(db, buat=False, fokus=False)
    return {**isi, "teks": ah.teks(isi), "persetujuan_telegram": bool(settings.TELEGRAM_APPROVAL_AKTIF)}


@router.get("/opportunities")
async def opportunities(
    limit: int = Query(60, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
):
    from services.opportunity_engine import compute_opportunities
    return await compute_opportunities(db, limit=limit)


@router.get("/optimasi-listing")
async def optimasi_listing(segar: bool = False, db: AsyncSession = Depends(get_db)):
    from services.optimasi_listing import muat
    return await muat(db, segar)


@router.get("/opportunities/ai-briefing")
async def opportunities_ai_briefing(db: AsyncSession = Depends(get_db)):
    from services.opportunity_engine import compute_opportunities
    from services.opportunity_ai import generate_briefing
    data = await compute_opportunities(db, limit=40)
    ai = await generate_briefing(data)
    if not ai:
        from services import llm
        return {"enabled": False, "total": data["total"], "alasan": llm.GALAT_TERAKHIR,
                "potensi_total_bulan": data["potensi_total_bulan"]}
    return {
        "enabled": True,
        "briefing": ai["briefing"],
        "model": ai["model"],
        "total": data["total"],
        "potensi_total_bulan": data["potensi_total_bulan"],
        "generated_at": data["generated_at"],
    }


@router.get("/restock")
async def restock(
    lead_time_days: int = Query(14, ge=1, le=120),
    coverage_days: int = Query(45, ge=7, le=180),
    safety_days: int = Query(7, ge=0, le=60),
    include_all: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    from services.restock_engine import compute_restock
    from services.area_akses import saring_modal
    hasil = await compute_restock(
        db, lead_time_days=lead_time_days, coverage_days=coverage_days,
        safety_days=safety_days, include_all=include_all,
    )
    # Halaman ini ada di area OPERASIONAL, tapi balasannya membawa `hpp` dan
    # `reorder_value` — harga modal. Staf gudang perlu tahu berapa banyak yang
    # harus dibeli, bukan berapa harga belinya.
    return saring_modal(hasil, user)
