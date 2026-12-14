from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from services import shop_health, stok_gudang
from services.telegram_notify import send_telegram_message
from services.merek import nama_model
from config import profil

logger = get_logger(__name__)

WIB = timezone(timedelta(hours=7))
MAX_TELEGRAM_CHARS = 3500

_last_sent_week: tuple[int, int] | None = None


def _clean_md(value: Any) -> str:
    raw = "" if value is None else str(value)
    return raw.translate(str.maketrans("", "", "_*`[]")).replace("\n", " ").strip()


def _make_check(key: str, title: str, value: Any, is_ok: bool, note: str) -> dict[str, Any]:
    return {
        "kunci": key,
        "judul": title,
        "status": "ok" if is_ok else "peringatan",
        "nilai": value,
        "catatan": note,
    }


# Nama metrik Shopee berisi garis bawah yang merusak Markdown Telegram — pakai label.
_LABEL_METRIK = {
    "non_fulfillment_rate": "pesanan tidak terpenuhi",
    "cancellation_rate": "pembatalan",
    "return_refund_rate": "retur",
    "preparation_time": "waktu proses",
    "response_rate": "respons chat",
    "pre_order_listing_rate": "listing pre-order",
    "shop_rating": "rating toko",
}


def _metrik_gagal(metrik: list[dict] | None) -> str:
    out = []
    for m in metrik or []:
        if m.get("lolos") is False:
            t = m.get("target") or {}
            label = _LABEL_METRIK.get(m.get("nama"), str(m.get("nama") or "?").replace("_", " "))
            out.append(f"{label} {m.get('nilai')} (target {t.get('comparator', '')}{t.get('value', '?')})")
    return ", ".join(out) or "-"


LISTING_BARU_HARI = 7


async def _listing_tiktok_bermasalah(db: AsyncSession, maks: int = 8) -> tuple[int, int, str]:
    """(baru, lama, nama yang baru). Listing yang diblokir TikTok tidak bisa dihapus seller,
    jadi yang sudah diberitahukan > LISTING_BARU_HARI lalu tidak lagi jadi peringatan."""
    from services.listing_health import _aman, bermasalah
    rows = await bermasalah(db, "tiktok")
    lama_sejak = (await db.execute(text("""
      select product_id, status from listing_issue_log
      where marketplace = 'tiktok' and notified_at < now() - make_interval(days => :h)
    """), {"h": LISTING_BARU_HARI})).all()
    lama = {(r.product_id, r.status) for r in lama_sejak}
    nama, n_baru = [], 0
    for r in rows:
        if (r["produk_id"], r["status"]) in lama:
            continue
        n_baru += 1
        n = nama_model(_aman(r["nama"]))[:28]
        if n not in nama:
            nama.append(n)
    sisa = f" +{len(nama) - maks} lagi" if len(nama) > maks else ""
    return n_baru, len(rows) - n_baru, ", ".join(nama[:maks]) + sisa


def hitung_ringkas(cek: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "ok": sum(1 for item in cek if item.get("status") == "ok"),
        "peringatan": sum(1 for item in cek if item.get("status") == "peringatan"),
    }


async def _scalar_int(db: AsyncSession, sql: str) -> int:
    val = (await db.execute(text(sql))).scalar()
    return int(val or 0)


async def jalankan_audit(db: AsyncSession) -> dict[str, Any]:
    checked_at = datetime.now(WIB)
    checks: list[dict[str, Any]] = []

    sql_checks = (
        (
            "fee_positif",
            "Fee bertanda positif",
            "SELECT COUNT(*) FROM clean_sales WHERE total_fees > 0",
            "Tidak ada baris clean_sales dengan total_fees > 0",
            "baris clean_sales memiliki total_fees > 0 (fee wajib negatif)",
        ),
        (
            "duplikat_order_item_key",
            "Duplikat order_item_key",
            (
                "SELECT COUNT(*) FROM ("
                "SELECT order_item_key FROM clean_sales "
                "GROUP BY order_item_key HAVING COUNT(*) > 1"
                ") dup"
            ),
            "Tidak ada order_item_key ganda",
            "order_item_key terduplikasi di clean_sales",
        ),
        (
            "settlement_status_tidak_lunas",
            "Settlement cair tetapi status bukan lunas",
            (
                "SELECT COUNT(*) FROM clean_sales "
                "WHERE settlement_amount > 0 "
                "AND COALESCE(settlement_status, '') <> 'lunas'"
            ),
            "Semua baris dengan settlement_amount > 0 berstatus lunas",
            "baris punya settlement_amount > 0 tetapi settlement_status bukan lunas",
        ),
        (
            "order_batal_status_salah",
            "Order batal salah settlement_status",
            (
                "SELECT COUNT(*) FROM clean_sales "
                "WHERE order_status ILIKE '%batal%' "
                "AND COALESCE(settlement_status, '') <> 'dibatalkan'"
            ),
            "Semua order batal berstatus settlement dibatalkan",
            "baris order batal tidak berstatus settlement dibatalkan",
        ),
        (
            "voucher_tiktok_kedaluwarsa_aktif",
            "Voucher TikTok kedaluwarsa masih aktif",
            (
                "SELECT COUNT(*) FROM promotions "
                "WHERE marketplace = 'tiktok' "
                "AND tipe = 'voucher' "
                "AND is_active = true "
                "AND berakhir_at < now()"
            ),
            "Tidak ada voucher TikTok aktif yang melewati berakhir_at",
            "voucher TikTok masih is_active=true padahal berakhir_at sudah lewat",
        ),
    )

    for key, title, query, ok_note, warn_suffix in sql_checks:
        try:
            count = await _scalar_int(db, query)
            is_ok = count == 0
            note = ok_note if is_ok else f"{count} {warn_suffix}"
            checks.append(_make_check(key, title, count, is_ok, note))
        except Exception as exc:
            await db.rollback()
            logger.warning("Audit SQL check %s failed: %s", key, exc)
            checks.append(
                _make_check(
                    key,
                    title,
                    None,
                    False,
                    f"Gagal memeriksa ({type(exc).__name__})",
                )
            )

    try:
        gudang_data = await stok_gudang.muat_produk(db, per_page=1)
        ringkasan_gudang = gudang_data.get("ringkasan") or {}

        belum_dihitung = int(ringkasan_gudang.get("belum_dihitung") or 0)
        checks.append(
            _make_check(
                "stok_sku_belum_dihitung",
                "SKU gudang belum dihitung",
                belum_dihitung,
                belum_dihitung == 0,
                "Semua SKU sudah punya opname"
                if belum_dihitung == 0
                else f"{belum_dihitung} SKU belum pernah opname di Stok Gudang",
            )
        )

        beda_kanal = int(ringkasan_gudang.get("beda_kanal") or 0)
        checks.append(
            _make_check(
                "stok_sku_selisih_kanal",
                "SKU gudang selisih dengan kanal",
                beda_kanal,
                beda_kanal == 0,
                "Stok tersedia gudang selaras dengan semua kanal aktif"
                if beda_kanal == 0
                else f"{beda_kanal} SKU memiliki selisih stok antara gudang dan kanal aktif",
            )
        )

        stok_minus = int(ringkasan_gudang.get("minus") or 0)
        checks.append(
            _make_check(
                "stok_sku_minus",
                "SKU gudang bernilai minus",
                stok_minus,
                stok_minus == 0,
                "Tidak ada SKU dengan stok fisik kurang dari pesanan terbuka"
                if stok_minus == 0
                else f"{stok_minus} SKU memiliki stok bersih minus (perlu hitung ulang)",
            )
        )
    except Exception as exc:
        await db.rollback()
        logger.warning("Audit stok_gudang check failed: %s", exc)
        checks.append(
            _make_check(
                "stok_gudang",
                "Ringkasan Stok Gudang",
                None,
                False,
                f"Gagal membaca ringkasan Stok Gudang ({type(exc).__name__})",
            )
        )

    try:
        kesehatan = await shop_health.ringkas(db)
        shopee_info = kesehatan.get("shopee")
        if shopee_info is None:
            checks.append(
                _make_check(
                    "kesehatan_toko_shopee",
                    "Metrik kesehatan toko Shopee gagal",
                    None,
                    False,
                    "Belum ada snapshot kesehatan toko Shopee",
                )
            )
        else:
            gagal_shopee = int(shopee_info.get("gagal") or 0)
            checks.append(
                _make_check(
                    "kesehatan_toko_shopee",
                    "Metrik kesehatan toko Shopee gagal",
                    gagal_shopee,
                    gagal_shopee == 0,
                    "Semua metrik kesehatan toko Shopee memenuhi target"
                    if gagal_shopee == 0
                    else f"{gagal_shopee} metrik di luar target: {_metrik_gagal(shopee_info.get('metrik'))}",
                )
            )

        baru, lama, nama = await _listing_tiktok_bermasalah(db)
        catatan_lama = f"{lama} listing lama diblokir TikTok (tidak bisa dihapus seller)" if lama else ""
        checks.append(
            _make_check(
                "listing_tiktok_bermasalah",
                "Listing TikTok baru dibekukan/ditolak",
                baru,
                baru == 0,
                f"{baru} baru: {nama}" + (f" · {catatan_lama}" if catatan_lama else "")
                if baru
                else catatan_lama or "Tidak ada listing TikTok berstatus FAILED/FREEZE/PLATFORM_DEACTIVATED",
            )
        )
    except Exception as exc:
        await db.rollback()
        logger.warning("Audit shop_health check failed: %s", exc)
        checks.append(
            _make_check(
                "kesehatan_toko",
                "Ringkasan kesehatan toko",
                None,
                False,
                f"Gagal membaca kesehatan toko ({type(exc).__name__})",
            )
        )

    return {
        "diperiksa_at": checked_at.isoformat(),
        "cek": checks,
        "ringkas": hitung_ringkas(checks),
    }


def _format_checked_at(raw_iso: Any) -> str:
    if isinstance(raw_iso, str) and raw_iso:
        try:
            dt = datetime.fromisoformat(raw_iso)
            return dt.astimezone(WIB).strftime("%d %b %Y %H:%M WIB")
        except ValueError:
            return _clean_md(raw_iso)[:32]
    return datetime.now(WIB).strftime("%d %b %Y %H:%M WIB")


def susun_pesan(hasil: dict[str, Any]) -> str:
    cek = list(hasil.get("cek") or [])
    ringkas = hasil.get("ringkas") or hitung_ringkas(cek)
    n_ok = int(ringkas.get("ok") or 0)
    n_warn = int(ringkas.get("peringatan") or 0)
    waktu = _format_checked_at(hasil.get("diperiksa_at"))

    if n_warn == 0:
        msg = f"✅ *Audit Mingguan {profil.NAMA_TOKO}* ({waktu}), semua ok ({n_ok} cek lolos)."
        return msg[:MAX_TELEGRAM_CHARS]

    warnings = [item for item in cek if item.get("status") == "peringatan"]
    if not warnings:
        msg = (
            f"⚠️ *Audit Mingguan {profil.NAMA_TOKO}*: {n_warn} peringatan, {n_ok} ok "
            f"({waktu})"
        )
        return msg[:MAX_TELEGRAM_CHARS]

    header_lines = [
        f"⚠️ *Audit Mingguan {profil.NAMA_TOKO}*: {n_warn} peringatan, {n_ok} ok",
        f"_Diperiksa: {waktu}_",
        "",
    ]
    body_lines: list[str] = []
    omitted = 0

    for idx, item in enumerate(warnings):
        judul = _clean_md(item.get("judul") or item.get("kunci") or "Cek")[:80]
        nilai = _clean_md(item.get("nilai"))[:40] or "-"
        catatan = _clean_md(item.get("catatan"))[:180]
        line = f"• *{judul}* (`{nilai}`), {catatan}" if catatan else f"• *{judul}* (`{nilai}`)"

        remaining_after = len(warnings) - idx - 1
        reserve_footer = f"\n\n_…dan {remaining_after + 1} peringatan lain dipotong._"
        candidate = "\n".join(header_lines + body_lines + [line])
        if len(candidate) + (len(reserve_footer) if remaining_after > 0 else 0) > MAX_TELEGRAM_CHARS:
            omitted = len(warnings) - idx
            break
        body_lines.append(line)

    if omitted > 0:
        body_lines.append("")
        body_lines.append(f"_…dan {omitted} peringatan lain dipotong._")

    result = "\n".join(header_lines + body_lines)
    return result[:MAX_TELEGRAM_CHARS]


def teks_polos(hasil: dict[str, Any]) -> str | None:
    """Email/push version: only when something needs a look; plain text, no Markdown."""
    cek = list(hasil.get("cek") or [])
    peringatan = [c for c in cek if c.get("status") == "peringatan"]
    if not peringatan:
        return None
    baris = [f"Audit mingguan menemukan {len(peringatan)} hal yang perlu dicek dari {len(cek)} pemeriksaan:"]
    for c in peringatan[:15]:
        judul = _clean_md(c.get("judul") or c.get("kunci") or "Cek")[:80]
        nilai = _clean_md(c.get("nilai"))[:40]
        catatan = _clean_md(c.get("catatan"))[:180]
        baris.append(f"• {judul}" + (f" ({nilai})" if nilai else "") + (f". {catatan}" if catatan else ""))
    if len(peringatan) > 15:
        baris.append(f"Dan {len(peringatan) - 15} lainnya.")
    baris.append("\nMinta Claude menindaklanjuti yang perlu.")
    return "\n".join(baris).replace(", ", ", ").replace("—", ",")


async def run_weekly_audit_if_due(
    db: AsyncSession,
    *,
    now: datetime | None = None,
    force: bool = False,
) -> dict[str, Any]:
    global _last_sent_week

    now_wib = (now or datetime.now(WIB)).astimezone(WIB)
    iso_week = now_wib.isocalendar()[:2]

    if not force:
        if now_wib.weekday() != 1 or now_wib.hour < 10:
            return {"sent": False, "reason": "bukan jadwal audit (Selasa >= 10:00 WIB)"}
        if _last_sent_week == iso_week:
            return {"sent": False, "reason": "sudah dikirim minggu ini"}
        from services.jadwal_harian import sudah_hari_ini
        if await sudah_hari_ini(db, "audit_mingguan", now_wib.date()):   # survives a redeploy on Tuesday
            _last_sent_week = iso_week
            return {"sent": False, "reason": "sudah dikirim minggu ini"}

    hasil = await jalankan_audit(db)
    pesan = susun_pesan(hasil)
    sent = await send_telegram_message(pesan)
    polos = teks_polos(hasil)
    if polos:
        # The owner does not read Telegram: warnings go by email and push too (nothing when all checks pass).
        from services import warta
        terkirim = await warta.kirim_email("Audit mingguan", polos, "/")
        sent = terkirim or await warta.kirim_push("Audit mingguan", polos, "/") > 0 or sent
    if sent and not force:
        _last_sent_week = iso_week
        from services.jadwal_harian import tandai
        await tandai(db, "audit_mingguan", now_wib.date())

    return {
        "sent": sent,
        "ringkas": hasil["ringkas"],
        "diperiksa_at": hasil["diperiksa_at"],
    }


# Detail per cek SQL. Kunci -> (filter WHERE, kolom pengelompok). Hanya fragmen
# tetap di sini yang pernah masuk SQL; kunci dari pemanggil tidak pernah
# disambung ke query.
_RINCIAN: dict[str, tuple[str, str]] = {
    "fee_positif": ("clean_sales", "total_fees > 0"),
    "settlement_status_tidak_lunas": (
        "clean_sales", "settlement_amount > 0 AND COALESCE(settlement_status, '') <> 'lunas'"),
    "order_batal_status_salah": (
        "clean_sales",
        "order_status ILIKE '%batal%' AND COALESCE(settlement_status, '') <> 'dibatalkan'"),
}


async def rincian_audit(db: AsyncSession, kunci: str, contoh: int = 8) -> dict[str, Any]:
    if kunci not in _RINCIAN:
        raise ValueError(f"kunci tidak dikenal: {kunci}")
    _, where = _RINCIAN[kunci]
    kelompok = (await db.execute(text(
        "SELECT marketplace, order_status, COALESCE(settlement_status, '(null)') AS settlement_status, "
        "COUNT(*) AS n, COUNT(DISTINCT order_id) AS order_unik, "
        "SUM(CASE WHEN COALESCE(settlement_amount, 0) <> 0 THEN 1 ELSE 0 END) AS ada_settlement, "
        "SUM(CASE WHEN COALESCE(total_fees, 0) <> 0 THEN 1 ELSE 0 END) AS ada_fee, "
        f"MIN(COALESCE(paid_time, created_at)) AS terlama, MAX(COALESCE(paid_time, created_at)) AS terbaru "
        f"FROM clean_sales WHERE {where} "
        "GROUP BY 1, 2, 3 ORDER BY n DESC LIMIT 40"))).all()
    baris = (await db.execute(text(
        "SELECT marketplace, order_id, order_status, settlement_status, settlement_amount, total_fees, "
        "COALESCE(paid_time, created_at) AS waktu "
        f"FROM clean_sales WHERE {where} ORDER BY waktu DESC LIMIT :n"), {"n": max(1, min(contoh, 30))})).all()

    def _iso(v):
        return v.isoformat() if v is not None else None

    return {
        "kunci": kunci,
        "kelompok": [{
            "marketplace": r.marketplace, "order_status": r.order_status,
            "settlement_status": r.settlement_status, "baris": int(r.n),
            "order_unik": int(r.order_unik), "ada_settlement": int(r.ada_settlement or 0),
            "ada_fee": int(r.ada_fee or 0), "terlama": _iso(r.terlama), "terbaru": _iso(r.terbaru),
        } for r in kelompok],
        "contoh": [{
            "marketplace": r.marketplace, "order_id": r.order_id, "order_status": r.order_status,
            "settlement_status": r.settlement_status,
            "settlement_amount": float(r.settlement_amount or 0),
            "total_fees": float(r.total_fees or 0), "waktu": _iso(r.waktu),
        } for r in baris],
    }
