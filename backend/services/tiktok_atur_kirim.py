"""Atur pengiriman paket TikTok (Ship Package) — logika murni; panggilan API ada di api/tiktok_write.py.

Metode serah-terima SELALU jemput (PICKUP), keputusan user 2026-11-04. Menulis ke TikTok:
menerbitkan resi dan tidak bisa dibatalkan dengan mudah, jadi dijaga token konfirmasi
yang mengikat paket + statusnya + metode (berubah = ditolak).
"""
import hashlib
import hmac

from config.settings import settings

METODE = "PICKUP"
STATUS_BOLEH = "TO_FULFILL"
# Pre-order punya batas kirim jauh di depan; mengaturnya sebelum barang siap berarti
# kurir menjemput paket kosong. Lebih dari ini dianggap pre-order dan butuh persetujuan eksplisit.
AMBANG_PREORDER_HARI = 7


def sidik(package_id: str, status: str, metode: str = METODE) -> str:
    pesan = f"{package_id}|{status}|{metode}".encode()
    return hmac.new(settings.JWT_SECRET.encode(), pesan, hashlib.sha256).hexdigest()[:20]


def evaluasi(package_status: str | None, batas_kirim_ts: int | None, sekarang_ts: int) -> dict:
    alasan = None
    if package_status != STATUS_BOLEH:
        alasan = f"Status paket {package_status or '?'}, hanya {STATUS_BOLEH} yang bisa diatur."
    hari_ke_batas = None
    if batas_kirim_ts:
        hari_ke_batas = round((batas_kirim_ts - sekarang_ts) / 86400, 1)
    preorder = hari_ke_batas is not None and hari_ke_batas > AMBANG_PREORDER_HARI
    return {"dapat_diatur": alasan is None, "alasan_tolak": alasan,
            "preorder_dugaan": preorder, "hari_ke_batas_kirim": hari_ke_batas}
