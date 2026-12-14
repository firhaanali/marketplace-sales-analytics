"""
Pemantau flash sale — pastikan yang dijadwalkan BENAR-BENAR tayang dan berisi.

Latar: 3 Okt 2026 flash sale TikTok gagal seharian tanpa ketahuan. Dua activity
terbuat, keduanya 0 produk, dan baru ketahuan saat user menanyakan halaman lain.
Pembuatannya sendiri sudah diperbaiki, tapi kegagalan diam-diam bisa muncul lagi
dari sebab lain — token kedaluwarsa, rate limit, produk habis, aturan baru
TikTok. Yang menyelamatkan bukan menambal satu sebab, melainkan memastikan
hasilnya diperiksa.

Memeriksa HASIL di marketplace, bukan catatan di database: record lokal bisa
mengatakan "berhasil" sementara marketplace menolak diam-diam.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from services.warta import peringatan

logger = get_logger(__name__)

WIB = timezone(timedelta(hours=7))

# Satu peringatan per hari per marketplace — penanda di memori proses. Restart
# bisa menyebabkan satu peringatan ulang; itu jauh lebih ringan daripada
# kegagalan yang lolos tanpa suara.
_sudah: set[str] = set()


async def _cek_tiktok(db: AsyncSession, shop_id: str, tanggal) -> dict:
    from services.tiktok_client import TikTokClient

    async with await TikTokClient.from_db(db, shop_id) as c:
        ketemu = []
        for status in ("ONGOING", "NOT_START"):
            r = await c._post("/promotion/202309/activities/search",
                              {"status": status, "page_size": 50})
            for a in r.get("activities") or []:
                mulai = a.get("begin_time")
                if not mulai:
                    continue
                if datetime.fromtimestamp(int(mulai), WIB).date() != tanggal:
                    continue
                if "flash" not in (a.get("title") or "").lower():
                    continue
                d = await c._get(f"/promotion/202309/activities/{a['id']}")
                prods = d.get("products") or []
                act = d.get("activity") if isinstance(d.get("activity"), dict) else d
                tipe = str(act.get("activity_type") or a.get("activity_type") or "").upper()
                ketemu.append({"judul": a.get("title"), "produk": len(prods), "tipe": tipe})

    berisi = [k for k in ketemu if k["produk"] > 0]
    # Tipe SALAH tapi sesinya berisi — kondisi yang lolos dari pemeriksaan
    # "kosong atau tidak". Dari 24 Sep s/d 11 Okt 2026 otomasi membuat
    # FIXED_PRICE ("Diskon produk") berjudul "Flash Sale DD/MM": sesinya ada,
    # produknya menempel, pemeriksa ini diam — dan yang menemukannya USER,
    # dari kolom "Jenis" di Seller Center. Satu produk hanya boleh ikut satu
    # promo, jadi salah tipe bukan cuma kosmetik: produknya terkunci dan tidak
    # bisa dimasukkan ke flash sale yang benar.
    salah_tipe = [k for k in berisi if k["tipe"] and k["tipe"] != "FLASHSALE"]
    return {"marketplace": "tiktok", "sesi": len(ketemu), "berisi": len(berisi),
            "produk": sum(k["produk"] for k in berisi),
            "salah_tipe": salah_tipe}


async def _cek_shopee(db: AsyncSession, shop_id: str, tanggal) -> dict:
    from services.shopee_client import ShopeeClient

    awal = int(datetime(tanggal.year, tanggal.month, tanggal.day, tzinfo=WIB).timestamp())
    async with await ShopeeClient.from_db(db, shop_id) as c:
        sesi = []
        for tipe in (1, 2):
            try:
                sesi += await c.get_flash_sale_list(tipe, awal, awal + 86400)
            except Exception as e:
                logger.warning("Cek flash Shopee gagal: %s", e)
        berisi = 0
        total = 0
        for s in sesi:
            n, _ = await c.get_flash_sale_model_count(s["flash_sale_id"])
            total += n
            berisi += n > 0
    return {"marketplace": "shopee", "sesi": len(sesi), "berisi": berisi, "produk": total}


# Flash sale mulai 06:00 WIB. Diperiksa setelah jam ini supaya tidak
# memperingatkan sesuatu yang memang belum waktunya tayang.
JAM_PERIKSA_WIB = 9


async def periksa_flash(db: AsyncSession, force: bool = False) -> dict:
    if not force and datetime.now(WIB).hour < JAM_PERIKSA_WIB:
        return {"ok": True, "reason": f"belum jam {JAM_PERIKSA_WIB} WIB"}
    # Shop id diambil langsung dari oauth_tokens, bukan lewat services.*_sync:
    # modul itu menarik rantai pipeline dan memicu impor melingkar.
    from sqlalchemy import text as _sql

    hari_ini = datetime.now(WIB).date()
    hasil: list[dict] = []

    for mp, cek in (("tiktok", _cek_tiktok), ("shopee", _cek_shopee)):
        try:
            shops = (await db.execute(
                _sql("select shop_id from oauth_tokens where marketplace = :mp"),
                {"mp": mp})).scalars().all()
            for shop_id in shops:
                hasil.append(await cek(db, shop_id, hari_ini))
        except Exception as e:
            logger.warning("Periksa flash %s gagal: %s", mp, e)

    kosong = [h for h in hasil if h["berisi"] == 0]
    keliru = [h for h in hasil if h.get("salah_tipe")]
    if not kosong and not keliru:
        return {"ok": True, "hasil": hasil}

    kunci = (f"{hari_ini}-{','.join(sorted(h['marketplace'] for h in kosong))}"
             f"-{','.join(sorted(h['marketplace'] for h in keliru))}")
    if kunci in _sudah and not force:
        return {"ok": False, "hasil": hasil, "sent": False, "reason": "sudah diperingatkan"}

    from services.teks_id import mp, tanggal
    baris = "\n".join(
        f"• {mp(h['marketplace'])}: " + (f"{h['sesi']} sesi terjadwal, tapi tidak ada yang berisi produk"
                                         if h["sesi"] else "tidak ada sesi sama sekali")
        for h in kosong
    )
    bagian = []
    if kosong:
        bagian.append(f"Flash sale hari ini ({tanggal(hari_ini, tahun=False)}) kosong:\n{baris}\n\n"
                      "Penjualan hari ini berjalan tanpa flash sale. Cek di Seller Center, "
                      "atau buat ulang flash sale dari aplikasi.")
    if keliru:
        rinci = "\n".join(
            f"• {mp(h['marketplace'])}: " + ", ".join(
                f"{k['judul']} bertipe {k['tipe']}" for k in h["salah_tipe"][:3])
            for h in keliru
        )
        bagian.append(f"Flash sale hari ini ({tanggal(hari_ini, tahun=False)}) salah tipe:\n{rinci}\n\n"
                      "Seharusnya bertipe FLASHSALE. Tipe lain tampil sebagai promo berbeda di Seller Center "
                      "dan mengunci produknya dari flash sale yang asli.")
    teks = "\n\n".join(bagian)
    ok = await peringatan("Flash sale bermasalah", teks, url="/promosi")
    if ok:
        _sudah.add(kunci)
    logger.warning("Flash sale bermasalah — kosong: %s | salah tipe: %s",
                   [h["marketplace"] for h in kosong],
                   [h["marketplace"] for h in keliru])
    return {"ok": False, "hasil": hasil, "sent": ok}
