from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from services.lazada_client import LazadaClient
from services.promotion_repo import cleanup_stale, upsert_promotion

logger = get_logger(__name__)

JENIS_VOUCHER = ("COLLECTIBLE_VOUCHER", "CODE_VOUCHER")
STATUS_BERJALAN = ("ONGOING", "NOT_START")


def _ambil(r: dict, *kunci):
    for k in kunci:
        v = r.get(k)
        if v not in (None, ""):
            return v
    return None


def _angka(v) -> float | None:
    try:
        x = float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return x or None


def _waktu(v) -> datetime | None:
    """Lazada memberi epoch milidetik (kadang string) atau teks 'YYYY-MM-DD HH:MM:SS'."""
    if v in (None, ""):
        return None
    try:
        n = int(v)
        return datetime.fromtimestamp(n / 1000 if n > 10**11 else n, tz=timezone.utc)
    except (TypeError, ValueError):
        pass
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(v)[:19], f).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def peta_voucher(r: dict, jenis: str) -> dict[str, Any] | None:
    vid = _ambil(r, "id", "voucher_id")
    mulai = _waktu(_ambil(r, "period_start_time", "start_time", "collect_start"))
    akhir = _waktu(_ambil(r, "period_end_time", "end_time"))
    if not vid or not mulai or not akhir:
        return None
    tipe_diskon = str(_ambil(r, "voucher_discount_type", "discount_type") or "").upper()
    persen = _angka(_ambil(r, "offering_percentage_discount_off", "discount_percentage"))
    nominal = _angka(_ambil(r, "offering_money_value_off", "discount_value", "money_value_off"))
    nama = str(_ambil(r, "voucher_name", "name") or f"Voucher {vid}")
    # Rekomendasi Voucher mengenali alat dari nama; voucher pengikut toko diberi penanda.
    # display_area nyata: REGULAR_CHANNEL, STORE_NEW_BUYER_ONLY, ... (probe 2026-11-15).
    area = f"{_ambil(r, 'display_area') or ''} {_ambil(r, 'voucher_type') or jenis}".upper()
    if "FOLLOW" in area and "pengikut" not in nama.lower():
        nama += " (Pengikut)"
    return {
        "external_id": f"voucher-{vid}", "source": "lazada", "marketplace": "lazada",
        "nama": nama, "tipe": "voucher",
        "diskon_pct": persen if "PERCENT" in tipe_diskon or (persen and not nominal) else None,
        "diskon_nominal": nominal if "PERCENT" not in tipe_diskon else None,
        "min_belanja": _angka(_ambil(r, "criteria_over_money", "min_order_amount")),
        "kuota_penggunaan": int(_angka(_ambil(r, "issued", "total_quantity")) or 0) or None,
        "batas_klaim_per_user": int(_angka(_ambil(r, "limit", "limit_per_customer")) or 0) or None,
        "mulai_at": mulai, "berakhir_at": akhir, "is_active": True,
        "keterangan": f"Auto-sync dari Lazada ({jenis}, status {_ambil(r, 'status') or '?'})",
    }


def peta_flexi(r: dict) -> dict[str, Any] | None:
    fid = _ambil(r, "id", "flexi_combo_id")
    mulai = _waktu(_ambil(r, "start_time", "period_start_time"))
    akhir = _waktu(_ambil(r, "end_time", "period_end_time"))
    if not fid or not mulai or not akhir:
        return None
    if str(_ambil(r, "status") or "").upper() in ("FINISH", "SUSPEND", "INACTIVE", "DELETED"):
        return None
    # discount_type "discount" = persen per jenjang (contoh nyata: ["5","6","7"] untuk beli 1/2/3).
    # Jenjang pertama = potongan yang didapat pembeli paling sedikit → dipakai untuk penilaian.
    jenjang = r.get("discount_value") or []
    persen = _angka(jenjang[0]) if jenjang and str(r.get("discount_type") or "").lower() == "discount" else None
    nama = str(_ambil(r, "name") or f"Flexi Combo {fid}")
    if "flexi" not in nama.lower() and "combo" not in nama.lower():
        nama += " (Flexi Combo)"
    return {
        "external_id": f"flexi-{fid}", "source": "lazada", "marketplace": "lazada",
        "nama": nama, "tipe": "voucher", "diskon_pct": persen,
        "kuota_penggunaan": int(_angka(r.get("order_numbers")) or 0) or None,
        "mulai_at": mulai, "berakhir_at": akhir, "is_active": True,
        "keterangan": f"Auto-sync dari Lazada (Flexi Combo, status {_ambil(r, 'status') or '?'})",
    }


async def sync_lazada_promotions(db: AsyncSession, shop_id: str) -> dict[str, Any]:
    client = await LazadaClient.from_db(db, shop_id)
    await db.commit()
    promos: list[dict] = []
    gagal: list[str] = []
    async with client:
        for jenis in JENIS_VOUCHER:
            for st in STATUS_BERJALAN:
                try:
                    async for r in client.iter_vouchers(jenis, st):
                        if (p := peta_voucher(r, jenis)):
                            promos.append(p)
                except Exception as e:  # satu jenis ditolak tidak menghentikan yang lain
                    gagal.append(f"{jenis}/{st}: {str(e)[:120]}")
        try:
            async for r in client.iter_flexicombo():
                if (p := peta_flexi(r)):
                    promos.append(p)
        except Exception as e:
            gagal.append(f"flexicombo: {str(e)[:120]}")

    unik = {p["external_id"]: p for p in promos}
    inserted = updated = 0
    for p in unik.values():
        hasil = await upsert_promotion(db, p)
        inserted += hasil == "inserted"
        updated += hasil == "updated"
    dihapus = await cleanup_stale(db, "lazada")
    await db.commit()
    if gagal:
        logger.warning("Lazada promo sync sebagian gagal: %s", "; ".join(gagal))
    logger.info("Lazada promo sync: +%d ~%d -%d", inserted, updated, dihapus)
    return {"ditemukan": len(unik), "inserted": inserted, "updated": updated,
            "stale_dihapus": dihapus, "gagal": gagal}
