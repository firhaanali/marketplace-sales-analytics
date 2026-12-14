from __future__ import annotations

import random
import re
import string
from datetime import datetime, timezone, timedelta

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import Promotion
from services.tiktok_client import TikTokClient

logger = get_logger(__name__)

# Tipe activity untuk "Seller flash sale" di Seller Center.
#
# JANGAN kembalikan ke FIXED_PRICE. Itu jenis promo lain — Seller Center
# menampilkannya sebagai "Diskon produk", dan karena satu produk hanya boleh
# ikut satu promo, memakainya mengunci produk sehingga tidak bisa dimasukkan
# ke flash sale asli.
ACTIVITY_TYPE_FLASH = "FLASHSALE"


def _parse_entries(synced_products: list) -> list[tuple[str | None, str, int]]:
    out = []
    for p in synced_products or []:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("tiktok_product_id") or "") or None
        prod_amt = (p.get("activity_price") or {}).get("amount")
        for s in (p.get("skus") or []):
            sid = str(s.get("tiktok_sku_id") or "")
            amt = (s.get("activity_price") or {}).get("amount") or prod_amt
            if sid and amt:
                out.append((pid, sid, int(float(amt))))
    return out


async def _build_products(db: AsyncSession, entries: list) -> list[dict]:
    from collections import defaultdict
    from models.models import TikTokStockSnapshot
    need = [sid for pid, sid, _ in entries if not pid]
    pid_by_sku = {}
    if need:
        rows = (await db.execute(
            select(TikTokStockSnapshot.tiktok_sku_id, TikTokStockSnapshot.tiktok_product_id)
            .where(TikTokStockSnapshot.tiktok_sku_id.in_(need))
        )).all()
        pid_by_sku = {str(r.tiktok_sku_id): str(r.tiktok_product_id) for r in rows if r.tiktok_product_id}
    grouped: dict[str, list] = defaultdict(list)
    for pid, sid, price in entries:
        pid = pid or pid_by_sku.get(sid)
        if pid:
            grouped[pid].append({"id": sid,
                                 "activity_price_amount": str(price),
                                 "quantity_limit": -1, "quantity_per_user": -1})
    return [{"id": pid, "skus": skus, "quantity_limit": -1, "quantity_per_user": -1}
            for pid, skus in grouped.items()]


def saring_lantai(products: list[dict], info: dict[str, tuple[str | None, float | None, str]],
                  lantai) -> tuple[list[dict], list[dict]]:
    keluar, dibuang = [], []
    for p in products:
        skus = []
        for s in p["skus"]:
            seller_sku, hpp, tier = info.get(str(s["id"]), (None, None, "mati"))
            harga = float(s["activity_price_amount"])
            batas = lantai(hpp, tier) if hpp else None
            if not hpp or (batas and harga < batas):
                dibuang.append({"sku_id": s["id"], "seller_sku": seller_sku, "harga": harga,
                                "lantai": round(batas) if batas else None,
                                "alasan": "HPP belum diisi" if not hpp else "di bawah lantai harga"})
                continue
            skus.append(s)
        if skus:
            keluar.append({**p, "skus": skus})
    return keluar, dibuang


async def _harga_jual_map(db: AsyncSession, hari: int = 180) -> dict[str, float]:
    """seller_sku → harga jual NYATA (omzet/qty) dari clean_sales.

    PENTING: `tiktok_stock_snapshot.price` adalah harga LISTING dasar yang bisa
    ~2x harga jual sebenarnya (toko listing tinggi lalu selalu jual lewat flash
    sale), jadi TIDAK boleh dipakai sbg dasar potongan — pernah bikin flash sale
    Rp332rb padahal harga jual aslinya Rp150rb.
    """
    from sqlalchemy import func
    from models.models import CleanSales
    sejak = (datetime.now(timezone.utc) - timedelta(days=hari)).strftime("%Y-%m")
    rows = (await db.execute(
        select(CleanSales.seller_sku,
               (func.sum(CleanSales.net_sales)
                / func.nullif(func.sum(CleanSales.quantity), 0)).label("unit"))
        .where(CleanSales.marketplace == "tiktok",
               CleanSales.is_fake_order == False,
               CleanSales.bulan >= sejak)
        .group_by(CleanSales.seller_sku)
    )).all()
    return {r.seller_sku: float(r.unit) for r in rows if r.seller_sku and r.unit}


async def _harga_diskon_map(db: AsyncSession) -> dict[str, float]:
    """tiktok_product_id → harga diskon yang SEDANG berjalan (harga jual kini).

    Ini dasar harga paling akurat: harga yang benar-benar dibayar pembeli hari
    ini. Sekaligus jadi BATAS ATAS — flash sale tak boleh lebih mahal dari harga
    normal yang sedang berlaku.
    """
    now = datetime.now(timezone.utc)
    proms = (await db.execute(
        select(Promotion).where(
            Promotion.marketplace == "tiktok",
            Promotion.tipe == "diskon",
            Promotion.is_active == True,  # noqa: E712
            Promotion.berakhir_at > now,
            Promotion.mulai_at <= now,
            Promotion.synced_products.isnot(None),
        )
    )).scalars().all()
    out: dict[str, float] = {}
    for p in proms:
        for it in (p.synced_products or []):
            if not isinstance(it, dict):
                continue
            pid = str(it.get("tiktok_product_id") or "")
            amt = (it.get("activity_price") or {}).get("amount")
            if pid and amt:
                v = float(amt)
                out[pid] = min(out.get(pid, v), v)
    return out


async def _harga_flash_terakhir(db: AsyncSession) -> tuple[dict[str, int], str | None]:
    """Harga per PRODUK di flash sale terbaru yang masih terbaca (bukan SmartAuto).

    Flash sale itu yang dirawat seller: harga yang ia atur di Seller Center harus
    terbawa ke flash sale berikutnya, bukan ditimpa hitungan otomatis. Produk
    level-PRODUK menyimpan harga di induk, level-VARIASI di tiap SKU (diambil
    yang termurah).
    """
    proms = (await db.execute(
        select(Promotion).where(
            Promotion.marketplace == "tiktok",
            Promotion.tipe == "flash_sale",
            Promotion.synced_products.isnot(None),
        ).order_by(desc(Promotion.mulai_at).nullslast()).limit(30)
    )).scalars().all()
    for prom in proms:
        if POLA_PROMO_SMART.search(prom.nama or ""):
            continue
        harga: dict[str, int] = {}
        for p in prom.synced_products or []:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("tiktok_product_id") or "")
            amts = [(p.get("activity_price") or {}).get("amount")] + [
                (x.get("activity_price") or {}).get("amount") for x in (p.get("skus") or [])]
            amts = [int(float(a)) for a in amts if a]
            if pid and amts:
                harga[pid] = min(amts)
        if harga:
            return harga, prom.nama
    return {}, None


async def _harga_flash_map(db: AsyncSession, limit: int = 40) -> dict[str, float]:
    proms = (await db.execute(
        select(Promotion).where(
            Promotion.marketplace == "tiktok",
            Promotion.tipe == "flash_sale",
            Promotion.synced_products.isnot(None),
        ).order_by(desc(Promotion.mulai_at).nullslast()).limit(limit)
    )).scalars().all()
    out: dict[str, float] = {}
    for p in proms:
        for prod in (p.synced_products or []):
            if not isinstance(prod, dict):
                continue
            harga_produk = (prod.get("activity_price") or {}).get("amount")
            for sku in (prod.get("skus") or []):
                sid = str(sku.get("tiktok_sku_id") or "")
                amt = (sku.get("activity_price") or {}).get("amount") or harga_produk
                if sid and amt:
                    out.setdefault(sid, float(amt))
    return out


async def _create_activity_with_products(client, meta: dict, products: list[dict]):
    # Produk yang terpaksa dikeluarkan karena bentrok promosi lain. Dikembalikan
    # ke pemanggil, bukan cuma dicatat di log: penyusutan diam-diam (26 produk
    # 5 Okt -> 15 produk 6 Okt, semuanya terkunci voucher SmartAuto) tidak
    # terlihat di mana pun sampai flash sale-nya dibuka manual.
    dikeluarkan: list[str] = []
    """Create activity LALU attach produk, TikTok butuh 2 langkah.

    `POST /promotion/202309/activities` HANYA menerima metadata (title, type,
    begin/end, product_level); field `products` di situ DIABAIKAN diam-diam →
    activity terbuat tapi 0 produk. Produk wajib dikirim lewat
    `PUT /promotion/202309/activities/{id}/products`.

    Return (activity_id, jumlah_produk_menempel, error|None).
    """
    body = {k: meta[k] for k in ("title", "activity_type", "begin_time", "end_time",
                                 "product_level") if k in meta}
    # TikTok MENAHAN nama activity walau sudah dinonaktifkan → create bisa kena
    # "Resource Already Exists". Coba lagi dgn sufiks unik, bukan menyerah.
    dasar = str(body.get("title") or "Flash Sale")
    resp = None
    for percobaan in range(5):
        try:
            resp = await client._post("/promotion/202309/activities", payload=body)
            break
        except Exception as e:
            msg = str(e)
            if "17029004" not in msg and "Already Exists" not in msg:
                raise
            # sufiks ACAK, bukan berurutan — nama berurutan cepat habis terbakar
            # karena TikTok menahan nama selamanya walau activity dinonaktifkan
            suf = "".join(random.choices(string.ascii_uppercase + string.digits, k=4))
            body["title"] = f"{dasar[:44]} {suf}"
    if resp is None:
        return None, 0, f"Nama activity selalu bentrok: {dasar}", dikeluarkan
    act = resp.get("activity") if isinstance(resp.get("activity"), dict) else {}
    activity_id = resp.get("activity_id") or resp.get("id") or act.get("id")
    if not activity_id:
        return None, 0, f"Activity tidak mengembalikan id: {str(resp)[:200]}", dikeluarkan

    # Kenapa menyimpan alasan gagal, bukan sekadar mencatat ke log: pada 11 Okt
    # 2026 build gagal "semua produk terkunci", `_buang` dipanggil, lalu
    # activity kosong `Flash Sale 12/10 22:00` TETAP berdiri sebagai UPCOMING.
    # Kegagalannya hanya masuk log server sehingga tak terlihat dari hasil
    # panggilan — pola gagal-diam-diam yang sama seperti bug tipe activity.
    gagal_buang: list[str] = []

    async def _buang(aid):
        try:
            await client._post(f"/promotion/202309/activities/{aid}/deactivate",
                               payload={"activity_ids": [str(aid)]})
            return True
        except Exception as e:
            logger.warning("Gagal menonaktifkan activity kosong %s: %s", aid, e)
            gagal_buang.append(f"{aid}: {str(e)[:160]}")
            return False

    # Tipe yang BENAR-BENAR dipakai TikTok, bukan yang kita minta.
    #
    # Endpoint ini punya rekam jejak mengabaikan field diam-diam: `products` di
    # POST diterima, dibalas sukses, lalu dibuang — itulah yang dulu membuat
    # SEMUA flash sale otomatis kosong tanpa ada yang tahu. Kalau `activity_type`
    # ikut diperlakukan begitu, kita akan kembali membuat "Diskon produk"
    # berjudul "Flash Sale" persis seperti bug yang baru saja diperbaiki —
    # dengan laporan sukses. Jadi hasilnya diperiksa, dan kalau tipenya meleset
    # activity-nya dibuang lalu dilaporkan GAGAL, bukan dibiarkan berdiri.
    diminta = str(body.get("activity_type") or "")
    jadi = str(act.get("activity_type") or resp.get("activity_type") or "")
    if diminta and jadi and jadi.upper() != diminta.upper():
        await _buang(activity_id)
        return None, 0, (
            f"TikTok membuat tipe '{jadi}' padahal diminta '{diminta}', "
            f"activity dibuang. Jangan pakai tipe ini sebelum ditelusuri."
        ), dikeluarkan

    # Produk bisa terkunci di "seller smart promotion plan" — objek yang TIDAK
    # terlihat lewat Open API (GET activity-nya balas Resource Not Found), jadi
    # mustahil disaring di muka. Untungnya error-nya MENYEBUT id produk yang
    # bentrok, jadi produk itu dikeluarkan lalu dicoba lagi. Tanpa ini satu
    # produk terkunci menggagalkan flash sale seharian penuh — persis yang
    # terjadi 3 Okt 2026.
    sisa = list(products)
    for _ in range(6):
        if not sisa:
            bersih = await _buang(activity_id)
            pesan = "Semua produk terkunci promosi lain"
            if not bersih:
                pesan += (f", activity kosong {activity_id} GAGAL dinonaktifkan "
                          f"dan masih berdiri di Seller Center ({'; '.join(gagal_buang)})")
            return activity_id, 0, pesan, dikeluarkan
        try:
            await client._put(f"/promotion/202309/activities/{activity_id}/products",
                              payload={"activity_id": str(activity_id), "products": sisa})
            break
        except Exception as e:
            msg = str(e)
            bentrok = set(re.findall(r'"(\d{10,})"\s*:', msg)) if "17003213" in msg else set()
            if not bentrok:
                await _buang(activity_id)
                return activity_id, 0, f"Gagal menambahkan produk: {msg[:250]}", dikeluarkan
            sebelum = len(sisa)
            sisa = [p for p in sisa if str(p.get("id")) not in bentrok]
            if len(sisa) == sebelum:
                await _buang(activity_id)
                return activity_id, 0, f"Produk bentrok tak dikenali: {msg[:200]}", dikeluarkan
            dikeluarkan.extend(bentrok)
            logger.info("Produk terkunci promosi lain, dikeluarkan: %s", sorted(bentrok))
    else:
        await _buang(activity_id)
        return activity_id, 0, "Terlalu banyak produk terkunci promosi lain", dikeluarkan

    landed = None
    try:
        det = await client._get(f"/promotion/202309/activities/{activity_id}")
        a = det.get("activity") if isinstance(det.get("activity"), dict) else det
        landed = len(a.get("products") or [])
    except Exception as e:
        logger.warning("Verifikasi activity TikTok gagal: %s", e)
    if landed == 0:
        await _buang(activity_id)
        return activity_id, 0, "Produk ditolak TikTok (activity kosong, sudah dinonaktifkan)", dikeluarkan
    return activity_id, landed, None, dikeluarkan


async def deactivate_activities(db: AsyncSession, shop_id: str, name_regex: str,
                                only_type: str | None = None,
                                termasuk_berjalan: bool = False) -> dict:
    import re
    from services.tiktok_client import TikTokClient
    pat = re.compile(name_regex)
    client = await TikTokClient.from_db(db, shop_id)
    removed, found, errors, dilewati = [], [], [], []
    async with client:
        async for promo in client.iter_promotions():
            title = getattr(promo, "title", "") or ""
            aid = getattr(promo, "external_id", None)
            status = (getattr(promo, "status", "") or "").upper()
            tipe = (getattr(promo, "promotion_type", "") or "").upper()
            # Saringan tipe. Sejak otomasi pindah ke FLASHSALE, promo lama
            # (FIXED_PRICE "Diskon produk") dan yang baru memakai pola nama
            # YANG SAMA. Membersihkan yang lama tanpa saringan ini ikut
            # mematikan flash sale yang baru dan benar.
            if only_type and tipe and tipe != only_type.upper():
                if pat.match(title):
                    dilewati.append(f"{title} ({tipe})")
                continue
            boleh = ("NOT_START", "UPCOMING") + (("ONGOING",) if termasuk_berjalan else ())
            if pat.match(title) and aid and status == "ONGOING" and not termasuk_berjalan:
                dilewati.append(f"{title} (ONGOING, sedang berjalan)")
            if pat.match(title) and aid and status in boleh:
                found.append(f"{title} ({status})")
                for path in (f"/promotion/202309/activities/{aid}/deactivate",
                             "/promotion/202309/activities/deactivate"):
                    try:
                        await client._post(path, payload={"activity_ids": [str(aid)]})
                        removed.append(title)
                        break
                    except Exception as e:
                        last = str(e)[:150]
                else:
                    errors.append(f"{title}: {last}")
    return {"found": found, "deactivated": removed, "errors": errors,
            "dilewati_beda_tipe": dilewati}


async def duplicate_last_flash_sale(db: AsyncSession, shop_id: str,
                                    begin_time: int, end_time: int,
                                    name: str | None = None,
                                    activity_type: str = ACTIVITY_TYPE_FLASH) -> dict:
    # Ambil beberapa flash sale terakhir, pakai yg PERTAMA menghasilkan produk valid
    # (struktur synced_products bervariasi + mulai_at sering seri antar row).
    proms = (await db.execute(
        select(Promotion).where(
            Promotion.marketplace == "tiktok",
            Promotion.tipe == "flash_sale",
            Promotion.synced_products.isnot(None),
        ).order_by(desc(Promotion.mulai_at).nullslast()).limit(15)
    )).scalars().all()
    if not proms:
        return {"status": "error", "error": "Tak ada flash sale sebelumnya untuk diduplikat"}

    prom = None
    products = []
    for cand in proms:
        entries = _parse_entries(cand.synced_products)
        p = await _build_products(db, entries)
        if p:
            prom, products = cand, p
            break
    if not products:
        return {"status": "error", "error": "Tak ada flash sale valid untuk diduplikat (produk/harga tak terbaca)"}

    # Harga lama disalin apa adanya dulu — HPP bisa sudah naik sejak itu (audit D3 R6).
    # Lantai sama dengan flash otomatis: per tier, HPP + biaya + laba minimum.
    from models.models import TikTokStockSnapshot
    from services.hpp_lookup import get_hpp_bulk
    from config.settings import settings
    from services.shopee_promo import floor_tier, tier_map
    sku_ids = [str(s["id"]) for p in products for s in p["skus"]]
    peta = {str(r.tiktok_sku_id): r.seller_sku for r in (await db.execute(
        select(TikTokStockSnapshot.tiktok_sku_id, TikTokStockSnapshot.seller_sku)
        .where(TikTokStockSnapshot.tiktok_sku_id.in_(sku_ids)))).all()}
    hari = datetime.now(timezone.utc).date()
    hpp_map = await get_hpp_bulk(db, [(s, hari) for s in peta.values() if s], marketplace="tiktok")
    tiers = await tier_map(db, "tiktok")
    info = {sid: (sku, hpp_map.get((sku, hari)) if sku else None, tiers.get(sku, "mati"))
            for sid, sku in peta.items()}
    products, dibuang = saring_lantai(
        products, info, lambda hpp, tier: floor_tier(hpp, settings.FLASH_FEE_RATE_TIKTOK, tier))
    if not products:
        return {"status": "error", "error": "Semua SKU flash sale lama di bawah lantai harga / tanpa HPP",
                "dibuang": dibuang[:50]}

    # Nama unik (tanggal + jam WIB) — TikTok tolak nama duplikat
    label = datetime.fromtimestamp(begin_time, timezone(timedelta(hours=7))).strftime("%d/%m %H:%M")
    title = (name or f"Flash Sale {label}")[:50]
    payload = {
        "title": title,
        "product_level": "VARIATION",
        "activity_type": activity_type,
        "begin_time": begin_time,
        "end_time": end_time,
        "products": products,
    }
    client = await TikTokClient.from_db(db, shop_id)
    async with client:
        try:
            activity_id, landed, err, dikeluarkan = await _create_activity_with_products(
                client, payload, products)
        except Exception as e:
            logger.exception("TikTok flash duplicate gagal")
            return {"status": "error", "error": str(e)[:400], "source": prom.nama}
    if err:
        return {"status": "error", "error": err, "activity_id": activity_id,
                "terkunci": dikeluarkan, "source": prom.nama}
    return {"status": "ok", "activity_id": activity_id, "products": len(products),
            "dibuang_lantai": dibuang[:50],
            "landed": landed, "terkunci": dikeluarkan,
            "source": prom.nama, "name": payload["title"]}


async def build_tiktok_flash_sale(db: AsyncSession, shop_id: str,
                                  begin_time: int, end_time: int,
                                  top_n: int = 30, name: str | None = None,
                                  pratinjau: bool = False,
                                  harga_timpa: dict[str, int] | None = None) -> dict:
    """Pembungkus — menjamin kontrak "selalu mengembalikan dict ber-`status`".

    Tahap penyiapan (`flash_plan` ke API kalender eksternal, snapshot stok,
    HPP, peta harga, tier) berada di LUAR try mana pun, jadi satu kegagalan di
    situ lolos sebagai exception dan muncul ke user sebagai `Internal Server
    Error` tanpa petunjuk apa pun — persis yang terjadi 11 Okt 2026 dan
    membuat penyebabnya mustahil ditebak dari luar. Pemanggil (endpoint dan
    scheduler) sama-sama memperlakukan hasilnya sebagai dict, jadi exception
    telanjang memang melanggar kontraknya.

    Jenis exception ikut disebut supaya kegagalan bisa dikenali tanpa membuka
    log server.
    """
    try:
        return await _build_flash_inti(db, shop_id, begin_time, end_time, top_n, name, pratinjau, harga_timpa)
    except Exception as e:
        logger.exception("build_tiktok_flash_sale gagal")
        return {"status": "error",
                "error": f"{type(e).__name__}: {str(e)[:300]}",
                "tahap": "penyiapan atau pembuatan activity"}


async def _build_flash_inti(db: AsyncSession, shop_id: str,
                            begin_time: int, end_time: int,
                            top_n: int = 30, name: str | None = None,
                            pratinjau: bool = False,
                            harga_timpa: dict[str, int] | None = None) -> dict:
    """Bangun flash sale TikTok DARI AWAL (bukan duplikat flash sale sebelumnya).

    Duplikasi rapuh: flash sale level-PRODUK punya `skus: []` sehingga tak
    terbaca, dan hasilnya selalu lebih sedikit dari yang dibuat manual. Di sini
    produk dipilih sendiri: status ACTIVATE + ber-stok, diurut velocity, harga
    dipotong 5-10rb (+ boost event) dengan guard HPP.
    """
    from collections import defaultdict
    from models.models import TikTokStockSnapshot
    from services.hpp_lookup import get_hpp_bulk
    from services.opportunity_engine import _velocity_map
    from services.shopee_promo import (reduction, floor_tier, tier_map,
                                       bulat_rb_atas, harga_minimum)
    from config.settings import settings
    from services.event_calendar import flash_plan

    WIB = timezone(timedelta(hours=7))
    target = datetime.fromtimestamp(begin_time, WIB).date()
    plan = await flash_plan(target)

    rows = (await db.execute(
        select(TikTokStockSnapshot).where(
            TikTokStockSnapshot.status == "ACTIVATE",
            TikTokStockSnapshot.stock_available > 0,
            TikTokStockSnapshot.price.isnot(None),
        )
    )).scalars().all()
    if not rows:
        return {"status": "error", "error": "Tak ada SKU TikTok aktif ber-stok di snapshot"}

    velo = await _velocity_map(db)
    today = datetime.now(timezone.utc).date()
    hpp_map = await get_hpp_bulk(db, [(r.seller_sku, today) for r in rows if r.seller_sku],
                                 marketplace="tiktok")

    # Dasar harga: harga jual NYATA, bukan snapshot.price (harga listing ~2x lipat).
    jual_map = await _harga_jual_map(db)
    flash_map = await _harga_flash_map(db)
    diskon_map = await _harga_diskon_map(db)
    tiers = await tier_map(db, "tiktok")
    terkunci_promo = await produk_terkunci_promo(db)
    harga_tetap, sumber_tetap = await _harga_flash_terakhir(db)
    # Harga yang disebut seller untuk flash sale INI menang atas flash sale
    # terakhir (yang mungkin tak bisa diedit karena sedang berjalan).
    harga_tetap.update({str(k): int(v) for k, v in (harga_timpa or {}).items()})

    grouped: dict[str, list] = defaultdict(list)
    audit = []
    tanpa_harga = 0
    dilewati_promo: dict[str, list[str]] = {}
    bawa_dari_flash: set[str] = set()
    ditolak: dict[str, tuple[str, str]] = {}
    rincian: dict[str, dict] = {}
    for r in sorted(rows, key=lambda x: -(velo.get(x.seller_sku, {}).get("qty_mo", 0))):
        pid = str(r.tiktok_product_id or "")
        sid = str(r.tiktok_sku_id or "")
        if not pid or not sid:
            continue
        # Sedang dipegang promo lain (umumnya SmartAuto / Smart Growth milik
        # TikTok). Satu produk hanya boleh ikut satu promo, jadi memasukkannya
        # sudah pasti ditolak — disaring di muka supaya tidak membakar putaran
        # retry yang jumlahnya terbatas.
        if pid in terkunci_promo:
            dilewati_promo.setdefault(r.product_name or pid, terkunci_promo[pid])
            ditolak[pid] = (r.product_name or pid,
                            "dipegang promo lain: " + ", ".join(terkunci_promo[pid])[:90])
            continue
        if len(grouped) >= top_n and pid not in grouped and pid not in harga_tetap:
            continue
        # Floor sesuai tier: produk laris jaga margin %, produk susah laku cukup
        # laba kecil (tujuannya CAIRKAN MODAL). Belum pernah laku = 'mati'.
        tier = tiers.get(r.seller_sku, "mati")
        if not hpp_map.get((r.seller_sku, today)):
            # Tanpa HPP tidak ada lantai harga: dulu tetap dipotong Rp10rb + bonus
            # event tanpa batas modal (audit O1). Isi HPP-nya agar ikut lagi.
            ditolak.setdefault(pid, (r.product_name or pid, f"HPP {r.seller_sku} belum diisi"))
            continue
        floor = floor_tier(hpp_map.get((r.seller_sku, today)),
                           settings.FLASH_FEE_RATE_TIKTOK, tier)
        if pid in (harga_timpa or {}):
            # Harga yang disebut seller sendiri: cukup dijaga di titik impas
            # (HPP + fee). Batas laba per tier ada untuk hitungan otomatis,
            # bukan untuk membatalkan angka yang seller putuskan.
            floor = harga_minimum(hpp_map.get((r.seller_sku, today)),
                                  settings.FLASH_FEE_RATE_TIKTOK, 0.0, 0.0)
        # Dasar harga, urut akurasi: harga diskon yang sedang berjalan (harga jual
        # HARI INI) → rata-rata harga jual nyata → harga flash terakhir.
        kini = diskon_map.get(pid)
        price = kini or jual_map.get(r.seller_sku) or flash_map.get(sid)
        # Flash sale WAJIB lebih murah dari harga normal yang berlaku. Kalau floor
        # (HPP+fee+laba min) sudah di atas harga kini, produk ini memang sedang
        # dijual rugi → jangan diikutkan, bukan malah dinaikkan harganya.
        if kini and floor and floor > kini:
            tanpa_harga += 1
            ditolak[pid] = (r.product_name or pid, "harga jual sekarang sudah di bawah batas modal")
            continue
        tetap = harga_tetap.get(pid)
        if tetap and kini and tetap >= kini:
            tetap = None
        if tetap:
            price = float(kini or tetap)
            harga = int(tetap)
            bawa_dari_flash.add(pid)
        elif price:
            price = float(price)
            red = reduction(price, floor, plan["boost"])
            if red > 0:
                harga = int((price - red) // 1000 * 1000)
            elif tier in ("lambat", "mati") and floor and price > floor:
                harga = bulat_rb_atas(floor)
            else:
                ditolak[pid] = (r.product_name or pid, "tidak ada ruang potong harga di atas batas modal")
                continue
        elif tier == "mati" and floor:
            price = floor
            harga = bulat_rb_atas(floor)
        else:
            tanpa_harga += 1
            ditolak[pid] = (r.product_name or pid, "tidak ada data harga jual")
            continue
        if floor and harga < floor:
            harga = bulat_rb_atas(floor)
        # Pembulatan ke atas bisa melewati harga jual (Violet 65.900 → flash 66.000).
        # Flash sale yang tidak lebih murah dari harga jual bukan diskon.
        if not tetap and kini and harga >= kini:
            ditolak[pid] = (r.product_name or pid, "tidak ada ruang diskon di atas batas modal")
            continue
        # Harga dikirim sbg `activity_price_amount` (datar, string), BUKAN
        # `discount` — `discount` divalidasi sbg PERSENTASE 1-99.
        # quantity_limit & quantity_per_user wajib di level SKU (-1 = tanpa batas).
        #
        # BELUM TERVERIFIKASI untuk FLASHSALE: bentuk ini terbukti benar waktu
        # tipe masih FIXED_PRICE. Flash sale di Seller Center juga menetapkan
        # harga jual per SKU, jadi `activity_price_amount` masuk akal — tapi
        # kalau FLASHSALE ternyata menuntut bentuk lain, TikTok akan MENOLAK
        # `PUT .../products` dan errornya naik apa adanya ke pemanggil. Gagal
        # berisik seperti itu memang yang diinginkan; yang berbahaya adalah
        # diterima diam-diam lalu salah.
        grouped[pid].append({"id": sid, "_harga": harga, "_floor": floor or 0,
                             "_sku": r.seller_sku, "_tier": tier, "_pasar": round(price)})
        ri = rincian.setdefault(pid, {"nama": r.product_name or pid, "coret": 0, "jual": None,
                                      "hpp": 0, "stok": 0, "tier": tier})
        ri["coret"] = max(ri["coret"], float(r.original_price or 0), float(r.price or 0))
        ri["jual"] = round(kini) if kini else (ri["jual"] or round(price))
        ri["hpp"] = max(ri["hpp"], float(hpp_map.get((r.seller_sku, today)) or 0))
        ri["stok"] += int(r.stock_available or 0)

    # Harga SERAGAM per produk (user selalu pakai per-produk supaya harga sama
    # antar varian). Ambil harga termurah antar varian, tapi tidak boleh di bawah
    # floor varian manapun — kalau tidak, varian ber-HPP tinggi jadi rugi.
    audit = []
    harga_produk: dict[str, int] = {}
    manual = _harga_manual()
    dipaksa: dict[str, int] = {}
    for pid, skus in grouped.items():
        seragam = max(min(x["_harga"] for x in skus),
                      bulat_rb_atas(max(x["_floor"] for x in skus)) if any(x["_floor"] for x in skus) else 0)
        # Harga manual menimpa hitungan otomatis, TAPI tetap dijepit ke floor
        # HPP: salah ketik satu nol berarti menjual rugi sepanjang sesi.
        if manual:
            sku0 = (skus[0]["_sku"] or "").lower()
            for nama, harga_m in manual.items():
                if sku0.startswith(nama):
                    lantai = bulat_rb_atas(max(x["_floor"] for x in skus)) if any(x["_floor"] for x in skus) else 0
                    dipakai = max(int(harga_m), lantai)
                    dipaksa[nama] = dipakai
                    if dipakai != harga_m:
                        logger.warning("Harga manual %s Rp%s di bawah floor, dinaikkan ke Rp%s",
                                       nama, harga_m, dipakai)
                    seragam = dipakai
                    break
        for x in skus:
            audit.append({"sku": x["_sku"], "old": x["_pasar"], "new": seragam, "tier": x["_tier"]})
        harga_produk[pid] = seragam
        grouped[pid] = [{"id": x["id"], "activity_price_amount": str(seragam),
                         "quantity_limit": -1, "quantity_per_user": -1} for x in skus]
    if not grouped:
        return {"status": "error",
                "error": f"Tak ada SKU layak (tanpa harga jual: {tanpa_harga}, sisanya ruang potong <HPP)"}

    if pratinjau:
        baris = []
        for pid, harga in harga_produk.items():
            ri = rincian[pid]
            baris.append({"produk_id": pid, "nama": ri["nama"], "coret": ri["coret"],
                          "jual_sekarang": ri["jual"], "harga_flash": harga,
                          "hpp": ri["hpp"], "stok": ri["stok"], "tier": ri["tier"],
                          "dari_flash_terakhir": pid in bawa_dari_flash,
                          "jumlah_sku": len(grouped[pid])})
        return {"status": "pratinjau", "produk": baris,
                "tidak_ikut": [{"produk_id": k, "nama": n, "alasan": a}
                               for k, (n, a) in ditolak.items() if k not in harga_produk],
                "sumber_harga_tetap": sumber_tetap, "event": plan["label"], "boost": plan["boost"]}

    label = datetime.fromtimestamp(begin_time, WIB).strftime("%d/%m %H:%M")
    title = (name or f"Flash Sale {label}")[:50]
    payload = {
        "title": title,
        # PRODUCT, bukan VARIATION. Harga di sini memang sudah seragam antar
        # varian (lihat `seragam` di atas), jadi mengirimnya per SKU hanya
        # mengulang angka yang sama belasan kali. Flash sale yang user buat
        # manual pun level-produk — dibaca dari activity 7000000000000000021,
        # bentuk tiap produknya `{id, activity_price, quantity_limit,
        # quantity_per_user}` TANPA `skus` sama sekali.
        "product_level": "PRODUCT",
        # FLASHSALE, bukan FIXED_PRICE. Sampai 11 Okt 2026 ini mengirim
        # FIXED_PRICE, yang di Seller Center tampil sebagai "Diskon produk" —
        # jenis promo yang BERBEDA dari "Seller flash sale", padahal judulnya
        # dibuat menyerupai ("Flash Sale DD/MM") sehingga di daftar tampak
        # benar. Karena satu produk hanya boleh ikut satu promo, 30 produk
        # terkunci tiap malam di jenis yang salah dan user tidak bisa
        # memasukkannya ke flash sale asli. Ditemukan user dari kolom "Jenis"
        # di Seller Center, bukan oleh sistem.
        #
        # Nama tipe dipastikan lewat pembacaan toko sendiri
        # (`/sync/probe-activity-types`): 64 activity bertipe FLASHSALE, dan
        # "Seller flash sale ..." buatan manual ada di dalamnya.
        "activity_type": ACTIVITY_TYPE_FLASH,
        "begin_time": begin_time,
        "end_time": end_time,
        # Diabaikan diam-diam oleh POST (kontrak 2 langkah), tapi tetap dikirim
        # supaya bentuknya konsisten dengan yang di-PUT di bawah.
        "products": [{"id": pid, "activity_price_amount": str(harga_produk[pid])}
                     for pid in grouped],
    }
    client = await TikTokClient.from_db(db, shop_id)
    async with client:
        # Sudah ada flash sale utk tanggal target? Jangan bikin duplikat — produknya
        # pasti ditolak (1 SKU hanya boleh di 1 flash sale pd jendela yg sama).
        try:
            async for p in client.iter_promotions():
                bt = getattr(p, "begin_time", None)
                st = (getattr(p, "status", "") or "").upper()
                if bt and st in ("NOT_START", "UPCOMING", "ONGOING") \
                        and datetime.fromtimestamp(int(bt), WIB).date() == target:
                    return {"status": "skip", "name": getattr(p, "title", ""),
                            "activity_id": getattr(p, "external_id", None),
                            "error": f"Flash sale untuk {target} sudah ada"}
        except Exception as e:
            logger.warning("Cek flash sale existing gagal: %s", e)

        try:
            activity_id, landed, err, dikeluarkan = await _create_activity_with_products(
                client, payload,
                # Level PRODUK: satu harga per produk, TANPA `skus`. Persis
                # bentuk yang dibaca dari flash sale manual user.
                # quantity_limit/-per_user WAJIB (-1 = tanpa batas, sama spt
                # flash sale yang dibuat lewat Seller Center).
                #
                # Harga dikirim datar (`activity_price_amount`) mengikuti
                # kontrak tulis yang sudah terbukti; bentuk objek
                # `activity_price:{amount,currency}` yang muncul saat MEMBACA
                # pernah DITOLAK saat menulis di level SKU. Kalau level produk
                # ternyata menuntut bentuk objek, PUT akan menolak dan pesannya
                # terbaca apa adanya — bukan gagal diam-diam.
                [{"id": pid, "activity_price_amount": str(harga_produk[pid]),
                  "quantity_limit": -1, "quantity_per_user": -1}
                 for pid in grouped])
        except Exception as e:
            logger.exception("TikTok flash build gagal")
            return {"status": "error", "error": str(e)[:400]}
    if err:
        return {"status": "error", "error": err, "activity_id": activity_id,
                "terkunci": dikeluarkan}

    return {"status": "ok", "activity_id": activity_id, "name": title,
            "products": len(grouped), "skus": len(audit), "landed": landed,
            "dilewati_tanpa_harga": tanpa_harga, "terkunci": dikeluarkan,
            # Produk yang sengaja TIDAK diikutkan karena sedang dipegang promo
            # lain. Dilaporkan, bukan sekadar dilewati — tanpa ini katalog
            # terlihat menyusut tanpa sebab yang terbaca dari luar.
            "dilewati_promo_lain": dilewati_promo,
            "harga_manual_dipakai": dipaksa,
            "harga_dari_flash_terakhir": {"sumber": sumber_tetap,
                                          "produk": len(bawa_dari_flash)},
            "event": plan["label"], "boost": plan["boost"], "audit": audit[:50]}


# Promo yang DIBUAT TIKTOK sendiri, bukan oleh seller. Dua bentuk nama yang
# terlihat di toko ini: `SmartAuto_*` (Smart Growth) dan akhiran `_smart`
# (mis. "Beli Banyak Lebih Hemat 23/05/2026 20:16:18 _smart").
POLA_PROMO_SMART = re.compile(r"SmartAuto|_smart\s*$", re.I)


def _harga_manual() -> dict[str, int]:
    """Harga flash sale yang ditetapkan manual per produk, dari setelan.

    Format `FLASH_HARGA_MANUAL`: `Nama=harga` dipisah koma, mis.
    `Aster=109900,Kana=150000`. Nama dicocokkan ke awalan `seller_sku`
    (huruf besar-kecil diabaikan), jadi `Aster` mengenai semua varian
    `Aster-Beige`, `Aster-Mahogany`, dan seterusnya.

    Dipakai ketika hitungan otomatis menghasilkan angka yang tidak diinginkan
    untuk produk tertentu. TETAP dijepit ke floor HPP di pemanggil — harga
    manual tidak boleh menembus batas modal, karena salah ketik satu nol
    berarti menjual rugi sepanjang sesi.
    """
    from config.settings import settings

    mentah = (getattr(settings, "FLASH_HARGA_MANUAL", "") or "").strip()
    if not mentah:
        return {}
    out: dict[str, int] = {}
    for bagian in mentah.split(","):
        if "=" not in bagian:
            continue
        nama, _, nilai = bagian.partition("=")
        # Titik & koma dibuang, BUKAN diperlakukan sebagai desimal: di
        # Indonesia keduanya pemisah ribuan. `int(float("109.900"))` memberi
        # 109 — salah 1000x, dan diam-diam, karena floor HPP akan menolaknya
        # lalu memakai angka lain tanpa ada yang sadar niat aslinya.
        angka = re.sub(r"[^0-9]", "", nilai)
        if not angka:
            logger.warning("FLASH_HARGA_MANUAL: nilai tak terbaca -> %s", bagian)
            continue
        harga = int(angka)
        if harga < 1000:
            logger.warning("FLASH_HARGA_MANUAL: %s = %s terlalu kecil, dilewati",
                           nama.strip(), harga)
            continue
        out[nama.strip().lower()] = harga
    return out


async def produk_terkunci_promo(db: AsyncSession,
                                hanya_smart: bool = True) -> dict[str, list[str]]:
    """Peta `tiktok_product_id` → nama promo yang sedang menguncinya.

    `hanya_smart=True` (dipakai saat membangun flash sale) membatasi ke promo
    buatan TikTok saja. Versi pertama fungsi ini menyaring SEMUA promo dan itu
    SALAH — ia akan membuang 79 produk padahal yang benar-benar menghalangi
    hanya belasan.

    Dibuktikan dari data toko 11 Okt 2026: produk `1000000000000000022` berada
    di `DISKON TETAP 2905-3112` (Rp174.900) DAN `Seller flash sale` (Rp109.900)
    **bersamaan** — jadi diskon buatan seller dan flash sale memang boleh
    bertumpuk. Dari 16 produk yang benar-benar ditolak TikTok saat build, 14
    terkena `SmartAuto_*` dan 1 lagi `... _smart`; tak satu pun ditolak karena
    promo diskon buatan seller.

    TikTok menjalankan promonya sendiri (`SmartAuto_*` — Smart Growth) yang
    memasukkan produk tanpa persetujuan seller. Satu produk hanya boleh ikut
    SATU promo, jadi produk yang sedang dipegang promo lain PASTI ditolak saat
    dimasukkan ke flash sale (`code 17003213 Resource Conflict`).

    Selama ini penolakan itu baru ketahuan SETELAH dicoba: errornya di-parse,
    produk bentrok dikeluarkan, lalu diulang — maksimal 6 putaran. Itu cukup
    waktu `top_n`=30, tapi begitu seluruh katalog diikutkan jumlah bentrokan
    bisa melewati batas putaran dan seluruh flash sale gagal. Menyaring di muka
    menghilangkan putaran itu sepenuhnya.

    Voucher (termasuk `SmartAuto_RegularVoucher_*`) TIDAK mengunci: itu kupon,
    bukan activity, dan boleh menumpuk dengan flash sale. Menghitungnya sebagai
    kunci membuang 30 dari 43 produk dari pratinjau 28 Okt 2026, termasuk
    produk yang sudah dikeluarkan seller dari Smart Growth.

    Sumbernya sama dengan `harga_efektif_map`: `promotions.synced_products`
    untuk promo yang sedang berjalan. Retry berbasis error TETAP dipertahankan
    sebagai jaring kedua — "seller smart promotion plan" TIDAK terlihat di Open
    API sama sekali, jadi penyaringan ini tidak pernah bisa lengkap.
    """
    from sqlalchemy import text as _text

    now = datetime.now(timezone.utc)
    rows = (await db.execute(_text("""
        select nama, synced_products
        from promotions
        where marketplace = 'tiktok'
          and is_active
          and tipe <> 'voucher'
          and mulai_at <= :now and berakhir_at >= :now
          and jsonb_array_length(coalesce(synced_products, '[]'::jsonb)) > 0
    """), {"now": now})).all()

    peta: dict[str, list[str]] = {}
    for r in rows:
        if hanya_smart and not POLA_PROMO_SMART.search(r.nama or ""):
            continue
        for entri in (r.synced_products or []):
            if not isinstance(entri, dict):
                continue
            pid = str(entri.get("tiktok_product_id") or entri.get("product_id") or "")
            if not pid:
                continue
            peta.setdefault(pid, [])
            if r.nama not in peta[pid]:
                peta[pid].append(r.nama)
    return peta
