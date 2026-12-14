import asyncio
import os
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from api import harga_berlaku, upload, pipeline, report, report_promo, report_insight, report_profit, master, expenses, fake_orders, cod_risk, analysis, pipeline_runs, catalog
from api import tiktok_oauth, tiktok_sync, shopee_oauth, shopee_sync, auth as auth_router, users as users_router
from api import lazada_oauth, lazada_sync, lazada_write
from api import tiktok_write, shopee_write
from api import push as push_api
from api import resi as resi_api
from api import kemampuan_api
from api import sistem_database as sistem_database_api
from api import listing_bermasalah
from api.tiktok_oauth import router_public as tiktok_oauth_public
from api.shopee_oauth import router_public as shopee_oauth_public
from api.shopee_ams_oauth import router as shopee_ams_oauth, router_public as shopee_ams_oauth_public
from api.lazada_oauth import router_public as lazada_oauth_public
from api.panduan_ukuran import router_public as panduan_ukuran_public
from api import promotions as promotions_router
from api import asisten as asisten_api
from api import retur_aksi as retur_aksi_api
from api import arus_kas, audit_kapabilitas, hasil_promo, report_pesanan, rincian_uang, stok_gudang, stok_mati, stok_sinkron, telegram_webhook, voucher_rekomendasi, webhook_marketplace
from config.logging_config import configure_logging, get_logger
from config import profil
from config.settings import settings
from services.warta import peringatan as warta
from deps.auth import get_current_user, require_role
from deps.staging import tolak_oauth_di_staging, tolak_tulis_marketplace_di_staging

configure_logging()
logger = get_logger(__name__)


def _init_sentry() -> None:
    """Init Sentry kalau SENTRY_DSN diset. No-op kalau kosong / sdk belum ada.

    LoggingIntegration: tiap logger.error(...) di seluruh codebase (termasuk
    error handler scheduler background) otomatis jadi event Sentry + alert,
    tanpa perlu capture_exception manual di tiap except block.
    """
    if not settings.SENTRY_DSN:
        return
    try:
        import logging
        import sentry_sdk
        from sentry_sdk.integrations.logging import LoggingIntegration

        sentry_sdk.init(
            dsn=settings.SENTRY_DSN,
            environment=settings.SENTRY_ENVIRONMENT,
            traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
            send_default_pii=False,   # jangan kirim data buyer/PII ke Sentry
            integrations=[LoggingIntegration(level=logging.INFO, event_level=logging.ERROR)],
        )
        logger.info("Sentry initialized (env=%s)", settings.SENTRY_ENVIRONMENT)
    except Exception as e:
        logger.warning("Sentry init gagal (lanjut tanpa monitoring): %s", e)


_init_sentry()

# ── Jadwal penarikan data ────────────────────────────────────────────────
# Tidak ada satu "sinkron semua" karena marketplace tidak menyediakannya:
# tiap jenis data punya endpoint sendiri dengan biaya yang jauh berbeda.
#
#   Pesanan  SYNC_PESANAN_MENIT (20m) — incremental, tanya "apa yang berubah
#            sejak sinkron terakhir". Biasanya 1 panggilan, ~1 detik. Murah,
#            jadi sering.
#   Stok     INVENTORY_REFRESH_INTERVAL_HOURS (6j) — TIDAK ada endpoint
#            "apa yang berubah": satu panggilan detail PER PRODUK (TikTok) dan
#            satu panggilan model PER ITEM (Shopee) -> ~900 panggilan, menit-
#            menit lamanya. Terlalu mahal untuk tiap 20 menit, DAN penyebab
#            terbesar stok berubah (penjualan) sudah tertangkap lewat sinkron
#            pesanan + _run_segar_stok_terjual() yang menyegarkan listing yang
#            baru laku saja. Putaran 6 jam ini untuk perubahan yang TIDAK
#            berasal dari penjualan: stok diubah manual di Seller Center,
#            listing baru, listing dibekukan.
#   Promo    1j — flash sale bisa menyala/mati kapan saja, listnya satu
#            panggilan per toko (murah).
#   Katalog  6j — nama/kategori/gambar produk nyaris tidak pernah berubah.
#   Token    1j — akses token TikTok/Shopee kedaluwarsa dalam hitungan jam.
TOKEN_REFRESH_INTERVAL_HOURS = 1
INVENTORY_REFRESH_INTERVAL_HOURS = settings.JEDA_STOK_JAM
PROMO_REFRESH_INTERVAL_HOURS = 1


async def _run_scheduled_sync() -> list[str]:
    """Jalankan incremental sync untuk semua toko TikTok + Shopee + Lazada yang
    terhubung — BERSAMAAN, satu tugas per marketplace. Dulu berurutan: sinkron
    yang lama (TikTok bulan lalu, riwayat penuh Shopee tiap hari/redeploy)
    menahan marketplace lain sampai lebih dari satu jam. Rate limit per
    marketplace terpisah, dan tiap tugas memakai sesi DB-nya sendiri.
    Returns toko yang GAGAL disinkron (kosong = semua berhasil) — cermin stok
    otomatis ditahan bila ada, karena pesanannya tidak terbaca."""
    import asyncio
    from config.database import AsyncSessionLocal

    async def _tiktok() -> list[str]:
        gagal: list[str] = []
        try:
            from services.tiktok_sync import auto_sync_all_shops as auto_sync_tiktok
            async with AsyncSessionLocal() as db:
                results = await auto_sync_tiktok(db)
            for shop_id, r in results.items():
                logger.info("Auto TikTok sync: shop=%s success=%s saved=%d error=%s",
                            shop_id, r.success, r.records_saved, r.error)
                if not r.success:
                    gagal.append(f"TikTok {shop_id}")
        except Exception as e:
            logger.error("Auto TikTok sync error: %s", e)
            gagal.append("TikTok")
        return gagal

    async def _dict_sync(nama: str, fn_path: str) -> list[str]:
        gagal: list[str] = []
        try:
            modul, fn = fn_path.rsplit(".", 1)
            fungsi = getattr(__import__(modul, fromlist=[fn]), fn)
            async with AsyncSessionLocal() as db:
                results = await fungsi(db)
            from services.sinkron_hasil import toko_gagal
            for shop_id, r in results.items():
                logger.info("Auto %s sync: shop=%s result=%s", nama, shop_id, r)
            gagal.extend(toko_gagal(nama, results))
        except Exception as e:
            logger.error("Auto %s sync error: %s", nama, e)
            gagal.append(nama)
        return gagal

    hasil = await asyncio.gather(
        _tiktok(),
        _dict_sync("Lazada", "services.lazada_sync.auto_sync_all_lazada_shops"),
        _dict_sync("Shopee", "services.shopee_sync.auto_sync_all_shopee_shops"),
    )
    return [g for daftar in hasil for g in daftar]


def _jeda_sync_pesanan_menit() -> int:
    """Jeda sinkron pesanan otomatis (env SYNC_PESANAN_MENIT, bawaan 20 menit).
    Saat cermin stok otomatis menyala, jeda ini adalah jendela oversell."""
    return max(5, int(settings.SYNC_PESANAN_MENIT or 20))


_TAHAN_CERMIN: dict[str, float | None] = {"diperingatkan": None}


_GAGAL_DIKABARI: dict = {}


async def _run_cermin_stok(sinkron_gagal: list[str]):
    """Cermin Stok Gudang ke semua kanal — tepat setelah sinkron pesanan, saat
    pesanan baru sudah mengurangi tersedia. Hanya bila STOK_KIRIM_AKTIF dan
    STOK_CERMIN_OTOMATIS menyala (services/stok_kirim.py).

    DITAHAN bila sinkron pesanan satu toko pun gagal: pesanan yang tidak
    terbaca membuat tersedia gudang terlalu tinggi, dan mengirimnya berarti
    menawarkan barang yang sudah terjual (oversell). Token toko mati =
    cermin berhenti sampai tokennya dibetulkan atau tokonya diputus."""
    if not (settings.STOK_KIRIM_AKTIF and settings.STOK_CERMIN_OTOMATIS):
        return
    from config.database import AsyncSessionLocal
    from services.stok_kirim import KirimDitolak, RemDarurat, cerminkan
    from services.telegram_notify import send_telegram_message
    if sinkron_gagal:
        daftar = ", ".join(sinkron_gagal)
        logger.warning("Cermin stok otomatis DITAHAN — sinkron pesanan gagal: %s", daftar)
        sekarang = time.monotonic()
        terakhir = _TAHAN_CERMIN["diperingatkan"]
        # Peringatan pertama selalu terkirim; sesudahnya maks. satu per 6 jam.
        # (Bukan "0.0": monotonic() dihitung sejak mesin menyala, bisa < 6 jam.)
        if terakhir is None or sekarang - terakhir > 6 * 3600:
            _TAHAN_CERMIN["diperingatkan"] = sekarang
            await warta("Cermin stok ditahan",
                        f"Cermin stok otomatis ditahan karena sinkron pesanan gagal untuk {daftar}. "
                        "Sampai sinkron berhasil, angka stok gudang belum bisa dipercaya.", url="/stok")
        return
    try:
        async with AsyncSessionLocal() as db:
            hasil = await cerminkan(db)
        logger.info("Cermin stok otomatis: ok=%d gagal=%d dilewati=%d",
                    hasil["ok"], hasil["gagal"], hasil.get("dilewati", 0))
        if hasil["gagal"]:
            await send_telegram_message(
                f"⚠️ Cermin stok otomatis: {hasil['gagal']} listing GAGAL dikirim "
                f"({hasil['ok']} berhasil). Lihat Stok Gudang → Kirim → Log.", parse_mode="")
        if hasil["gagal"]:
            from services.stok_kirim import gagal_berulang
            async with AsyncSessionLocal() as db:
                berulang = await gagal_berulang(db)
            baru = [b for b in berulang if time.monotonic() - _GAGAL_DIKABARI.get((b["seller_sku"], b["kanal"]), -1e9) > 6 * 3600]
            if baru:
                for b in baru:
                    _GAGAL_DIKABARI[(b["seller_sku"], b["kanal"])] = time.monotonic()
                baris = "\n".join(f"• {b['seller_sku']} ({b['kanal'][:12]}): {b['pesan']}" for b in baru[:10])
                await warta("Kirim stok gagal berulang",
                            f"{len(baru)} listing gagal dikirim 3 kali berturut-turut:\n{baris}\n\n"
                            "Cek log pengiriman di menu Stok Gudang.", url="/stok")
    except RemDarurat as e:
        logger.error("Cermin stok otomatis berhenti: %s", e)
        await warta("Cermin stok berhenti (rem darurat)", str(e), url="/stok")
    except KirimDitolak as e:
        logger.warning("Cermin stok otomatis dilewati: %s", e)
    except Exception as e:
        logger.error("Cermin stok otomatis error: %s", e)


async def _run_token_refresh():
    from config.database import AsyncSessionLocal
    from services.token_refresh import refresh_expiring_tokens
    try:
        async with AsyncSessionLocal() as db:
            result = await refresh_expiring_tokens(db)
        if result["checked"] > 0:
            logger.info(
                "Token refresh: checked=%d refreshed=%d failed=%d",
                result["checked"], result["refreshed"], result["failed"],
            )
        await _warta_koneksi_putus(result.get("gagal") or [])
    except Exception as e:
        logger.error("Token refresh scheduler error: %s", e)


async def _warta_koneksi_putus(gagal: list[dict] | None = None):
    """Once a day each: a connection already expired (sync skips it silently), a refresh token about to run
    out (needs a manual reconnect), and a refresh that keeps failing while the access token is about to lapse."""
    from datetime import datetime, timedelta, timezone
    from config.database import AsyncSessionLocal
    from services.jadwal_harian import sudah_hari_ini, tandai
    from services.token_refresh import (gagal_mepet, koneksi_putus, segera_putus, teks_koneksi_putus,
                                        teks_refresh_gagal, teks_segera_putus)
    hari = datetime.now(timezone(timedelta(hours=7))).date()
    async with AsyncSessionLocal() as db:
        putus = await koneksi_putus(db)
        for r in putus:
            logger.warning("Koneksi %s shop=%s kedaluwarsa sejak %s", r.marketplace, r.shop_id, r.expires_at)
        if putus and not await sudah_hari_ini(db, "warta:koneksi_putus", hari):
            if await warta("Koneksi toko putus", teks_koneksi_putus(putus), url="/connections"):
                await tandai(db, "warta:koneksi_putus", hari)
        segera = await segera_putus(db)
        if segera and not await sudah_hari_ini(db, "warta:koneksi_segera", hari):
            if await warta("Hubungkan ulang toko", teks_segera_putus(segera), url="/connections"):
                await tandai(db, "warta:koneksi_segera", hari)
        mepet = gagal_mepet(gagal or [])
        if mepet and not await sudah_hari_ini(db, "warta:refresh_gagal", hari):
            if await warta("Perpanjangan token gagal", teks_refresh_gagal(mepet), url="/connections"):
                await tandai(db, "warta:refresh_gagal", hari)


async def _run_telegram_action_items_check():
    from config.database import AsyncSessionLocal
    from services.telegram_notify import notify_action_items_if_changed
    try:
        from api.report_insight import get_action_items
        async with AsyncSessionLocal() as db:
            result = await get_action_items(db)
        sent = await notify_action_items_if_changed(result["items"])
        if sent:
            logger.info("Telegram action items notification sent")
    except Exception as e:
        logger.error("Telegram notification check error: %s", e)


_expense_bulan_beres: str | None = None   # bulan yang sudah dicek — jangan bangunkan DB tiap jam


_KEMASAN_HARI: list = [None]


async def _run_biaya_kemasan(bulan: str):
    """Biaya kemasan per paket (services/biaya_kemasan.py): sekali sehari untuk bulan berjalan dan
    bulan lalu (paket akhir bulan bisa baru tercatat dikirim belakangan)."""
    from datetime import date as _date
    from config.database import AsyncSessionLocal
    from services.biaya_kemasan import perbarui_bulan
    hari = _date.today().isoformat()
    if _KEMASAN_HARI[0] == hari:
        return
    th, bl = map(int, bulan.split("-"))
    lalu = f"{th - (bl == 1):04d}-{12 if bl == 1 else bl - 1:02d}"
    try:
        ada = False
        async with AsyncSessionLocal() as db:
            for b in (lalu, bulan):
                hasil = await perbarui_bulan(db, b)
                if hasil:
                    ada = True
                    logger.info("Biaya kemasan %s: %s", b, hasil)
        if ada:   # belum ada item per paket = cek lagi jam berikutnya (item baru langsung terhitung)
            _KEMASAN_HARI[0] = hari
    except Exception as e:  # noqa: BLE001 — migrasi 065 belum terpasang dsb.
        logger.warning("Biaya kemasan gagal: %s", str(e)[:200])


async def _run_expense_recurring():
    global _expense_bulan_beres
    from api.expenses import KATEGORI_VALID
    from config.database import AsyncSessionLocal
    from services.expense_recurring import bulan_wib, ensure_month_generated
    bulan = bulan_wib()
    await _run_biaya_kemasan(bulan)
    if bulan == _expense_bulan_beres:
        return
    try:
        async with AsyncSessionLocal() as db:
            hasil = await ensure_month_generated(db, bulan, KATEGORI_VALID)
        _expense_bulan_beres = bulan
        if hasil:
            logger.info("Pengeluaran rutin %s: %d log dibuat", hasil["bulan"], hasil["generated"])
    except Exception as e:
        logger.error("Expense recurring scheduler error: %s", e)


async def _expense_recurring_scheduler():
    """Cek tiap jam; self-gate di ensure_month_generated (tidak membuat ulang log yang dihapus)."""
    await asyncio.sleep(180)
    await _run_expense_recurring()
    while True:
        await asyncio.sleep(3600)
        await _run_expense_recurring()


async def _prediksi_scheduler():
    """Hangatkan cache prediksi Dashboard saat menyala dan tiap ganti hari WIB. Melatih
    ulang ±35 dtk — dulu dibayar pengunjung pertama tiap hari & setiap selesai deploy."""
    from datetime import datetime, timedelta, timezone
    from config.database import AsyncSessionLocal
    from api.report_profit import prediksi_hari_ini
    wib = timezone(timedelta(hours=7))
    await asyncio.sleep(45)
    while True:
        try:
            async with AsyncSessionLocal() as db:
                await prediksi_hari_ini(db)
        except Exception as e:
            logger.warning("Hangatkan prediksi gagal: %s", e)
        sekarang = datetime.now(wib)
        besok = (sekarang + timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0)
        await asyncio.sleep((besok - sekarang).total_seconds())


async def _telegram_notify_scheduler():
    """Hourly check; each job runs only when due by its saved last run (see _jalan_bila_jatuh_tempo).
    Until 14 Dec 2026 the 3-hourly loop sat inside _run_retensi, so log cleanup ran only when a deploy
    restarted the app."""
    await asyncio.sleep(60)
    while True:
        await _jalan_bila_jatuh_tempo("aksi", 3 * 3600, _run_telegram_action_items_check)
        await _jalan_bila_jatuh_tempo("retensi", 24 * 3600, _run_retensi)
        await asyncio.sleep(3600)


async def _run_retensi():
    try:
        from config.database import AsyncSessionLocal
        from services import retensi
        async with AsyncSessionLocal() as db:
            hasil = await retensi.bersihkan(db)
        logger.info("Retensi log %d hari: %s", retensi.HARI, hasil)
    except Exception as e:  # noqa: BLE001 — cleanup must never stop the sync
        logger.warning("Retensi log gagal: %s", str(e)[:200])


async def _run_inventory_refresh():
    from config.database import AsyncSessionLocal
    from services.tiktok_inventory import sync_tiktok_inventory
    from services.shopee_inventory import sync_shopee_inventory
    from services.tiktok_sync import get_connected_shop_ids as get_tt_shops
    from services.shopee_sync import get_connected_shop_ids as get_sh_shops
    try:
        async with AsyncSessionLocal() as db:
            tt_shops = await get_tt_shops(db)
        for shop_id in tt_shops:
            try:
                async with AsyncSessionLocal() as db:
                    result = await sync_tiktok_inventory(db, shop_id)
                logger.info("Auto TikTok inventory: shop=%s products=%d skus=%d",
                            shop_id, result["total_products"], result["total_skus"])
            except Exception as e:
                logger.warning("Auto TikTok inventory shop=%s gagal: %s", shop_id, e)

        async with AsyncSessionLocal() as db:
            sh_shops = await get_sh_shops(db)
        for shop_id in sh_shops:
            try:
                async with AsyncSessionLocal() as db:
                    result = await sync_shopee_inventory(db, shop_id)
                logger.info("Auto Shopee inventory: shop=%s items=%d skus=%d",
                            shop_id, result["total_items"], result["total_skus"])
            except Exception as e:
                logger.warning("Auto Shopee inventory shop=%s gagal: %s", shop_id, e)

        from services.lazada_inventory import sync_lazada_inventory
        from services.lazada_sync import get_connected_shop_ids as get_lz_shops
        async with AsyncSessionLocal() as db:
            lz_shops = await get_lz_shops(db)
        for shop_id in lz_shops:
            try:
                async with AsyncSessionLocal() as db:
                    result = await sync_lazada_inventory(db, shop_id)
                logger.info("Auto Lazada inventory: shop=%s skus=%d", shop_id, result.get("total_skus", 0))
            except Exception as e:
                logger.warning("Auto Lazada inventory shop=%s gagal: %s", shop_id, e)
    except Exception as e:
        logger.error("Inventory scheduler error: %s", e)

    # Kesehatan toko Shopee — disnapshot bareng inventory supaya dashboard
    # membacanya dari DB, bukan memanggil API tiap halaman dibuka.
    try:
        from services.shop_health import snapshot_shopee
        from services.shopee_sync import get_connected_shop_ids as get_sh
        async with AsyncSessionLocal() as db:
            shops = await get_sh(db)
        for shop_id in shops:
            async with AsyncSessionLocal() as db:
                h = await snapshot_shopee(db, shop_id)
            logger.info("Shop health Shopee: rating=%s gagal=%s",
                        h.get("rating"), h.get("gagal"))
    except Exception as e:
        logger.warning("Snapshot kesehatan toko gagal: %s", e)

    # Snapshot baru saja segar — cek listing yang dibekukan/ditolak marketplace.
    # Tidak ada panggilan API: alasan moderasi sudah ikut tersimpan saat sync.
    try:
        from services.listing_health import scan_listing_health
        async with AsyncSessionLocal() as db:
            hasil = await scan_listing_health(db)
        if hasil.get("baru"):
            logger.warning("Listing bermasalah BARU: %d (total %d)",
                           hasil["baru"], hasil["bermasalah"])
    except Exception as e:
        logger.warning("Listing health scan gagal: %s", e)


async def _sisa_jeda_inventory() -> int:
    from datetime import datetime, timezone
    from sqlalchemy import text
    from config.database import AsyncSessionLocal
    try:
        async with AsyncSessionLocal() as db:
            t = (await db.execute(text("select max(fetched_at) from tiktok_stock_snapshot"))).scalar()
    except Exception as e:  # noqa: BLE001
        logger.warning("Umur snapshot stok tak terbaca: %s", e)
        return 0
    if t is None:
        return 0
    umur = (datetime.now(timezone.utc) - t).total_seconds()
    return max(0, int(INVENTORY_REFRESH_INTERVAL_HOURS * 3600 - umur))


async def _inventory_refresh_scheduler():
    await asyncio.sleep(5 * 60)
    # A redeploy must not refresh a catalogue that is still fresh (~900 TikTok calls + upserts each time).
    sisa = await _sisa_jeda_inventory()
    if sisa > 0:
        logger.info("Inventory masih segar — refresh berikutnya %d menit lagi", sisa // 60)
        await asyncio.sleep(sisa)
    await _run_inventory_refresh()
    while True:
        await asyncio.sleep(INVENTORY_REFRESH_INTERVAL_HOURS * 3600)
        await _run_inventory_refresh()


async def _run_segar_stok_terjual():
    """Segarkan stok kanal untuk listing yang pesanannya baru masuk.

    Sinkron stok PENUH mahal (satu panggilan per produk) sehingga hanya jalan
    tiap INVENTORY_REFRESH_INTERVAL_HOURS jam. Yang paling cepat basi justru
    SKU yang baru laku, dan listing itu sudah kita ketahui dari pesanan yang
    barusan ditarik — jadi disegarkan di sini, tiap putaran sinkron pesanan.
    Lihat services/stok_terjual.py.

    Jendela 2x jeda sinkron: pesanan yang masuk tepat saat putaran sebelumnya
    berjalan baru tercatat setelahnya, dan tidak boleh terlewat.
    """
    from datetime import datetime, timezone, timedelta
    from config.database import AsyncSessionLocal
    from services.stok_terjual import segarkan_stok_terjual

    sejak = datetime.now(timezone.utc) - timedelta(minutes=_jeda_sync_pesanan_menit() * 2)
    try:
        async with AsyncSessionLocal() as db:
            await segarkan_stok_terjual(db, sejak)
    except Exception as e:
        logger.error("Segar stok terjual error: %s", e)


async def _run_notif_pesanan():
    from config.database import AsyncSessionLocal
    from services.push_notif import notifikasi_pesanan_baru
    try:
        async with AsyncSessionLocal() as db:
            hasil = await notifikasi_pesanan_baru(db)
        if hasil.get("baru"):
            logger.info("Web Push pesanan baru: %s", hasil)
    except Exception as e:
        logger.error("Web Push pesanan baru error: %s", e)


async def _pesanan_masuk_scheduler():
    from config.database import AsyncSessionLocal
    from services import push_notif
    from services.pesanan_masuk import periksa
    await asyncio.sleep(60)
    while True:
        if push_notif.aktif():
            try:
                async with AsyncSessionLocal() as db:
                    hasil = await periksa(db)
                if hasil.get("baru") or hasil.get("gagal"):
                    logger.info("Cek pesanan baru: %s", hasil)
            except Exception as e:
                logger.error("Cek pesanan baru error: %s", e)
        await asyncio.sleep(max(30, settings.PESANAN_MASUK_DETIK))


_BAYANGAN_TERAKHIR: list = [None]


async def _run_bayangan_stok():
    if not settings.STOK_BAYANGAN_AKTIF or settings.STOK_KIRIM_AKTIF:
        return
    sekarang = time.monotonic()
    if _BAYANGAN_TERAKHIR[0] is not None and sekarang - _BAYANGAN_TERAKHIR[0] < 3600:
        return
    _BAYANGAN_TERAKHIR[0] = sekarang
    try:
        from config.database import AsyncSessionLocal
        from services.stok_bayangan import catat
        async with AsyncSessionLocal() as db:
            hasil = await catat(db)
        logger.info("Mode bayangan: dinilai=%d beda=%d", hasil["sku_dinilai"], hasil["sku_beda"])
    except Exception as e:  # noqa: BLE001 — tabel belum dimigrasi tidak boleh menghentikan sinkron
        logger.warning("Mode bayangan gagal: %s", str(e)[:200])


async def _run_alarm_rugi():
    if not settings.ALARM_RUGI_AKTIF:
        return
    try:
        from config.database import AsyncSessionLocal
        from services import alarm_rugi
        async with AsyncSessionLocal() as db:
            temuan = await alarm_rugi.periksa(db)
        if temuan:
            await warta("Pesanan terjual rugi", alarm_rugi.pesan(temuan), url="/pesanan")
    except Exception as e:  # noqa: BLE001 — alarm tidak boleh menghentikan sinkron
        logger.warning("Alarm rugi gagal: %s", str(e)[:200])


async def _run_sku_baru():
    try:
        from config.database import AsyncSessionLocal
        from services import sku_baru
        async with AsyncSessionLocal() as db:
            await sku_baru.periksa(db)
    except Exception as e:  # noqa: BLE001 — must not stop the sync cycle
        logger.warning("Pemeriksaan SKU baru gagal: %s", str(e)[:200])


async def _run_pantau_tiktok():
    """On the order-sync window every 3 hours: new TikTok sample requests (each has an approval deadline), and once
    a WIB day the campaign registrations awaiting the owner's confirmation. Both email once per item."""
    if settings.is_staging:
        return
    from datetime import datetime
    from config.database import AsyncSessionLocal
    try:
        from services.tiktok_affiliate import kabari_sampel
        async with AsyncSessionLocal() as db:
            await kabari_sampel(db)
    except Exception as e:  # noqa: BLE001 — must not stop the sync cycle
        logger.warning("Kabar sampel TikTok gagal: %s", str(e)[:200])
    try:
        from services import tiktok_campaign
        from services.jadwal_harian import sudah_hari_ini, tandai
        from services.teks_id import WIB
        from services.tiktok_client import TikTokClient
        from services.tiktok_sync import get_connected_shop_ids
        hari = datetime.now(WIB).date()
        async with AsyncSessionLocal() as db:
            if await sudah_hari_ini(db, "campaign_tiktok:diperiksa", hari):
                return
            shop_ids = await get_connected_shop_ids(db)
            if not shop_ids:
                return
            client = await TikTokClient.from_db(db, shop_ids[0])
            await db.commit()
            async with client:
                data = await tiktok_campaign.muat(client)
                await tiktok_campaign.nilai_menunggu(db, client, data)
            await tiktok_campaign.beri_nama(db, data["menunggu"])
            await tiktok_campaign.kabari_menunggu(db, data)
            await tandai(db, "campaign_tiktok:diperiksa", hari)
    except Exception as e:  # noqa: BLE001
        logger.warning("Pemeriksaan campaign TikTok gagal: %s", str(e)[:200])


async def _run_voucher_berakhir():
    """Store vouchers ending within two days with no replacement yet: one email + push per voucher."""
    if settings.is_staging:
        return
    try:
        from config.database import AsyncSessionLocal
        from services import voucher_perpanjang
        async with AsyncSessionLocal() as db:
            await voucher_perpanjang.kabari(db)
    except Exception as e:  # noqa: BLE001 — must not stop the sync cycle
        logger.warning("Pengingat voucher berakhir gagal: %s", str(e)[:200])


_SIKLUS_KUNCI = asyncio.Lock()   # jadwal & webhook tidak boleh menjalankan putaran bersamaan


async def _sinkron_pesanan_lalu_stok():
    """Satu putaran: tarik pesanan -> segarkan stok yang baru terjual ->
    cermin stok gudang ke kanal (bila dinyalakan). Urutannya penting: cermin
    membandingkan dengan snapshot stok, jadi snapshot harus segar dulu."""
    async with _SIKLUS_KUNCI:
        gagal = await _run_scheduled_sync()
        await _run_alarm_rugi()
        await _run_sku_baru()
        await _run_segar_stok_terjual()
        await _run_notif_pesanan()
        await _run_cermin_stok(gagal)
        await _run_bayangan_stok()


# Neon sleeps after 5 idle minutes. Hourly jobs firing at their own minute kept waking it between order syncs,
# so they ride the order-sync window (_tumpang) and their own loops only run what is overdue (26 Nov 2026).
_TERAKHIR_JALAN: dict[str, float] = {}
_TENGGANG_DETIK = 300
_JADWAL_TERMUAT = [False]


async def _muat_jadwal_tersimpan() -> None:
    """Once per process: last runs saved in push_state ('jadwal:<key>', the same records jadwal_harian.berkala
    keeps). Kept only in memory, every redeploy ran promo sync, action items and log cleanup again on boot; on
    a development day with many deploys that was real marketplace calls and database egress for nothing."""
    if _JADWAL_TERMUAT[0]:
        return
    _JADWAL_TERMUAT[0] = True
    from datetime import datetime, timezone
    from sqlalchemy import text as _text
    from config.database import AsyncSessionLocal
    try:
        async with AsyncSessionLocal() as db:
            rows = (await db.execute(_text("select kunci, nilai from push_state where kunci like 'jadwal:%'"))).all()
    except Exception as e:  # noqa: BLE001 — without the records the old behaviour (run when first due) remains
        logger.warning("Jadwal tersimpan tak terbaca: %s", str(e)[:120])
        return
    jam_dinding, sekarang = datetime.now(timezone.utc), time.monotonic()
    for r in rows:
        try:
            umur = (jam_dinding - datetime.fromisoformat(r.nilai)).total_seconds()
        except (TypeError, ValueError):
            continue
        _TERAKHIR_JALAN.setdefault(r.kunci.removeprefix("jadwal:"), sekarang - max(0.0, umur))


async def _jalan_bila_jatuh_tempo(kunci: str, jeda_detik: float, fungsi) -> None:
    from services.jadwal_harian import catat_jalan
    await _muat_jadwal_tersimpan()
    sekarang = time.monotonic()
    if sekarang - _TERAKHIR_JALAN.get(kunci, -1e12) < jeda_detik - _TENGGANG_DETIK:
        return
    _TERAKHIR_JALAN[kunci] = sekarang
    await catat_jalan(kunci)
    await fungsi()


async def _tumpang(sebelum: bool) -> None:
    """Jobs that share the order-sync wake window: token refresh before the sync, promo and action items after."""
    if sebelum:
        await _jalan_bila_jatuh_tempo("token", TOKEN_REFRESH_INTERVAL_HOURS * 3600, _run_token_refresh)
        return
    await _jalan_bila_jatuh_tempo("promo", PROMO_REFRESH_INTERVAL_HOURS * 3600, _run_promo_sync)
    await _jalan_bila_jatuh_tempo("aksi", 3 * 3600, _run_telegram_action_items_check)
    await _jalan_bila_jatuh_tempo("pantau_tiktok", 3 * 3600, _run_pantau_tiktok)
    await _jalan_bila_jatuh_tempo("voucher_berakhir", 6 * 3600, _run_voucher_berakhir)


async def _auto_sync_scheduler():
    await asyncio.sleep(120)
    logger.info("Auto sync first run (post-startup, interval=%dm)", _jeda_sync_pesanan_menit())
    await _sinkron_pesanan_lalu_stok()
    while True:
        await asyncio.sleep(_jeda_sync_pesanan_menit() * 60)
        logger.info("Auto sync triggered (interval=%dm)", _jeda_sync_pesanan_menit())
        await _tumpang(sebelum=True)
        await _sinkron_pesanan_lalu_stok()
        await _tumpang(sebelum=False)


async def _run_promo_sync():
    from config.database import AsyncSessionLocal
    from services.tiktok_promotion_sync import sync_tiktok_promotions
    from services.tiktok_sync import get_connected_shop_ids

    try:
        async with AsyncSessionLocal() as db:
            shop_ids = await get_connected_shop_ids(db)
        for shop_id in shop_ids:
            try:
                async with AsyncSessionLocal() as db:
                    result = await sync_tiktok_promotions(db, shop_id)
                logger.info(
                    "Auto promo sync: shop=%s upserted=%s",
                    shop_id, result.get("upserted", "?"),
                )
            except Exception as e:
                logger.warning("Auto promo sync shop=%s gagal: %s", shop_id, e)
    except Exception as e:
        logger.error("Promo sync scheduler error: %s", e)

    try:
        from services.shopee_promotion_sync import sync_shopee_promotions
        from services.shopee_sync import get_connected_shop_ids as get_sh_shops
        async with AsyncSessionLocal() as db:
            sh_shops = await get_sh_shops(db)
        for shop_id in sh_shops:
            try:
                async with AsyncSessionLocal() as db:
                    r = await sync_shopee_promotions(db, shop_id)
                logger.info("Auto promo sync Shopee: shop=%s ditemukan=%s",
                            shop_id, r.get("ditemukan", "?"))
            except Exception as e:
                logger.warning("Auto promo sync Shopee shop=%s gagal: %s", shop_id, e)
    except Exception as e:
        logger.error("Promo sync Shopee error: %s", e)

    try:
        from services.lazada_promotion_sync import sync_lazada_promotions
        from services.lazada_sync import get_connected_shop_ids as get_lz_shops
        async with AsyncSessionLocal() as db:
            lz_shops = await get_lz_shops(db)
        for shop_id in lz_shops:
            try:
                async with AsyncSessionLocal() as db:
                    r = await sync_lazada_promotions(db, shop_id)
                logger.info("Auto promo sync Lazada: shop=%s ditemukan=%s", shop_id, r.get("ditemukan", "?"))
            except Exception as e:
                logger.warning("Auto promo sync Lazada shop=%s gagal: %s", shop_id, e)
    except Exception as e:
        logger.error("Promo sync Lazada error: %s", e)


async def _promo_sync_scheduler():
    await asyncio.sleep(3 * 60)
    await _jalan_bila_jatuh_tempo("promo", PROMO_REFRESH_INTERVAL_HOURS * 3600, _run_promo_sync)
    while True:
        await asyncio.sleep(PROMO_REFRESH_INTERVAL_HOURS * 3600)
        await _jalan_bila_jatuh_tempo("promo", PROMO_REFRESH_INTERVAL_HOURS * 3600, _run_promo_sync)


async def _run_catalog_sync():
    from sqlalchemy import text as sa_text

    from config.database import AsyncSessionLocal
    from services.catalog_sync import sync_catalog
    from services.tiktok_sync import get_connected_shop_ids
    try:
        async with AsyncSessionLocal() as db:
            tiktok = await get_connected_shop_ids(db)
            shopee = (await db.execute(sa_text(
                "select shop_id from oauth_tokens "
                "where marketplace = 'shopee' and is_active limit 1"
            ))).scalar()
            hasil = await sync_catalog(
                db,
                tiktok[0] if tiktok else None,
                str(shopee) if shopee else None,
            )
        logger.info("Katalog website: %s produk, %s gambar baru, %s dinonaktifkan",
                    hasil.get("produk"), hasil.get("gambar_baru"), hasil.get("dinonaktifkan"))
    except Exception as e:
        logger.error("Sync katalog gagal: %s", str(e)[:200])


# Tiap 6 jam, bukan sehari sekali. Produk dan gambarnya memang jarang
# berubah, tapi HARGA-nya tidak: flash sale, diskon, dan voucher SmartAuto
# datang-pergi dalam hitungan jam. Website yang menampilkan harga kemarin
# membuat pengunjung mengklik ke marketplace lalu menemukan angka berbeda —
# dan itu justru merusak kepercayaan yang hendak dibangun etalase ini.
#
# Biayanya tidak besar: gambar yang sudah ada dilewati, jadi satu siklus
# tinggal panggilan API katalog.
JEDA_SYNC_KATALOG_JAM = 6


async def _catalog_sync_scheduler():
    from services.jadwal_harian import berkala
    await asyncio.sleep(10 * 60)
    await berkala("katalog", JEDA_SYNC_KATALOG_JAM, _run_catalog_sync)


async def _run_broadcast_reminder():
    from config.database import AsyncSessionLocal
    from services.broadcast_reminder import run_broadcast_reminder
    try:
        async with AsyncSessionLocal() as db:
            result = await run_broadcast_reminder(db)
        if result.get("sent"):
            logger.info("Broadcast reminder sent: %s", result.get("scheme"))
    except Exception as e:
        logger.error("Broadcast reminder scheduler error: %s", e)

    # Pengingat iklan H-1 — anggaran terbatas, jadi hari beriklan tidak boleh
    # terlewat. Fungsinya self-gate (hanya kirim di JAM_INGAT_WIB, sekali/hari).
    try:
        from services.ads_calendar import ingatkan_iklan_besok
        async with AsyncSessionLocal() as db:
            hasil = await ingatkan_iklan_besok(db)
        if hasil.get("sent"):
            logger.info("Pengingat iklan terkirim untuk %s", hasil.get("tanggal"))
    except Exception as e:
        logger.warning("Pengingat iklan gagal: %s", e)


async def _pengingat_scheduler():
    from datetime import datetime, timezone

    from services import pengingat
    await asyncio.sleep(60)
    while True:
        try:
            for kunci, teks in pengingat.jatuh_tempo(datetime.now(timezone.utc)):
                if await warta("Pengingat", teks):
                    pengingat.tandai(kunci)
        except Exception as e:  # noqa: BLE001
            logger.warning("Pengingat gagal: %s", e)
        await asyncio.sleep(600)


async def _broadcast_reminder_scheduler():
    await asyncio.sleep(90)
    await _run_broadcast_reminder()
    while True:
        await asyncio.sleep(3600)
        await _run_broadcast_reminder()


async def _run_opportunity_briefing():
    from config.database import AsyncSessionLocal
    from services.opportunity_engine import run_opportunity_briefing
    try:
        async with AsyncSessionLocal() as db:
            result = await run_opportunity_briefing(db)
        if result.get("sent"):
            logger.info("Opportunity briefing sent: %s peluang", result.get("count"))
    except Exception as e:
        logger.error("Opportunity briefing scheduler error: %s", e)


async def _opportunity_briefing_scheduler():
    await asyncio.sleep(120)
    await _run_opportunity_briefing()
    while True:
        await asyncio.sleep(3600)
        await _run_opportunity_briefing()


async def _run_audit_mingguan():
    from config.database import AsyncSessionLocal
    from services.audit_mingguan import run_weekly_audit_if_due
    try:
        async with AsyncSessionLocal() as db:
            result = await run_weekly_audit_if_due(db)
        if result.get("sent"):
            ringkas = result.get("ringkas") or {}
            logger.info(
                "Weekly audit sent: peringatan=%s ok=%s",
                ringkas.get("peringatan"),
                ringkas.get("ok"),
            )
    except Exception as e:
        logger.error("Weekly audit scheduler error: %s", e)


async def _audit_mingguan_scheduler():
    await asyncio.sleep(150)
    await _run_audit_mingguan()
    while True:
        await asyncio.sleep(3600)
        await _run_audit_mingguan()


async def _hasil_aksi_scheduler():
    """Weekly (Monday >= 09 WIB) Telegram digest of action outcomes. Checks every 6 h; the sent-week marker
    lives in push_state so a redeploy does not resend."""
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    from sqlalchemy import text as _t
    from config.database import AsyncSessionLocal
    await asyncio.sleep(900)
    while True:
        try:
            wib = _dt.now(_tz.utc) + _td(hours=7)
            minggu = wib.strftime("%G-W%V")
            if wib.weekday() == 0 and wib.hour >= 9:
                async with AsyncSessionLocal() as db:
                    terkirim = (await db.execute(_t(
                        "select nilai from push_state where kunci = 'hasil_aksi_minggu'"))).scalar()
                    if terkirim != minggu:
                        from services.hasil_aksi import muat, teks_mingguan
                        from services.warta import kabar
                        teks = teks_mingguan(await muat(db, segar=True))
                        if teks:
                            await kabar("Hasil aksi minggu ini", teks, url="/insight?tab=peluang&lihat=hasil")
                        await db.execute(_t(
                            "INSERT INTO push_state (kunci, nilai, diubah_at) VALUES ('hasil_aksi_minggu', :v, now()) "
                            "ON CONFLICT (kunci) DO UPDATE SET nilai = EXCLUDED.nilai, diubah_at = now()"), {"v": minggu})
                        await db.commit()
        except Exception as e:
            logger.warning("Hasil aksi mingguan gagal: %s", e)
        await asyncio.sleep(6 * 3600)


async def _agenda_harian_scheduler():
    """Daily agenda (push + Telegram) and picked proposals at >= 08 WIB. Checks hourly; the sent-date marker is in
    memory first (no DB touch between sends) and in push_state so a redeploy does not resend."""
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    from sqlalchemy import text as _t
    from config.database import AsyncSessionLocal
    from services import agenda_harian
    terkirim = None
    await asyncio.sleep(1200)
    while True:
        try:
            wib = _dt.now(_tz.utc) + _td(hours=7)
            hari = wib.date().isoformat()
            if wib.hour >= agenda_harian.JAM_KIRIM_WIB and terkirim != hari:
                async with AsyncSessionLocal() as db:
                    terkirim = (await db.execute(_t(
                        "select nilai from push_state where kunci = 'agenda_harian'"))).scalar()
                    if terkirim != hari:
                        await db.execute(_t(
                            "INSERT INTO push_state (kunci, nilai, diubah_at) VALUES ('agenda_harian', :v, now()) "
                            "ON CONFLICT (kunci) DO UPDATE SET nilai = EXCLUDED.nilai, diubah_at = now()"), {"v": hari})
                        await db.commit()   # marked first: a crash mid-send must not resend proposals
                        terkirim = hari
                        from api.telegram_webhook import kirim_usulan
                        from services.warta import kabar
                        isi = await agenda_harian.susun(db, buat=True)
                        teks = agenda_harian.teks(isi)
                        if teks:
                            await kabar("Agenda hari ini", teks, url="/insight?tab=peluang&lihat=agenda")
                        for u in isi["dibuat"]:
                            await kirim_usulan(db, u["id"], u)
        except Exception as e:
            logger.warning("Agenda harian gagal: %s", e)
        await asyncio.sleep(3600)


async def _kreator_kandidat_scheduler():
    """Kumpulkan kandidat kreator affiliate: satu halaman tiap ±4 menit, satu putaran per minggu.
    Pelan karena batas laju pencarian kreator TikTok; di luar putaran tidak menyentuh DB."""
    from config.database import AsyncSessionLocal
    from services import kreator_kandidat as kk
    await asyncio.sleep(600)
    while True:
        jeda = kk.JEDA_HALAMAN_DETIK
        try:
            async with AsyncSessionLocal() as db:
                # Proven sellers' invite IDs first: one lookup per tick shares the search rate limit.
                id_terbukti = await kk.cari_id_terbukti(db)
                if id_terbukti is not None:
                    jeda = kk.JEDA_DIBATASI_DETIK if id_terbukti["status"] == "dibatasi" else kk.JEDA_HALAMAN_DETIK
                elif await kk.perlu_putaran(db):
                    hasil = await kk.satu_halaman(db)
                    if hasil["status"] == "dibatasi":
                        jeda = kk.JEDA_DIBATASI_DETIK
                    elif hasil["status"] != "sukses" or hasil.get("putaran_selesai"):
                        jeda = 6 * 3600
                else:
                    jeda = 6 * 3600
        except Exception as e:
            logger.warning("Kandidat kreator gagal: %s", e)
            jeda = 3600
        await asyncio.sleep(jeda)


async def _supabase_kuota_scheduler():
    """Hourly: egress sample + database size vs the Supabase Free quotas; Telegram once a day when near."""
    from config.database import AsyncSessionLocal
    from services.supabase_usage import periksa
    await asyncio.sleep(300)
    while True:
        try:
            async with AsyncSessionLocal() as db:
                r = await periksa(db)
            logger.info("Supabase: DB %s MB, egress %s", r["db_mb"], r["egress"])
        except Exception as e:
            logger.warning("Pemantau kuota Supabase gagal: %s", str(e)[:200])
        await asyncio.sleep(3600)


async def _iklan_otomatis_scheduler():
    """Sekali sehari: nilai iklan produk Shopee → rencana ke Telegram; menjeda
    kampanye rugi hanya bila IKLAN_OTOMATIS_AKTIF. Jeda 24 jam — tidak
    membangunkan database di antaranya."""
    from config.database import AsyncSessionLocal
    from services.iklan_otomatis import jalankan
    from services.jadwal_harian import berkala

    async def kerja():
        async with AsyncSessionLocal() as db:
            await jalankan(db)
    await asyncio.sleep(900)
    await berkala("iklan_otomatis", 24, kerja)


async def _pantau_harga_scheduler():
    """Sekali sehari: bandingkan harga Lazada vs TikTok, kabari Telegram bila ada temuan baru.
    HANYA membaca — tidak menulis ke toko. Jeda 24 jam: tidak membangunkan database di antaranya."""
    from config.database import AsyncSessionLocal
    from services.harga_pantau import jalankan
    from services.jadwal_harian import berkala

    async def kerja():
        if settings.PANTAU_HARGA_AKTIF and not settings.is_staging:
            async with AsyncSessionLocal() as db:
                await jalankan(db)
    await asyncio.sleep(1500)
    await berkala("pantau_harga", 24, kerja)


async def _harga_tangga_scheduler():
    from config.database import AsyncSessionLocal
    from services.harga_tangga import jalankan
    from services.jadwal_harian import berkala

    async def kerja():
        if not settings.is_staging and settings.HARGA_TANGGA_PRODUK.strip():
            async with AsyncSessionLocal() as db:
                await jalankan(db)
    await asyncio.sleep(2100)
    await berkala("harga_tangga", 24, kerja)


async def _retur_sync_scheduler():
    """Sekali sehari: tarik retur TikTok dan Shopee 30 hari terakhir dari SEMUA toko terhubung
    (RETUR_SYNC_AKTIF). Dulu hanya toko pertama (`ids[0]`), sehingga retur toko lain tidak pernah
    tertarik dan Bukti Retur berhenti di 4 Okt. Ringkasan jumlah dikirim ke Telegram, termasuk nol,
    supaya penarikan yang diam-diam kosong terlihat."""
    from datetime import datetime, timezone

    from config.database import AsyncSessionLocal
    from services import pesanan_masuk
    from services.jadwal_harian import berkala

    async def kerja():
        if settings.RETUR_SYNC_AKTIF and not settings.is_staging:
            hasil, gagal = {}, []
            from services.lazada_sync import get_connected_shop_ids as _ids_lazada
            from services.return_sync import sync_retur_lazada, sync_retur_shopee, sync_retur_tiktok
            from services.shopee_sync import get_connected_shop_ids as _ids_shopee
            from services.tiktok_sync import get_connected_shop_ids as _ids_tiktok
            for mp, ambil_ids, tarik in (("tiktok", _ids_tiktok, sync_retur_tiktok),
                                         ("shopee", _ids_shopee, sync_retur_shopee),
                                         ("lazada", _ids_lazada, sync_retur_lazada)):
                try:
                    async with AsyncSessionLocal() as db:
                        ids = await ambil_ids(db)
                except Exception as e:
                    logger.warning("Sync retur %s: daftar toko gagal: %s", mp, e)
                    gagal.append(mp)
                    continue
                for sid in ids:
                    try:
                        async with AsyncSessionLocal() as db:
                            r = await tarik(db, sid, hari=30)
                        hasil[f"{mp}:{str(sid)[:6]}"] = int(r.get("disimpan") or 0)
                    except Exception as e:
                        logger.warning("Sync retur %s %s gagal: %s", mp, str(sid)[:6], e)
                        gagal.append(f"{mp}:{str(sid)[:6]}")
            pesanan_masuk.STATUS["retur_otomatis"] = {
                "terakhir": datetime.now(timezone.utc).isoformat(), "disimpan": hasil, "gagal": gagal}
            try:
                from services.telegram_notify import send_telegram_message
                ringkas = ", ".join(f"{k} {v}" for k, v in hasil.items()) or "tidak ada toko"
                teks = f"Retur otomatis 30 hari: {ringkas}" + (f". GAGAL: {', '.join(gagal)}" if gagal else "")
                if gagal:
                    from services.teks_id import mp as _mp
                    toko = ", ".join(_mp(g.split(":")[0]) + (f" (toko {g.split(':')[1]}…)" if ":" in g else "")
                                     for g in gagal)
                    await warta("Tarik retur gagal",
                                f"Data retur gagal ditarik untuk {toko}. Selama masih gagal, Bukti Retur toko itu "
                                "tidak bertambah. Cek koneksi dan izin aplikasinya di menu Koneksi API.",
                                url="/connections")
                else:
                    await send_telegram_message(teks, parse_mode="")
            except Exception:
                pass
    await asyncio.sleep(2700)
    await berkala("retur", 24, kerja)


async def _undangan_kreator_scheduler():
    """Sekali sehari: kirim undangan ke kreator teratas rencana (maks
    UNDANGAN_PER_HARI) HANYA bila AFILIASI_UNDANG_OTOMATIS. Hasil ke Telegram."""
    from config.database import AsyncSessionLocal
    from services.jadwal_harian import berkala

    async def kerja():
        if settings.AFILIASI_UNDANG_OTOMATIS and not settings.is_staging:
            try:
                from api.tiktok_sync import affiliate_undangan_rencana
                from services.kreator_undangan import kirim, sisa_kuota_hari_ini
                from services.telegram_notify import send_telegram_message
                async with AsyncSessionLocal() as db:
                    sisa = await sisa_kuota_hari_ini(db)
                    r = (await kirim(db, await affiliate_undangan_rencana(db=db), sisa)
                         if sisa > 0 else {"status": "tidak_ada"})
                if r.get("status") != "tidak_ada":
                    await send_telegram_message(
                        f"Undangan kreator TikTok: {r['status']}, {len(r.get('kreator') or [])} kreator, "
                        f"{len(r.get('produk') or [])} produk" + (f". Galat: {r['galat']}" if r.get("galat") else ""),
                        parse_mode="")
            except Exception as e:
                logger.warning("Undangan kreator otomatis gagal: %s", e)
    await asyncio.sleep(1800)
    await berkala("undangan_tiktok", 24, kerja)


async def _pantau_api_scheduler():
    """Weekly diff of the three marketplaces' official API lists; email only when something changed."""
    from config.database import AsyncSessionLocal
    from services.jadwal_harian import berkala

    async def kerja():
        if settings.is_staging:
            return
        from services.pantau_api import periksa
        async with AsyncSessionLocal() as db:
            r = await periksa(db)
        logger.info("Pantau API: terkirim=%s galat=%s", r["terkirim"], list(r["galat"]))
    await asyncio.sleep(3300)
    await berkala("pantau_api", 24 * 7, kerja)


async def _undangan_shopee_scheduler():
    from config.database import AsyncSessionLocal
    await asyncio.sleep(2400)
    while True:
        if settings.SHOPEE_UNDANG_OTOMATIS and not settings.is_staging:
            try:
                from services.shopee_undangan import kabari_gagal, kirim_harian
                from services.telegram_notify import send_telegram_message
                async with AsyncSessionLocal() as db:
                    r = await kirim_harian(db)
                    if r.get("status") == "gagal":
                        await kabari_gagal(db, r)
                if r.get("status") not in ("sudah_hari_ini", "sudah_dicoba", "tidak_ada"):
                    await send_telegram_message(
                        f"Undangan kreator Shopee: {r.get('status')}, {len(r.get('kreator') or [])} kreator, "
                        f"{len(r.get('produk') or [])} produk, dibaca ulang cocok: {r.get('cocok')}"
                        + (f". Galat: {r['galat']}" if r.get("galat") else "")
                        + (f". {r['pesan']}" if r.get("pesan") else ""), parse_mode="")
            except Exception as e:
                logger.warning("Undangan kreator Shopee gagal: %s", e)
        await asyncio.sleep(3 * 3600)


_last_flash_target = None


async def _run_shopee_flash_auto():
    if not settings.SHOPEE_FLASH_AUTO:
        return
    global _last_flash_target
    from datetime import datetime, timezone, timedelta
    from config.database import AsyncSessionLocal
    from services.shopee_promo import build_flash_sale_day
    from services.shopee_sync import get_connected_shop_ids

    now = datetime.now(timezone(timedelta(hours=7)))
    if now.hour < settings.SHOPEE_FLASH_AUTO_HOUR:
        return
    target = (now + timedelta(days=1)).date()
    # Dedup HARUS sebelum build — build langsung membuat sesi, jadi cek setelahnya
    # percuma (dulu: sesi baru tiap 2 jam → numpuk sesi kosong).
    if _last_flash_target == target:
        return
    try:
        async with AsyncSessionLocal() as db:
            shop_ids = await get_connected_shop_ids(db)
            if not shop_ids:
                return
            res = await build_flash_sale_day(
                db, shop_ids[0], per_slot=settings.SHOPEE_FLASH_AUTO_TOPN,
                day_offset=1, max_slots=settings.SHOPEE_FLASH_AUTO_SLOTS)
            if res.get("status") == "ok":
                _last_flash_target = target
                logger.info("Auto flash Shopee utk %s: %d sesi, pool=%s, event=%s",
                            target, res.get("sesi_dibuat"), res.get("pool"),
                            res.get("event") or "-")
            else:
                logger.warning("Auto flash Shopee tidak dibuat: %s", res.get("error"))
    except Exception as e:
        logger.error("Auto flash sale Shopee error: %s", e)


async def _run_shopee_voucher_auto():
    if not settings.SHOPEE_VOUCHER_AUTO:
        return
    from config.database import AsyncSessionLocal
    from services.shopee_promo import ensure_auto_voucher
    from services.shopee_sync import get_connected_shop_ids
    try:
        async with AsyncSessionLocal() as db:
            shop_ids = await get_connected_shop_ids(db)
            if shop_ids:
                res = await ensure_auto_voucher(db, shop_ids[0])
                if res.get("status") == "created":
                    logger.info("Auto voucher Shopee dibuat: %s", res.get("code"))
    except Exception as e:
        logger.error("Auto voucher Shopee error: %s", e)


_last_tiktok_flash_date = None


_FLASH_TERKUNCI_DIKABARI: list[frozenset] = [frozenset()]


async def _warta_flash_terkunci(db, product_ids: list[str], tanggal) -> None:
    """Only when the locked set changes: the same SmartAuto lock every day is a decision, not news."""
    from sqlalchemy import text
    ids = frozenset(str(p) for p in product_ids)
    if ids == _FLASH_TERKUNCI_DIKABARI[0]:
        return
    try:
        nama = {
            str(r[0]): r[1] for r in (await db.execute(text(
                "select distinct tiktok_product_id::text, product_name "
                "from tiktok_stock_snapshot where tiktok_product_id::text = any(:ids)"
            ), {"ids": sorted(ids)})).all()
        }
        from services.teks_id import tanggal as _tgl
        baris = "\n".join("• " + (nama.get(p) or p)[:45] for p in sorted(ids))
        if await warta(
            f"{len(ids)} produk tidak masuk flash sale",
            f"{len(ids)} produk tidak bisa masuk flash sale TikTok tanggal {_tgl(tanggal, tahun=False)}:\n{baris}\n\n"
            "Produk ini sedang terkunci oleh promosi otomatis TikTok (SmartAuto). Promosi itu tidak terlihat "
            "lewat API, jadi tidak bisa disaring lebih dulu. Kalau flash sale sendiri lebih penting, "
            "matikan promosi otomatisnya di Seller Center.",
            url="/promosi",
        ):
            _FLASH_TERKUNCI_DIKABARI[0] = ids
    except Exception as e:
        logger.warning("Warta flash terkunci gagal: %s", e)


async def _run_tiktok_flash_auto():
    if not settings.TIKTOK_FLASH_AUTO:
        return
    global _last_tiktok_flash_date
    from datetime import datetime, timezone, timedelta
    WIB = timezone(timedelta(hours=7))
    now = datetime.now(WIB)
    if now.hour < settings.TIKTOK_FLASH_AUTO_HOUR:
        return
    besok = now + timedelta(days=1)
    if _last_tiktok_flash_date == besok.date():
        return

    start_dt = besok.replace(hour=settings.TIKTOK_FLASH_START_HOUR, minute=0, second=0, microsecond=0)
    end_dt = besok.replace(hour=settings.TIKTOK_FLASH_END_HOUR, minute=59, second=0, microsecond=0)
    begin_dt = max(start_dt, now + timedelta(hours=1))
    if begin_dt >= end_dt:
        return

    from config.database import AsyncSessionLocal
    from services.tiktok_sync import get_connected_shop_ids
    from services.tiktok_flash import build_tiktok_flash_sale
    try:
        async with AsyncSessionLocal() as db:
            shops = await get_connected_shop_ids(db)
            if not shops:
                return
            res = await build_tiktok_flash_sale(
                db, shops[0], int(begin_dt.timestamp()), int(end_dt.timestamp()),
                top_n=settings.TIKTOK_FLASH_TOPN)
            if res.get("status") in ("ok", "skip"):   # skip = sudah ada, jangan retry
                _last_tiktok_flash_date = besok.date()
                terkunci = res.get("terkunci") or []
                logger.info("Auto flash TikTok %s utk %s: %s (%s produk/%s SKU, landed=%s, terkunci=%s) %s-%s WIB event=%s",
                            res.get("status"), besok.date(), res.get("name"),
                            res.get("products"), res.get("skus"),
                            res.get("landed"), len(terkunci), begin_dt.strftime("%H:%M"),
                            end_dt.strftime("%H:%M"), res.get("event") or "-")
                # TikTok menjalankan promosinya sendiri (SmartAuto) yang mengunci
                # produk dan menyingkirkannya dari flash sale kita tanpa suara —
                # 6 Okt 2026 tinggal 15 produk dari 26. Tak terlihat di Seller
                # Center maupun Open API, jadi satu-satunya cara tahu adalah
                # memberitahukannya di sini.
                if terkunci:
                    await _warta_flash_terkunci(db, terkunci, besok.date())
            else:
                logger.warning("Auto flash sale TikTok gagal: %s", res.get("error"))
    except Exception as e:
        logger.error("Auto flash sale TikTok error: %s", e)


async def _run_shopee_boost_auto():
    """Isi 5 slot boost Shopee. Boost gratis, bertahan 4 jam, dan selama ini
    tidak pernah dipakai sama sekali — 30 slot/hari terbuang."""
    if not settings.SHOPEE_BOOST_AUTO:
        return
    from config.database import AsyncSessionLocal
    from services.shopee_boost import jalankan_boost
    from services.shopee_sync import get_connected_shop_ids
    try:
        async with AsyncSessionLocal() as db:
            shops = await get_connected_shop_ids(db)
        for shop_id in shops:
            async with AsyncSessionLocal() as db:
                r = await jalankan_boost(db, shop_id)
            logger.info("Shopee boost: shop=%s %s diboost=%s",
                        shop_id, r.get("status"), r.get("diboost", 0))
    except Exception as e:
        logger.warning("Shopee boost auto gagal: %s", e)


async def _run_flash_health():
    from config.database import AsyncSessionLocal
    from services.flash_health import periksa_flash
    try:
        async with AsyncSessionLocal() as db:
            r = await periksa_flash(db)
        if not r.get("ok"):
            logger.warning("Flash sale kosong hari ini: %s",
                           [h["marketplace"] for h in r.get("hasil", []) if h["berisi"] == 0])
    except Exception as e:
        logger.warning("Periksa kesehatan flash sale gagal: %s", e)


async def _shopee_flash_scheduler():
    await asyncio.sleep(150)
    await _run_shopee_flash_auto()
    await _run_shopee_voucher_auto()
    await _run_shopee_boost_auto()
    await _run_tiktok_flash_auto()
    await _run_flash_health()
    while True:
        await asyncio.sleep(2 * 3600)
        await _run_shopee_flash_auto()
        await _run_shopee_voucher_auto()
        await _run_shopee_boost_auto()
        await _run_tiktok_flash_auto()
        await _run_flash_health()


async def _token_refresh_scheduler():
    """Background task refresh token tiap TOKEN_REFRESH_INTERVAL_HOURS jam (usually done inside the order-sync
    window, see _tumpang; this loop only covers a sync interval longer than an hour)."""
    await asyncio.sleep(30)
    await _jalan_bila_jatuh_tempo("token", TOKEN_REFRESH_INTERVAL_HOURS * 3600, _run_token_refresh)
    while True:
        await asyncio.sleep(TOKEN_REFRESH_INTERVAL_HOURS * 3600)
        await _jalan_bila_jatuh_tempo("token", TOKEN_REFRESH_INTERVAL_HOURS * 3600, _run_token_refresh)


async def _periksa_migrasi():
    """Migrasi tertunda = kode baru merujuk kolom/tabel yang belum ada; gejalanya
    error yang membingungkan di halaman acak (bahkan login gagal). Dideteksi
    di sini supaya penyebabnya terlihat jelas sejak backend menyala."""
    from config.database import engine
    from db.migrate import terapkan, tertunda

    try:
        if settings.MIGRASI_OTOMATIS:
            hasil = await terapkan(engine, log=logger.info)
            if hasil:
                logger.info("Migrasi diterapkan otomatis: %s", ", ".join(hasil))
            return
        sisa = await tertunda(engine)
    except Exception as e:
        logger.error("Migrasi GAGAL: %s", e)
        await warta("Migrasi database gagal",
                    f"Migrasi database gagal saat server menyala:\n{str(e)[:400]}\n\n"
                    "Fitur yang memakai migrasi ini akan error sampai diperbaiki. Minta Claude memeriksanya.")
        return
    if sisa:
        logger.error("Migrasi BELUM diterapkan: %s", ", ".join(sisa))
        await warta("Migrasi database tertunda",
                    "Ada migrasi database yang belum dijalankan:\n" + "\n".join(sisa)
                    + "\n\nIsi MIGRASI_OTOMATIS=true di Railway lalu deploy ulang, atau minta Claude menjalankannya.")


async def _tutup_sync_yatim():
    """Sinkron yang tercatat `running` lebih dari 1 jam tidak mungkin masih jalan:
    prosesnya mati (deploy/restart) sebelum sempat menulis hasil. Dibiarkan,
    log riwayat menampilkan sinkron "berjalan" selamanya."""
    from datetime import datetime, timezone
    from sqlalchemy import update
    from config.database import AsyncSessionLocal
    from models.models import ApiSyncLog
    try:
        async with AsyncSessionLocal() as db:
            r = await db.execute(
                update(ApiSyncLog)
                # Dipanggil sebelum scheduler mana pun jalan: semua yang masih
                # 'running' milik proses lama yang sudah mati.
                .where(ApiSyncLog.status == "running")
                .values(status="terputus", finished_at=datetime.now(timezone.utc),
                        error_message="Proses berhenti sebelum selesai (restart/deploy); ditutup otomatis.")
            )
            await db.commit()
        if r.rowcount:
            logger.info("Sinkron yatim ditutup: %d baris", r.rowcount)
    except Exception as e:
        logger.error("Tutup sinkron yatim gagal: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Sebelum apa pun (termasuk staging): skema harus cocok dengan kode.
    await _periksa_migrasi()
    if settings.is_staging:
        # Semua scheduler menyentuh toko sungguhan lewat token di DB salinan:
        # refresh token memutar refresh_token (token prod ikut mati), flash
        # sale & voucher otomatis dibuat dobel, Telegram mengirim peringatan
        # ganda. Staging hanya melayani request yang dipicu manusia.
        logger.warning("APP_ENV=staging — SEMUA scheduler dimatikan, "
                       "penulisan ke marketplace ditolak.")
        yield
        return
    await _tutup_sync_yatim()
    from services import siklus_stok
    siklus_stok.pasang(_sinkron_pesanan_lalu_stok)
    sync_task      = asyncio.create_task(_auto_sync_scheduler())
    refresh_task   = asyncio.create_task(_token_refresh_scheduler())
    telegram_task  = asyncio.create_task(_telegram_notify_scheduler())
    inventory_task = asyncio.create_task(_inventory_refresh_scheduler())
    promo_task     = asyncio.create_task(_promo_sync_scheduler())
    broadcast_task = asyncio.create_task(_broadcast_reminder_scheduler())
    opportunity_task = asyncio.create_task(_opportunity_briefing_scheduler())
    audit_mingguan_task = asyncio.create_task(_audit_mingguan_scheduler())
    flash_task     = asyncio.create_task(_shopee_flash_scheduler())
    catalog_task   = asyncio.create_task(_catalog_sync_scheduler())
    expense_task   = asyncio.create_task(_expense_recurring_scheduler())
    prediksi_task  = asyncio.create_task(_prediksi_scheduler())
    masuk_task     = asyncio.create_task(_pesanan_masuk_scheduler())
    kuota_task     = asyncio.create_task(_supabase_kuota_scheduler())
    kreator_task   = asyncio.create_task(_kreator_kandidat_scheduler())
    iklan_task     = asyncio.create_task(_iklan_otomatis_scheduler())
    harga_task     = asyncio.create_task(_pantau_harga_scheduler())
    tangga_task    = asyncio.create_task(_harga_tangga_scheduler())
    undangan_task  = asyncio.create_task(_undangan_kreator_scheduler())
    undangan_shopee_task = asyncio.create_task(_undangan_shopee_scheduler())
    pantau_api_task = asyncio.create_task(_pantau_api_scheduler())
    retur_task     = asyncio.create_task(_retur_sync_scheduler())
    pengingat_task = asyncio.create_task(_pengingat_scheduler())
    hasil_aksi_task = asyncio.create_task(_hasil_aksi_scheduler())
    agenda_task = asyncio.create_task(_agenda_harian_scheduler())
    logger.info(
        "Schedulers started: auto_sync=%dm, token_refresh=%dh, telegram_check=3h, inventory=%dh, promo=%dh",
        _jeda_sync_pesanan_menit(), TOKEN_REFRESH_INTERVAL_HOURS,
        INVENTORY_REFRESH_INTERVAL_HOURS, PROMO_REFRESH_INTERVAL_HOURS,
    )
    if settings.STOK_KIRIM_AKTIF:
        logger.warning("PENGIRIMAN STOK KE MARKETPLACE AKTIF (cermin otomatis: %s)",
                       "ya" if settings.STOK_CERMIN_OTOMATIS else "tidak")
    yield
    for t in (sync_task, refresh_task, telegram_task, inventory_task, promo_task, broadcast_task, opportunity_task, audit_mingguan_task, flash_task, catalog_task, expense_task, prediksi_task, masuk_task, kuota_task, kreator_task, iklan_task, undangan_task, undangan_shopee_task, pantau_api_task, harga_task, tangga_task, retur_task, pengingat_task, hasil_aksi_task, agenda_task):
        t.cancel()
    for t in (sync_task, refresh_task, telegram_task, inventory_task, promo_task, broadcast_task, opportunity_task, audit_mingguan_task, flash_task, catalog_task, expense_task, prediksi_task, masuk_task, kuota_task, kreator_task, iklan_task, undangan_task, undangan_shopee_task, pantau_api_task, harga_task, tangga_task, retur_task, pengingat_task, hasil_aksi_task, agenda_task):
        try:
            await t
        except asyncio.CancelledError:
            pass


app = FastAPI(title=f"{profil.NAMA_TOKO} Sales Analytics API", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    request_id = str(uuid.uuid4())[:8]
    start = time.perf_counter()

    logger.info(
        "-> %s %s  [req=%s]",
        request.method,
        request.url.path,
        request_id,
    )

    try:
        response = await call_next(request)
    except Exception as exc:
        elapsed = (time.perf_counter() - start) * 1000
        logger.error(
            "UNHANDLED %s %s  [req=%s]  %.1fms  %s",
            request.method,
            request.url.path,
            request_id,
            elapsed,
            exc,
            exc_info=True,
        )
        raise

    elapsed = (time.perf_counter() - start) * 1000
    level = logger.warning if response.status_code >= 400 else logger.info
    level(
        "<- %s %s  [req=%s]  %.1fms  status=%d",
        request.method,
        request.url.path,
        request_id,
        elapsed,
        response.status_code,
    )

    return response


app.include_router(auth_router.router)

# OAuth initiate + callback — public (browser popup, tidak ada JWT)
# Katalog produk website: TANPA auth, dipanggil pengunjung anonim.
# Isinya dijaga hanya data pajangan — tidak ada HPP, laba, atau settlement.
app.include_router(catalog.router)
_tutup_di_staging = [Depends(tolak_oauth_di_staging)]
app.include_router(tiktok_oauth_public, dependencies=_tutup_di_staging)
app.include_router(shopee_oauth_public, dependencies=_tutup_di_staging)
app.include_router(shopee_ams_oauth_public, dependencies=_tutup_di_staging)
app.include_router(lazada_oauth_public, dependencies=_tutup_di_staging)
# Publik dengan sengaja: Lazada menarik gambar panduan ukuran lewat URL dan
# tidak bisa membawa token. Isinya ukuran produk yang memang sudah tertulis
# di deskripsi toko dan terlihat semua pembeli.
app.include_router(panduan_ukuran_public)

_any_user   = [Depends(get_current_user)]
_staff_up   = [Depends(require_role("superadmin", "staff"))]
_superadmin = [Depends(require_role("superadmin"))]

app.include_router(report.router,        dependencies=_any_user)
app.include_router(report_promo.router,  dependencies=_any_user)
app.include_router(harga_berlaku.router, dependencies=_any_user)
app.include_router(report_insight.router, dependencies=_any_user)
app.include_router(report_profit.router, dependencies=_any_user)
app.include_router(push_api.router,      dependencies=_any_user)
app.include_router(stok_sinkron.router,  dependencies=_any_user)
app.include_router(stok_gudang.router,   dependencies=_any_user)
app.include_router(asisten_api.router,    dependencies=_staff_up)
app.include_router(stok_mati.router,     dependencies=_any_user)
app.include_router(hasil_promo.router,   dependencies=_any_user)
app.include_router(arus_kas.router,      dependencies=_any_user)
app.include_router(voucher_rekomendasi.router, dependencies=_any_user)
app.include_router(analysis.router,      dependencies=_any_user)
app.include_router(cod_risk.router,      dependencies=_any_user)
app.include_router(pipeline_runs.router, dependencies=_any_user)

# Fake orders — staff+ (viewer tidak boleh lihat)
app.include_router(fake_orders.router,   dependencies=_staff_up)

# Daftar pesanan memuat nama & kota penerima — staff+
app.include_router(report_pesanan.router, dependencies=_staff_up)
app.include_router(listing_bermasalah.router, dependencies=_staff_up)
app.include_router(rincian_uang.router, dependencies=_staff_up)

# Expenses — endpoint GET bisa semua, PUT/POST/DELETE perlu staff+
# → proteksi minimal di sini; endpoint write akan tambah require_role sendiri
app.include_router(expenses.router,      dependencies=_any_user)

app.include_router(promotions_router.router, dependencies=_any_user)
app.include_router(kemampuan_api.router, dependencies=_any_user)
app.include_router(sistem_database_api.router, dependencies=_any_user)

app.include_router(master.router,        dependencies=_staff_up)

app.include_router(upload.router,        dependencies=_staff_up)
app.include_router(pipeline.router,      dependencies=_staff_up)

# Router yang MENULIS ke marketplace (atau memutar token) ditolak di staging
# untuk semua request non-GET — lihat deps/staging.py.
_jaga_staging = [Depends(tolak_tulis_marketplace_di_staging)]

app.include_router(tiktok_oauth.router,  dependencies=_superadmin + _jaga_staging)
app.include_router(tiktok_sync.router,   dependencies=_superadmin)
app.include_router(tiktok_sync.router_stok, dependencies=_staff_up)
# Cetak resi: pekerjaan harian staf gudang, bukan superadmin.
app.include_router(tiktok_sync.router_resi, dependencies=_staff_up)
app.include_router(resi_api.router, dependencies=_staff_up + _jaga_staging)
app.include_router(tiktok_write.router,  dependencies=_staff_up + _jaga_staging)

app.include_router(shopee_oauth.router,  dependencies=_superadmin + _jaga_staging)
app.include_router(shopee_ams_oauth, dependencies=_superadmin + _jaga_staging)
app.include_router(shopee_sync.router,   dependencies=_superadmin)
app.include_router(shopee_sync.router_stok, dependencies=_staff_up)
app.include_router(lazada_oauth.router,  dependencies=_superadmin + _jaga_staging)
app.include_router(lazada_sync.router,   dependencies=_superadmin)
app.include_router(lazada_sync.router_stok, dependencies=_staff_up)
app.include_router(lazada_write.router,  dependencies=_superadmin + _jaga_staging)
app.include_router(shopee_write.router,  dependencies=_superadmin + _jaga_staging)
app.include_router(retur_aksi_api.router, dependencies=_superadmin + _jaga_staging)
from api import voucher_perpanjang as voucher_perpanjang_api  # noqa: E402
app.include_router(voucher_perpanjang_api.router, dependencies=_superadmin + _jaga_staging)

app.include_router(users_router.router,  dependencies=_superadmin)
app.include_router(audit_kapabilitas.router, dependencies=_superadmin)
app.include_router(telegram_webhook.router_admin, dependencies=_superadmin)
# Publik (Telegram yang memanggil): dijaga secret header + chat_id di dalam handler.
app.include_router(telegram_webhook.router_public, dependencies=_tutup_di_staging)
# Webhook pesanan TikTok/Shopee — publik, dijaga tanda tangan HMAC marketplace
app.include_router(webhook_marketplace.router_public, dependencies=_tutup_di_staging)


@app.get("/health")
def health():
    """Status + commit yang sedang berjalan.

    `commit` ada supaya "sudah ter-deploy belum?" bisa dijawab, bukan ditebak:
    selama rollout Railway proses LAMA tetap menjawab 200, jadi status saja
    tidak membuktikan apa pun. Railway mengisi RAILWAY_GIT_COMMIT_SHA sendiri.
    """
    return {
        "status": "ok",
        "commit": (os.getenv("RAILWAY_GIT_COMMIT_SHA") or "")[:7] or None,
    }


logger.info("%s Sales Analytics API started, auth enabled.", profil.NAMA_TOKO)
