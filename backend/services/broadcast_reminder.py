"""
Reminder Broadcast SEKALI seminggu (Senin) via Telegram + notifikasi sistem (Web Push ke HP/PC):
berisi 3 broadcast minggu itu sekaligus supaya dibuat dalam satu kali duduk (pemilik sering lupa
bila diingatkan per hari). Skema bergilir.

TikTok Shop Broadcast (kirim pesan ke follower/buyer) TIDAK bisa diotomatisasi
via API untuk seller tunggal (Customer Engagement API di-gate utk ISV skala
besar + dilarang mass-broadcast). Jadi solusi: ingatkan seller untuk kirim
broadcast manual di Seller Center, 3x/minggu, dengan skema yang berganti supaya
variatif menjaring buyer/follower.

Anti-dobel per hari via broadcast_reminder_log.sent_date (unique). Skema dipilih
rotasi berdasar jumlah reminder yang sudah terkirim.
"""
from datetime import datetime, timezone, timedelta

from sqlalchemy import select, func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import BroadcastReminderLog
from services.telegram_notify import send_telegram_message

logger = get_logger(__name__)

REMINDER_WEEKDAYS = {0}
PER_MINGGU = 3
# Broadcast TikTok hanya bisa dikirim 10.00-20.00 WIB; di luar jam itu tidak terkirim hari itu.
SEND_AFTER_HOUR_WIB = 10
SEND_BEFORE_HOUR_WIB = 20

SCHEMES: list[dict] = [
    {"key": "produk_terlaris", "judul": "Bagikan produk terlaris",
     "pesan": "Pilih 2–3 produk best-seller minggu ini + harga promo, kirim ke follower. Pakai foto menarik + CTA 'stok terbatas'."},
    {"key": "produk_baru", "judul": "Umumkan produk baru / restock",
     "pesan": "Umumkan produk baru atau restock warna favorit yang sempat habis. Pancing rasa penasaran."},
    {"key": "flash_sale", "judul": "Promosikan Flash Sale / Diskon",
     "pesan": "Promosikan Flash Sale atau Diskon Tetap yang sedang jalan. Sebut jam berakhir biar urgent."},
    {"key": "dorong_follower", "judul": "Dorong follower yang belum beli",
     "pesan": "Sapa follower yang belum pernah belanja. Kasih kode voucher khusus follower sebagai pemicu pembelian pertama."},
    {"key": "pembeli_lama", "judul": "Ajak pembeli lama beli lagi",
     "pesan": "Sapa pembeli 30–60 hari terakhir. Tawarkan bundle / diskon loyalitas biar repeat order."},
    {"key": "win_back", "judul": "Tarik pembeli yang lama hilang",
     "pesan": "Win-back pembeli yang sudah lama tak belanja dengan sapaan hangat + insentif menarik."},
    {"key": "minta_ulasan", "judul": "Minta ulasan & testimoni",
     "pesan": "Minta ulasan ke pembeli yang sudah terima barang. Ulasan positif menaikkan konversi calon pembeli."},
]


def _wib_now() -> datetime:
    return datetime.now(timezone.utc) + timedelta(hours=7)


async def run_broadcast_reminder(db: AsyncSession, force: bool = False) -> dict:
    wib = _wib_now()
    today = wib.date()

    if not force:
        if wib.weekday() not in REMINDER_WEEKDAYS:
            return {"sent": False, "reason": "bukan hari reminder (Sen/Rab/Jum)"}
        if wib.hour < SEND_AFTER_HOUR_WIB:
            return {"sent": False, "reason": f"belum jam {SEND_AFTER_HOUR_WIB} WIB"}
        if wib.hour >= SEND_BEFORE_HOUR_WIB:
            return {"sent": False, "reason": f"lewat jam {SEND_BEFORE_HOUR_WIB} WIB, broadcast tidak bisa terkirim hari ini"}
        already = (await db.execute(
            select(BroadcastReminderLog).where(BroadcastReminderLog.sent_date == today)
        )).scalar_one_or_none()
        if already:
            return {"sent": False, "reason": "sudah dikirim hari ini"}

    count = (await db.execute(select(func.count(BroadcastReminderLog.id)))).scalar() or 0
    pilih = [SCHEMES[(count * PER_MINGGU + i) % len(SCHEMES)] for i in range(PER_MINGGU)]
    scheme = pilih[0]
    hari = ["Senin", "Rabu", "Jumat"]
    daftar = "\n".join(f"{i + 1}. *{hari[i]}*: {sk['judul']}. _{sk['pesan']}_" for i, sk in enumerate(pilih))

    text = (
        f"🔔 *Buat 3 broadcast minggu ini sekaligus* ({today.strftime('%d %b %Y')})\n\n"
        f"{daftar}\n\n"
        f"Buat ketiganya sekarang. Bila Seller Center menyediakan jadwal kirim, jadwalkan untuk Senin, Rabu, dan Jumat; "
        f"bila tidak, kirim nomor 1 hari ini dan simpan sisanya sebagai draf.\n"
        f"Jam kirim broadcast TikTok: *10.00 s/d 20.00 WIB*.\n\n"
        f"TikTok Seller Center: *Pemasaran → Broadcast → Buat program chat*\n\n"
        f"Sekalian: cek *Misi aktif* di TikTok Seller Center (lencana di atas) dan klaim hadiahnya. "
        f"Misi tidak punya API, jadi hanya bisa dicek manual."
    )
    ok = await send_telegram_message(text)
    try:
        from services import push_notif
        await push_notif.kirim(db, "Buat 3 broadcast minggu ini",
                               " · ".join(sk["judul"] for sk in pilih), url="/promosi?tab=broadcast", tag="broadcast")
    except Exception as e:  # noqa: BLE001
        logger.warning("Push broadcast gagal: %s", e)

    if ok and not force:
        stmt = pg_insert(BroadcastReminderLog).values(
            sent_date=today, scheme_key=scheme["key"]
        ).on_conflict_do_nothing(index_elements=["sent_date"])
        await db.execute(stmt)
        await db.commit()
        logger.info("Broadcast reminder terkirim: %s", scheme["key"])

    return {"sent": ok, "scheme": scheme["key"], "judul": " / ".join(sk["judul"] for sk in pilih),
            "reason": None if ok else "Telegram belum di-set / gagal kirim"}
