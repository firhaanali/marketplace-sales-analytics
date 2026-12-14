from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings
from models.models import ShopeeStockSnapshot
from services.hpp_lookup import get_hpp_bulk
from services.shopee_client import ShopeeClient

logger = get_logger(__name__)

_SLOT_HOURS = {"evening": (18, 21), "noon": (12,), "next": tuple(range(24))}


def harga_minimum(hpp: float | None, fee_rate: float, margin_min: float = 0.10,
                  laba_min: float = 0.0) -> float | None:
    """Harga jual minimum agar HPP + fee marketplace tertutup & sisa untung.

    Guard HPP polos TIDAK cukup: harga sedikit di atas HPP tetap RUGI setelah
    fee ~27-33%. Contoh nyata: harga 136rb, HPP 110rb → fee 39rb → rugi 13rb.

    `margin_min` = untung sbg PERSEN harga (produk laris); `laba_min` = untung
    RUPIAH absolut (produk susah laku — tujuannya cairkan modal, bukan margin).
    """
    if not hpp:
        return None
    sisa = 1.0 - fee_rate - margin_min
    if sisa <= 0:
        return None
    return (float(hpp) + float(laba_min)) / sisa


# Porsi biaya marketplace untuk titik impas. TikTok & Shopee = angka yang sama
# dengan lantai flash sale; Lazada = 1 − rasio cair cadangan Rekomendasi Voucher
# (0,83) — belum dikalibrasi dari settlement Lazada nyata (belum ada pesanan).
def fee_rate(marketplace: str) -> float:
    return {"tiktok": settings.FLASH_FEE_RATE_TIKTOK,
            "shopee": settings.FLASH_FEE_RATE_SHOPEE}.get(marketplace, 0.17)


def titik_impas(hpp: float | None, marketplace: str) -> float | None:
    return harga_minimum(hpp, fee_rate(marketplace), 0.0, 0.0)


def peringatan_harga(sku: str, harga: float | None, hpp: float | None, marketplace: str) -> str | None:
    """Peringatan untuk harga MANUAL (keputusan tetap di tangan pengguna — mis. potong rugi
    stok mati). Dipakai pratinjau harga TikTok, Shopee, Lazada (audit W2)."""
    if harga is None:
        return None
    if not hpp:
        return f"{sku}: HPP belum diisi, rugi/untung tidak bisa dicek"
    impas = titik_impas(hpp, marketplace)
    if impas and harga < impas:
        return (f"{sku}: Rp{harga:,.0f} di bawah titik impas ±Rp{impas:,.0f} "
                f"(HPP + biaya ±{fee_rate(marketplace) * 100:.0f}%), rugi per pcs").replace(",", ".")
    return None


async def tier_map(db: AsyncSession, marketplace: str) -> dict[str, str]:
    """seller_sku → 'normal' | 'lambat' | 'mati'.

    Loop otomatis (self-correcting): stok mati dijual murah; begitu laku
    >= FLASH_QTY_PULIH pcs dalam 30 hari ia dianggap hidup lagi → margin kembali
    penuh (harga naik). Kalau setelah naik penjualannya berhenti, tier turun
    sendiri ke 'lambat' lalu 'mati' → didiskon dalam lagi.

    Ambang VOLUME dipakai (bukan sekadar "pernah laku"), supaya 1-2 penjualan
    hasil diskon tidak langsung menaikkan harga kembali.
    """
    from sqlalchemy import case, func
    from models.models import CleanSales
    now = datetime.now(timezone.utc)
    batas = now - timedelta(days=settings.FLASH_HARI_LAMBAT)
    waktu = func.coalesce(CleanSales.paid_time, CleanSales.created_at)
    rows = (await db.execute(
        select(CleanSales.seller_sku,
               func.max(waktu).label("terakhir"),
               func.sum(case((waktu >= batas, CleanSales.quantity), else_=0)).label("qty30"))
        .where(CleanSales.marketplace == marketplace,
               CleanSales.is_fake_order == False)
        .group_by(CleanSales.seller_sku)
    )).all()
    out: dict[str, str] = {}
    for r in rows:
        if not r.seller_sku or not r.terakhir:
            continue
        t = r.terakhir if r.terakhir.tzinfo else r.terakhir.replace(tzinfo=timezone.utc)
        umur = (now - t).days
        if int(r.qty30 or 0) >= settings.FLASH_QTY_PULIH:
            out[r.seller_sku] = "normal"          # laku banyak → margin penuh lagi
        elif umur <= settings.FLASH_HARI_MATI:
            out[r.seller_sku] = "lambat"
        else:
            out[r.seller_sku] = "mati"            # berhenti laku → dibakar lagi
    return out


def floor_tier(hpp: float | None, fee_rate: float, tier: str) -> float | None:
    """Harga minimum sesuai tier. Laris → jaga margin %; susah laku → cukup laba kecil.

    Voucher toko (didanai seller) disisihkan lewat FLASH_VOUCHER_BUFFER supaya
    laba target tetap tercapai walau pembeli klaim voucher.
    """
    vou = float(settings.FLASH_VOUCHER_BUFFER)
    if tier == "mati":
        return harga_minimum(hpp, fee_rate, 0.0, settings.FLASH_LABA_MIN_MATI + vou)
    if tier == "lambat":
        return harga_minimum(hpp, fee_rate, 0.0, settings.FLASH_LABA_MIN_LAMBAT + vou)
    return harga_minimum(hpp, fee_rate, settings.FLASH_MIN_MARGIN, vou)


def alokasi_flash(stock_qty: int | None, stock_reserved: int | None,
                  tier: str = "mati", cap: int = 50) -> int:
    """Berapa unit yang boleh diikutkan flash sale Shopee.

    Separuh dari stok TOTAL, dikurangi yang sudah terkunci — BUKAN separuh
    dari sisa yang tersedia.

    Versi lama memakai `stock_available // 2`, dan karena flash sale dibuat
    TIAP MALAM sementara sesi lama belum melepas stoknya, kuncian itu
    MENUMPUK: 16 → kunci 8 → sisa 8 → kunci 4 → sisa 4 → kunci 2 ... sampai
    seluruh stok Shopee terkunci. Terbukti di data 12 Okt 2026: Dianthus-Hitam
    15/15/0, Freesia-Kuning 8/8/0, Gerbera-Coksu-L 10/10/0 — avail nol, padahal
    kebijakannya "sisakan separuh untuk penjualan reguler".

    Kenapa batas separuh itu penting, bukan sekadar rapi: BigSeller
    mencerminkan stok gudang ke DUA kanal dan menguranginya saat salah satu
    terjual, tapi stok yang dikunci flash sale TIDAK bisa ditarik kembali.
    Kalau TikTok menghabiskan stok sementara Shopee masih memegang unit
    terkunci, unit itu tetap bisa terjual → oversell. Jadi makin besar yang
    dikunci, makin besar risikonya.

    Porsinya juga dibedakan per tier. Produk yang masih laris (`normal`) laku
    tanpa didiskon, jadi menguncinya hanya menukar margin dengan risiko: itulah
    stok yang paling mungkin ikut habis di TikTok dan memicu oversell. Produk
    `lambat`/`mati` justru sebaliknya — mengunci stoknya nyaris tanpa biaya
    karena memang tidak bergerak, dan mencairkannya adalah tujuan flash sale.
    """
    qty = int(stock_qty or 0)
    sudah = max(0, int(stock_reserved or 0))
    porsi = 4 if tier == "normal" else 2      # laris: seperempat, sisanya separuh
    jatah = qty // porsi - sudah
    return max(0, min(jatah, cap))


def bulat_rb_atas(x: float) -> int:
    return int(-(-float(x) // 1000) * 1000)


def reduction(price: float, hpp: float | None, boost: int = 0) -> int:
    """Potong 5–10rb sesuai kedekatan HPP, + boost event. 0 kalau terlalu mepet.
    Tanpa HPP/lantai = 0: tanpa batas modal tidak ada potongan yang aman (audit O1)."""
    if not hpp:
        return 0
    room = price - hpp
    if room >= 30000:
        red = 10000
    elif room >= 15000:
        red = 5000
    else:
        return 0
    red += boost
    if hpp:
        red = min(red, int(room))      # tidak pernah menembus HPP
    return red if red >= 5000 else 0


async def build_flash_sale(db: AsyncSession, shop_id: str, top_n: int = 15,
                           slot: str = "evening", day_offset: int = 1) -> dict:
    rows = (await db.execute(
        select(ShopeeStockSnapshot).where(
            ShopeeStockSnapshot.status == "NORMAL",
            ShopeeStockSnapshot.price.isnot(None),
            ShopeeStockSnapshot.stock_available > 0,
        )
    )).scalars().all()
    skus = [r.seller_sku for r in rows if r.seller_sku]
    today = datetime.now(timezone.utc).date()
    hpp_map = await get_hpp_bulk(db, [(s, today) for s in skus], marketplace="shopee")

    # Prioritas sama dengan `_eligible_models`: stok mati & stok dalam duluan,
    # produk laris jadi pengisi sisa. Lihat alasannya di sana.
    tiers = await tier_map(db, "shopee")
    peringkat_tier = {"mati": 2, "lambat": 1, "normal": 0}
    ranked = sorted(
        rows,
        key=lambda r: (-peringkat_tier.get(tiers.get(r.seller_sku, "mati"), 2),
                       -(int(r.stock_qty or 0))),
    )

    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        # Item yang sudah dipakai flash sale lain PASTI ditolak Shopee. Tanpa filter
        # ini sesi baru jadi kosong (semua item failed) — sumber sesi-sesi kosong.
        busy = await client.get_busy_flash_items()

        by_item: dict[int, list] = defaultdict(list)
        audit = []
        for r in ranked:
            iid = int(r.shopee_item_id)
            if iid in busy:
                continue
            if len(by_item) >= top_n and iid not in by_item:
                continue
            price = float(r.price)
            hpp = hpp_map.get((r.seller_sku, today))
            if not hpp:
                continue        # tanpa HPP tidak ada lantai harga (audit O1)
            # Lantai sama dengan flash otomatis: per tier (audit D3 R3).
            floor = floor_tier(hpp, settings.FLASH_FEE_RATE_SHOPEE,
                               tiers.get(r.seller_sku, "mati"))
            red = reduction(price, floor)
            if red == 0:
                continue
            # Stok yang diikutkan flash sale DIKUNCI Shopee (tak bisa dijual
            # normal) → sisakan sebagian untuk penjualan reguler, porsinya
            # tergantung tier. Stok 1 dilewati.
            alloc = alokasi_flash(r.stock_qty, r.stock_reserved,
                                  tiers.get(r.seller_sku, "mati"))
            if alloc < 1:
                continue
            by_item[iid].append({
                "model_id": int(r.shopee_model_id or 0),
                "input_promo_price": price - red,
                "stock": alloc,
            })
            audit.append({"seller_sku": r.seller_sku, "old": price, "new": price - red,
                          "stock": alloc})
        if not by_item:
            return {"status": "error",
                    "error": "Tak ada produk eligible (stok <2 / sudah di flash sale lain / ruang potong <HPP)"}

        now = int(datetime.now(timezone.utc).timestamp())
        WIB = timezone(timedelta(hours=7))
        target_date = (datetime.now(WIB) + timedelta(days=day_offset)).date()

        # Sudah ada sesi utk tanggal target? Jangan bikin lagi (idempotent walau
        # proses restart / scheduler jalan 2x).
        try:
            for fs in await client.get_flash_sale_list(1, now, now + 7 * 86400):
                st = fs.get("start_time")
                if st and datetime.fromtimestamp(st, WIB).date() == target_date:
                    return {"status": "skip",
                            "error": f"Flash sale untuk {target_date} sudah terdaftar",
                            "flash_sale_id": fs.get("flash_sale_id")}
        except Exception as e:
            logger.warning("Cek sesi tanggal target gagal: %s", e)

        data = await client.get_flash_sale_slots(now, now + 7 * 86400)
        resp = data.get("response")
        slots = resp.get("time_slot_list") if isinstance(resp, dict) else (resp or [])

        def wib_dt(s):
            return datetime.fromtimestamp(s["start_time"], WIB)
        # HANYA slot di tanggal target — jangan ambil slot hari lain (dulu: ambil
        # slot terdekat apa saja → mendaftar ke banyak hari sekaligus).
        avail = [s for s in slots
                 if s.get("start_time", 0) > now + 3600 and wib_dt(s).date() == target_date]
        if not avail:
            return {"status": "error",
                    "error": f"Tak ada slot flash sale tersedia untuk {target_date}"}
        want = _SLOT_HOURS.get(slot, tuple(range(24)))
        cand = [s for s in avail if wib_dt(s).hour in want] or avail
        chosen = min(cand, key=lambda s: s["start_time"])
        fid = await client.create_flash_sale(chosen["timeslot_id"])
        items = [{"item_id": iid, "purchase_limit": 0, "models": models}
                 for iid, models in by_item.items()]
        res = await client.add_flash_sale_items(fid, items)
        fail = (res.get("response") or {}).get("failed_items") or []

        # Verifikasi item benar2 masuk. Kalau kosong, sesi jadi sampah di Seller
        # Center ("Produk yang Diaktifkan 0") → hapus & laporkan error, jangan "ok".
        try:
            landed = await client.get_flash_sale_items(fid)
        except Exception:
            landed = None          # gagal cek → biarkan sesi, jangan hapus membabi buta
        if landed is not None and len(landed) == 0:
            try:
                await client.delete_flash_sale(fid)
                note = "sesi kosong dihapus"
            except Exception as e:
                note = f"sesi kosong GAGAL dihapus: {str(e)[:80]}"
            return {"status": "error",
                    "error": f"Semua item ditolak Shopee: {note}",
                    "failed": fail[:10]}

    slot_wib = datetime.fromtimestamp(chosen["start_time"], timezone(timedelta(hours=7))).strftime("%a %d %b %H:%M")
    return {"status": "ok", "flash_sale_id": fid, "slot_wib": slot_wib,
            "slot_start": chosen["start_time"], "items_count": len(audit),
            "landed": len(landed) if landed is not None else None,
            "failed": fail, "audit": audit}


def voucher_toko_umum(voucher_list: list[dict], follow_prizes: list[dict]) -> list[dict]:
    """Voucher Toko untuk semua pembeli — bukan Hadiah Ikuti Toko / voucher produk.

    Shopee mengembalikan voucher Hadiah Ikuti Toko di `get_voucher_list` juga; dulu
    itu ikut dihitung "sudah ada voucher" sehingga Voucher Toko tidak pernah dibuat.
    """
    nama_fp = {(f.get("follow_prize_name") or "").strip().lower() for f in follow_prizes} - {""}
    id_fp = {str(f.get("campaign_id")) for f in follow_prizes if f.get("campaign_id")}
    hasil = []
    for v in voucher_list:
        if v.get("voucher_type") not in (None, 1):          # 2 = voucher produk
            continue
        if v.get("voucher_purpose") not in (None, 0):       # 0 = voucher biasa
            continue
        if (v.get("voucher_name") or "").strip().lower() in nama_fp or str(v.get("voucher_id")) in id_fp:
            continue
        hasil.append(v)
    return hasil


def pilih_saran_toko(saran: list[dict]) -> dict | None:
    """Voucher toko berlaku ke semua produk → pakai saran yang porsi potongannya
    paling kecil terhadap minimum belanja (aman untuk tier mana pun)."""
    layak = [x for x in saran if x.get("nominal") and x.get("min_belanja")]
    if not layak:
        return None
    return min(layak, key=lambda x: (x["nominal"] / x["min_belanja"], x["min_belanja"]))


async def rencana_auto_voucher(db: AsyncSession, shop_id: str) -> dict:
    from config.settings import settings
    from services.voucher_rekomendasi import laporan

    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        semua: list[dict] = []
        for st in ("ongoing", "upcoming"):
            data = await client.get_voucher_list(st)
            semua += (data.get("response") or {}).get("voucher_list") or []
        follow: list[dict] = []
        for st in ("ongoing", "upcoming"):
            follow += await client.get_follow_prize_list(st)

    ringkas = [{k: v.get(k) for k in ("voucher_id", "voucher_name", "voucher_code", "voucher_type",
                                       "voucher_purpose", "discount_amount", "min_basket_price",
                                       "usage_quantity", "start_time", "end_time")} for v in semua]
    dasar = {"voucher": ringkas,
             "hadiah_ikuti_toko": [{k: f.get(k) for k in ("campaign_id", "follow_prize_name")} for f in follow]}
    umum = voucher_toko_umum(semua, follow)
    if umum:
        return {**dasar, "status": "exists", "voucher_toko": [v.get("voucher_id") for v in umum]}

    rek = await laporan(db, "shopee")
    alat = next((a for a in rek.get("alat") or [] if a.get("kode") == "toko"), None)
    saran = pilih_saran_toko((alat or {}).get("saran") or [])
    if not saran:
        return {**dasar, "status": "tanpa_saran"}

    hari = settings.SHOPEE_VOUCHER_DAYS
    now = datetime.now(timezone.utc)
    start = int(now.timestamp()) + 3600
    payload = {
        "voucher_name": "Hemat Belanja",
        "voucher_code": "H" + now.strftime("%m%d"),
        "start_time": start,
        "end_time": start + hari * 86400,
        "voucher_type": 1, "reward_type": 1,
        "usage_quantity": max(1, round(int(saran.get("kuota_30hari") or 1) * hari / 30)),
        "min_basket_price": float(saran["min_belanja"]),
        "discount_amount": float(saran["nominal"]),
    }
    return {**dasar, "status": "akan_dibuat", "saran": saran.get("tier_label"), "payload": payload}


async def ensure_auto_voucher(db: AsyncSession, shop_id: str) -> dict:
    rencana = await rencana_auto_voucher(db, shop_id)
    if rencana["status"] != "akan_dibuat":
        return rencana
    payload = rencana["payload"]
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        vid = await client.add_voucher(payload)
    return {"status": "created", "voucher_id": vid, "code": payload["voucher_code"],
            "nominal": payload["discount_amount"], "min_belanja": payload["min_basket_price"],
            "kuota": payload["usage_quantity"]}


async def cleanup_empty_flash_sales(db: AsyncSession, shop_id: str,
                                    days_ahead: int = 30) -> dict:
    """Hapus flash sale toko yang TIDAK punya item sama sekali.

    Sesi kosong muncul karena semua item ditolak Shopee (item sudah dipakai flash
    sale lain) tapi sesi terlanjur dibuat. Aman: hanya menghapus yang 0 item.
    """
    now = int(datetime.now(timezone.utc).timestamp())
    deleted, kept, errors = [], [], []
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        seen: set[int] = set()
        for st in (1, 2):
            try:
                sales = await client.get_flash_sale_list(st, now - 86400, now + days_ahead * 86400)
            except Exception as e:
                errors.append(f"list(type={st}): {str(e)[:100]}")
                continue
            for fs in sales:
                fid = fs.get("flash_sale_id")
                if not fid or int(fid) in seen:
                    continue
                seen.add(int(fid))
                try:
                    items = await client.get_flash_sale_items(int(fid))
                except Exception as e:
                    errors.append(f"items({fid}): {str(e)[:100]}")
                    continue
                if items:
                    kept.append({"flash_sale_id": int(fid), "items": len(items)})
                    continue
                try:
                    await client.delete_flash_sale(int(fid))
                    deleted.append(int(fid))
                except Exception as e:
                    errors.append(f"delete({fid}): {str(e)[:100]}")
    return {"status": "ok", "deleted": deleted, "deleted_count": len(deleted),
            "kept": kept, "errors": errors}


async def _eligible_models(db: AsyncSession, busy: set[int], boost: int = 0) -> list[dict]:
    """Model (varian) yang layak flash sale, terurut velocity desc.

    Guard: status NORMAL, stok >=2 (alokasi separuh krn stok dikunci Shopee),
    ruang potong >= HPP, dan belum dipakai flash sale lain.
    """
    rows = (await db.execute(
        select(ShopeeStockSnapshot).where(
            ShopeeStockSnapshot.status == "NORMAL",
            ShopeeStockSnapshot.price.isnot(None),
            ShopeeStockSnapshot.stock_available > 0,
        )
    )).scalars().all()
    today = datetime.now(timezone.utc).date()
    hpp_map = await get_hpp_bulk(db, [(r.seller_sku, today) for r in rows if r.seller_sku],
                                 marketplace="shopee")
    tiers = await tier_map(db, "shopee")
    out = []
    # URUTAN PEMILIHAN — sengaja BUKAN "terlaris duluan".
    #
    # Versi lama mengurutkan velocity menurun, sehingga produk paling laris yang
    # pertama diikutkan. Itu merugikan tiga kali: produk itu laku juga tanpa
    # diskon (margin ditukar sia-sia), kunciannya menciptakan risiko oversell
    # terbesar karena paling mungkin ikut habis di TikTok, dan stok mati yang
    # justru perlu dicairkan tidak pernah kebagian slot.
    #
    # Prioritas sekarang: tier dulu (mati > lambat > normal), lalu stok paling
    # dalam. Produk laris tetap boleh ikut sebagai pengisi slot sisa, hanya
    # didahului yang lebih butuh.
    peringkat_tier = {"mati": 2, "lambat": 1, "normal": 0}

    def _prioritas(x):
        t = tiers.get(x.seller_sku, "mati")
        return (-peringkat_tier.get(t, 2), -(int(x.stock_qty or 0)))

    for r in sorted(rows, key=_prioritas):
        iid = int(r.shopee_item_id)
        if iid in busy:
            continue
        price = float(r.price)
        hpp = hpp_map.get((r.seller_sku, today))
        if not hpp:
            continue
        # Floor sesuai tier: laris jaga margin %, susah laku cukup laba kecil
        # (tujuannya cairkan modal). Belum pernah laku = 'mati'.
        tier = tiers.get(r.seller_sku, "mati")
        floor = floor_tier(hpp, settings.FLASH_FEE_RATE_SHOPEE, tier)
        red = reduction(price, floor, boost)
        if red > 0:
            harga = price - red
        elif tier in ("lambat", "mati") and floor and price > floor:
            harga = bulat_rb_atas(floor)
        else:
            continue
        if floor and harga < floor:
            harga = bulat_rb_atas(floor)
        alloc = alokasi_flash(r.stock_qty, r.stock_reserved, tier)
        if alloc < 1:
            continue
        out.append({"item_id": iid, "seller_sku": r.seller_sku,
                    "model_id": int(r.shopee_model_id or 0),
                    "input_promo_price": harga, "stock": alloc,
                    "old": price, "new": harga, "tier": tier})
    return out


async def build_flash_sale_day(db: AsyncSession, shop_id: str, per_slot: int = 15,
                               day_offset: int = 1, max_slots: int = 4) -> dict:
    """Isi SEMUA slot flash sale hari H+day_offset dengan batch produk BERBEDA.

    Satu produk hanya boleh ada di satu flash sale, dan stoknya dikunci — jadi
    memaksa produk sama ke banyak slot pasti gagal. Solusinya rotasi: slot peak
    dapat produk terlaris, slot berikutnya dapat peringkat di bawahnya. Efeknya
    flash sale ada sepanjang hari tanpa bentrok & tanpa stok over-commit.
    """
    from services.event_calendar import flash_plan
    WIB = timezone(timedelta(hours=7))
    target = (datetime.now(WIB) + timedelta(days=day_offset)).date()
    plan = await flash_plan(target)

    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        now = int(datetime.now(timezone.utc).timestamp())
        busy = await client.get_busy_flash_items()

        # slot milik tanggal target saja.
        # start_time diberi jeda 60 detik: Shopee menolak "start_time should be
        # >= now", dan `now` sudah lewat saat permintaan tiba di sana.
        data = await client.get_flash_sale_slots(now + 60, now + 7 * 86400)
        resp = data.get("response")
        raw = resp.get("time_slot_list") if isinstance(resp, dict) else (resp or [])
        slots = [s for s in raw
                 if s.get("start_time", 0) > now + 3600
                 and datetime.fromtimestamp(s["start_time"], WIB).date() == target]
        if not slots:
            return {"status": "error", "error": f"Tak ada slot tersedia untuk {target}"}

        # slot yang sudah punya sesi → lewati (idempotent kalau scheduler jalan 2x)
        taken = set()
        try:
            for fs in await client.get_flash_sale_list(1, now, now + 7 * 86400):
                if fs.get("timeslot_id"):
                    taken.add(int(fs["timeslot_id"]))
        except Exception as e:
            logger.warning("Cek slot terpakai gagal: %s", e)
        slots = [s for s in slots if int(s.get("timeslot_id", 0)) not in taken]

        # peak dulu (produk terlaris masuk jam ramai), sisanya urut waktu
        peak = _SLOT_HOURS.get("evening", (18, 21))
        slots.sort(key=lambda s: (0 if datetime.fromtimestamp(s["start_time"], WIB).hour in peak else 1,
                                  s["start_time"]))
        slots = slots[:max_slots]

        pool = await _eligible_models(db, busy, plan["boost"])
        if not pool:
            return {"status": "error",
                    "error": "Tak ada produk eligible (stok <2 / sudah di flash sale lain / ruang potong <HPP)"}

        # Bagi pool MERATA ke semua slot. Tanpa ini slot pertama mengambil
        # `per_slot` penuh dan slot terakhir tidak kebagian sama sekali —
        # itu yang membuat lubang 12:00-18:00 pada 30/09. Slot dikurangi hanya
        # kalau pool benar-benar tak cukup untuk memberi tiap slot minimal
        # MIN_PER_SLOT produk; flash sale berisi 1-2 produk tidak menarik.
        MIN_PER_SLOT = 3
        muat = max(1, len(pool) // MIN_PER_SLOT)
        if len(slots) > muat:
            slots = slots[:muat]
        per_slot = max(MIN_PER_SLOT, min(per_slot, -(-len(pool) // len(slots))))

        sessions, cursor = [], 0
        for s in slots:
            if cursor >= len(pool):
                break
            batch = pool[cursor:cursor + per_slot]
            cursor += len(batch)
            by_item: dict[int, list] = defaultdict(list)
            for m in batch:
                by_item[m["item_id"]].append({k: m[k] for k in ("model_id", "input_promo_price", "stock")})
            jam = datetime.fromtimestamp(s["start_time"], WIB).strftime("%H:%M")
            try:
                fid = await client.create_flash_sale(int(s["timeslot_id"]))
                await client.add_flash_sale_items(fid, [
                    {"item_id": iid, "purchase_limit": 0, "models": models}
                    for iid, models in by_item.items()
                ])
                # Hitung MODEL aktif — satuannya harus sama dengan `dikirim`,
                # kalau tidak laporannya seolah-olah banyak yang ditolak.
                landed, ditolak = await client.get_flash_sale_model_count(fid)
                if landed == 0:                     # semua ditolak → jangan tinggalkan sampah
                    await client.delete_flash_sale(fid)
                    sessions.append({"jam": jam, "status": "kosong-dihapus",
                                     "dikirim": len(batch), "ditolak": ditolak[:5]})
                    continue
                sessions.append({"jam": jam, "status": "ok", "flash_sale_id": fid,
                                 "landed": landed, "dikirim": len(batch),
                                 "ditolak": ditolak[:5]})
            except Exception as e:
                sessions.append({"jam": jam, "status": "error", "error": str(e)[:150]})

    ok = [s for s in sessions if s["status"] == "ok"]
    return {"status": "ok" if ok else "error",
            "tanggal": str(target), "event": plan["label"], "boost": plan["boost"],
            "sesi_dibuat": len(ok), "pool": len(pool), "sessions": sessions,
            "error": None if ok else "Tak ada sesi yang berhasil diisi"}


PEMULIHAN_MIN_BUNDLE = 0.70   # bersih setelah biaya ≥ 70% HPP bila owner memaksa persentase


async def susun_bundle_stok_mati(db: AsyncSession, shop_id: str,
                                 hari: int = 14, maks_produk: int = 20,
                                 terapkan: bool = False,
                                 hanya: list[str] | None = None,
                                 pct_tetap: int | None = None) -> dict:
    """Bundle Deal "beli N hemat X%" untuk stok yang tidak bergerak.

    Kenapa bundle, bukan flash sale: flash sale MENGUNCI stok dan hanya
    berlaku sebentar, sementara stok mati butuh dorongan terus-menerus dan
    justru untung kalau terjual berganda. Bundle tidak mengunci stok sama
    sekali, jadi tidak menambah risiko oversell lintas kanal.

    `add_bundle_deal` sudah lengkap di client sejak lama — termasuk kuirk yang
    jelas hasil uji nyata (nama maks 25 karakter, `purchase_limit` tak boleh
    nol) — tapi tidak pernah dipanggil dari mana pun.

    Diskon dihitung agar harga setelah potongan TETAP di atas floor HPP per
    tier; produk yang ruang potongnya terlalu tipis dilewati, bukan dipaksakan.
    """
    from config.settings import settings

    tiers = await tier_map(db, "shopee")
    rows = (await db.execute(
        select(ShopeeStockSnapshot).where(
            ShopeeStockSnapshot.status == "NORMAL",
            ShopeeStockSnapshot.price.isnot(None),
            ShopeeStockSnapshot.stock_available >= 4,
        )
    )).scalars().all()
    today = datetime.now(timezone.utc).date()
    hpp_map = await get_hpp_bulk(db, [(r.seller_sku, today) for r in rows if r.seller_sku],
                                 marketplace="shopee")

    kandidat: dict[int, dict] = {}
    dilewati_tipis = 0
    hanya_set = {h.strip().lower() for h in (hanya or []) if h.strip()}
    for r in rows:
        tier = tiers.get(r.seller_sku, "mati")
        harga = float(r.price)
        if hanya_set:
            # Keputusan owner untuk produk tertentu (stok mati yang sudah di bawah
            # floor): persentase dipaksa, tapi pemulihan bersih tetap dijaga.
            if (r.seller_sku or "").split("-")[0].strip().lower() not in hanya_set:
                continue
            hpp = hpp_map.get((r.seller_sku, today))
            if not pct_tetap or not hpp:
                dilewati_tipis += 1
                continue
            bersih = harga * (1 - pct_tetap / 100) * (1 - settings.FLASH_FEE_RATE_SHOPEE)
            if bersih < PEMULIHAN_MIN_BUNDLE * float(hpp):
                dilewati_tipis += 1
                continue
            pct = pct_tetap
        else:
            if tier == "normal":
                continue
            floor = floor_tier(hpp_map.get((r.seller_sku, today)),
                               settings.FLASH_FEE_RATE_SHOPEE, tier)
            if not floor or harga <= floor:
                dilewati_tipis += 1
                continue
            # Diskon maksimum yang masih menyisakan floor, dibulatkan ke BAWAH
            # supaya tidak pernah menembusnya karena pembulatan.
            maks_pct = int((1 - floor / harga) * 100)
            pct = min(maks_pct, 20)
            if pct < 5:
                dilewati_tipis += 1
                continue
        iid = int(r.shopee_item_id)
        # Satu bundle = satu persentase, jadi ambil yang paling konservatif
        # antar varian dalam item yang sama.
        if iid not in kandidat or pct < kandidat[iid]["pct"]:
            kandidat[iid] = {"item_id": iid, "pct": pct, "tier": tier,
                             "contoh_sku": r.seller_sku, "harga": harga,
                             "stok": int(r.stock_available or 0)}

    if not kandidat:
        return {"status": "error",
                "error": f"Tak ada produk layak (dilewati karena ruang potong tipis: {dilewati_tipis})"}

    terpilih = sorted(kandidat.values(), key=lambda x: -x["stok"])[:maks_produk]
    # Satu bundle = satu persentase untuk semua anggotanya → pakai yang paling
    # kecil, supaya tidak ada satu pun produk yang jatuh di bawah floor-nya.
    pct_bundle = min(x["pct"] for x in terpilih)

    now = int(datetime.now(timezone.utc).timestamp())
    mulai = now + 3600                      # Shopee menolak mulai di masa lalu
    selesai = mulai + hari * 86400

    pratinjau = {
        "diskon_persen": pct_bundle,
        "min_beli": 2,
        "produk": len(terpilih),
        "mulai": mulai, "selesai": selesai,
        "dilewati_tipis": dilewati_tipis,
        "daftar": [{"item_id": x["item_id"], "contoh_sku": x["contoh_sku"],
                    "tier": x["tier"], "stok": x["stok"],
                    "harga": x["harga"], "maks_pct_sendiri": x["pct"]}
                   for x in terpilih],
    }
    if not terapkan:
        return {"status": "pratinjau", **pratinjau,
                "catatan": "Jalankan ulang dengan terapkan=true untuk membuat."}

    label = datetime.now(timezone(timedelta(hours=7))).strftime("%d/%m")
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        try:
            bid = await client.add_bundle_deal(
                f"Hemat {pct_bundle}% {label}", mulai, selesai, pct_bundle,
                min_amount=2, purchase_limit=100)
        except Exception as e:
            return {"status": "error", **pratinjau, "error": str(e)[:300]}
        try:
            sukses, gagal = await client.add_bundle_deal_items(
                bid, [x["item_id"] for x in terpilih])
        except Exception as e:
            return {"status": "error", **pratinjau,
                    "bundle_deal_id": bid, "error": f"bundle dibuat tapi item gagal: {str(e)[:250]}"}

    if sukses:
        try:
            from services.hasil_promo import catat
            ids = [x["item_id"] for x in terpilih]
            skus = (await db.execute(
                select(ShopeeStockSnapshot.seller_sku)
                .where(ShopeeStockSnapshot.shopee_item_id.in_(ids),
                       ShopeeStockSnapshot.seller_sku.is_not(None))
            )).scalars().all()
            await catat(db, jenis="bundle", marketplace="shopee", shop_id=shop_id,
                        external_id=str(bid), nama=f"Hemat {pct_bundle}% {label}",
                        mulai_at=datetime.fromtimestamp(mulai, timezone.utc),
                        berakhir_at=datetime.fromtimestamp(selesai, timezone.utc),
                        skus=list(skus), oleh="bundle/stok-mati", tujuan="cairkan stok mati",
                        catatan=f"{sukses} item masuk, {len(gagal)} gagal")
            await db.commit()
        except Exception as e:
            await db.rollback()
            logger.warning("Catat hasil promo bundle gagal: %s", e)

    return {
        "status": "ok" if sukses else "error",
        **pratinjau,
        "bundle_deal_id": bid,
        "item_masuk": sukses,
        # Main item add-on deal DITOLAK Shopee di bundle tanpa keterangan
        # (`bundle_deal_error_unknown`) — dilaporkan apa adanya, bukan ditelan.
        "item_gagal": gagal,
    }
