"""
Usulan aksi yang menunggu persetujuan manusia lewat tombol Telegram.

Prinsip (lihat roadmap Peluang Penjualan): agen boleh mendeteksi dan mengusulkan,
tetapi aksi yang menyentuh uang/toko hanya jalan setelah satu ketukan manusia.
Karena itu:
- keputusan dicatat SEKALI lewat UPDATE bersyarat (status 'menunggu' + belum
  kedaluwarsa) — ketukan ganda atau ketukan terlambat tidak mengeksekusi apa pun;
- yang dieksekusi adalah PAYLOAD tersimpan di baris usulan, bukan teks dari
  Telegram (callback_data hanya membawa id dan keputusan);
- eksekutor didaftarkan per `jenis`; jenis tanpa eksekutor berakhir 'gagal',
  bukan diam-diam dianggap berhasil.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from datetime import timedelta, timezone
from typing import Any, Awaitable, Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings

logger = get_logger(__name__)

WIB = timezone(timedelta(hours=7))

MENUNGGU, DISETUJUI, DITOLAK, KEDALUWARSA, GAGAL, SELESAI = (
    "menunggu", "disetujui", "ditolak", "kedaluwarsa", "gagal", "selesai")

_CALLBACK_RE = re.compile(r"^aksi:(\d{1,18}):(y|n)$")

Eksekutor = Callable[[AsyncSession, dict], Awaitable[dict]]


async def _eksekutor_uji(db: AsyncSession, usulan: dict) -> dict:
    return {"catatan": "usulan uji, tidak ada efek ke toko"}


# Jenis -> eksekutor. Hanya 'uji' yang ada; eksekutor uang didaftarkan saat
# masing-masing sudah direview (preview ulang + guard HPP/fee di dalamnya).
EKSEKUTOR: dict[str, Eksekutor] = {"uji": _eksekutor_uji}


def rugi_disengaja(*teks: str | None) -> bool:
    kata = [k.strip().lower() for k in settings.HARGA_RUGI_DISENGAJA.split(",") if k.strip()]
    gabung = " ".join(t or "" for t in teks).lower()
    return any(re.search(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", gabung) for k in kata)


def sidik_payload(jenis: str, marketplace: str | None, payload: dict) -> str:
    isi = json.dumps([jenis, marketplace or "", payload], sort_keys=True, default=str)
    return hashlib.sha256(isi.encode()).hexdigest()[:32]


def buat_callback(usulan_id: int, setuju: bool) -> str:
    return f"aksi:{usulan_id}:{'y' if setuju else 'n'}"


def baca_callback(data: str | None) -> tuple[int, bool] | None:
    m = _CALLBACK_RE.match(data or "")
    return (int(m.group(1)), m.group(2) == "y") if m else None


def secret_valid(header: str | None) -> bool:
    esperado = settings.TELEGRAM_WEBHOOK_SECRET or ""
    if not esperado or not header:
        return False
    return hmac.compare_digest(header.encode(), esperado.encode())


def chat_diizinkan(chat_id: Any) -> bool:
    return bool(settings.TELEGRAM_CHAT_ID) and str(chat_id) == str(settings.TELEGRAM_CHAT_ID)


def susun_pesan(usulan: dict) -> str:
    kedaluwarsa = usulan["kedaluwarsa_at"]
    batas = kedaluwarsa.astimezone(WIB).strftime("%d/%m %H:%M")
    return (f"Usulan #{usulan['id']}, {usulan['jenis']}"
            f"{' (' + usulan['marketplace'] + ')' if usulan.get('marketplace') else ''}\n\n"
            f"{usulan['ringkasan']}\n\nBerlaku sampai {batas} WIB. Tidak ada yang berjalan sebelum kamu menyetujui.")


async def buat_usulan(db: AsyncSession, *, jenis: str, payload: dict, ringkasan: str,
                      marketplace: str | None = None, shop_id: str | None = None,
                      ttl_menit: int = 120) -> int | None:
    sidik = sidik_payload(jenis, marketplace, payload)
    # Usulan lama yang sudah lewat batas harus lepas dulu; kalau tidak, indeks unik
    # 'menunggu' memblokir usulan identik berikutnya selamanya.
    await kedaluwarsakan(db)
    row = (await db.execute(text("""
        INSERT INTO aksi_usulan (kedaluwarsa_at, jenis, marketplace, shop_id, payload, ringkasan, sidik)
        VALUES (now() + make_interval(mins => :ttl), :jenis, :mp, :shop, CAST(:payload AS jsonb), :ringkasan, :sidik)
        ON CONFLICT (sidik) WHERE status = 'menunggu' DO NOTHING
        RETURNING id
    """), {"ttl": ttl_menit, "jenis": jenis, "mp": marketplace, "shop": shop_id,
           "payload": json.dumps(payload, default=str), "ringkasan": ringkasan,
           "sidik": sidik})).first()
    await db.commit()
    return int(row.id) if row else None


async def catat_pesan_telegram(db: AsyncSession, usulan_id: int, message_id: int) -> None:
    await db.execute(text("UPDATE aksi_usulan SET telegram_message_id = :m WHERE id = :i"),
                     {"m": message_id, "i": usulan_id})
    await db.commit()


async def putuskan(db: AsyncSession, usulan_id: int, setuju: bool, oleh: str) -> dict | None:
    """Pindahkan usulan dari 'menunggu' ke keputusan — SEKALI saja, atomik.

    None = tidak ada usulan yang berstatus 'menunggu' dan belum kedaluwarsa
    (sudah diputuskan, kedaluwarsa, atau tidak ada)."""
    row = (await db.execute(text("""
        UPDATE aksi_usulan
           SET status = :st, diputuskan_at = now(), diputuskan_oleh = :oleh
         WHERE id = :id AND status = 'menunggu' AND kedaluwarsa_at > now()
     RETURNING id, jenis, marketplace, shop_id, payload, ringkasan
    """), {"st": DISETUJUI if setuju else DITOLAK, "oleh": oleh, "id": usulan_id})).first()
    await db.commit()
    if not row:
        return None
    return {"id": row.id, "jenis": row.jenis, "marketplace": row.marketplace,
            "shop_id": row.shop_id, "payload": row.payload, "ringkasan": row.ringkasan}


async def jalankan(db: AsyncSession, usulan: dict) -> dict:
    fungsi = EKSEKUTOR.get(usulan["jenis"])
    if fungsi is None:
        status, hasil = GAGAL, {"galat": f"belum ada eksekutor untuk jenis '{usulan['jenis']}'"}
    else:
        try:
            status, hasil = SELESAI, await fungsi(db, usulan)
        except Exception as e:
            logger.exception("Eksekusi usulan #%s gagal", usulan["id"])
            status, hasil = GAGAL, {"galat": f"{type(e).__name__}: {str(e)[:200]}"}
    await db.execute(text("UPDATE aksi_usulan SET status = :st, hasil = CAST(:h AS jsonb) WHERE id = :id"),
                     {"st": status, "h": json.dumps(hasil, default=str), "id": usulan["id"]})
    await db.commit()
    return {"status": status, "hasil": hasil}


async def kedaluwarsakan(db: AsyncSession) -> int:
    res = await db.execute(text(
        "UPDATE aksi_usulan SET status = 'kedaluwarsa' WHERE status = 'menunggu' AND kedaluwarsa_at <= now()"))
    await db.commit()
    return res.rowcount or 0


async def baru_ditolak(db: AsyncSession, jenis: str, kunci: str, nilai: str, hari: int = 14) -> bool:
    row = (await db.execute(text(
        "SELECT 1 FROM aksi_usulan WHERE jenis = :j AND payload->>:k = :v AND status = 'ditolak' "
        "AND diputuskan_at > now() - make_interval(days => :h) LIMIT 1"),
        {"j": jenis, "k": kunci, "v": str(nilai), "h": hari})).first()
    return row is not None


async def pernah_diusulkan(db: AsyncSession, jenis: str, kunci: str, nilai: str, hari: int) -> bool:
    """True if a proposal for this target was made within `hari` days, whatever happened to it
    (expired or failed ones excluded: those never reached a decision on the merits)."""
    row = (await db.execute(text(
        "SELECT 1 FROM aksi_usulan WHERE jenis = :j AND payload->>:k = :v "
        "AND status NOT IN ('kedaluwarsa', 'gagal') "
        "AND dibuat_at > now() - make_interval(days => :h) LIMIT 1"),
        {"j": jenis, "k": kunci, "v": str(nilai), "h": hari})).first()
    return row is not None


async def daftar_menunggu(db: AsyncSession) -> list[dict]:
    rows = (await db.execute(text(
        "SELECT id, jenis, marketplace, ringkasan, kedaluwarsa_at FROM aksi_usulan "
        "WHERE status = 'menunggu' AND kedaluwarsa_at > now() ORDER BY id"))).all()
    return [{"id": r.id, "jenis": r.jenis, "marketplace": r.marketplace, "ringkasan": r.ringkasan,
             "kedaluwarsa_at": r.kedaluwarsa_at} for r in rows]
