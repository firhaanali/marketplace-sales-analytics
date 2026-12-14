"""Harga berlaku TikTok per produk: lapisan program + bukti dari pesanan nyata.

Dua sumber yang saling mengecek:
  1. Jadwal program (`promotions.synced_products`) → harga tiap lapisan dan mana
     yang aktif sekarang. Bila dua lapisan harga aktif bersamaan, TikTok tidak
     menyebut mana yang dipakai, diasumsikan yang TERMURAH, lalu diuji (2).
  2. Pesanan nyata (net_sales/qty pada jam pesanan) → apakah harga yang dibayar
     pembeli cocok dengan dugaan itu. Selisih besar = ada lapisan yang tidak
     terbaca API (Smart Growth, subsidi platform).

Fungsi di sini murni (tanpa DB) supaya bisa diuji; pemuatan data ada di
`api/harga_berlaku.py`.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from statistics import median
from typing import Any

POLA_SMART = re.compile(r"SmartAuto|_smart\s*$", re.I)

# Potongan dari voucher/koin yang masih dianggap "cocok" (net_sales sudah
# dikurangi voucher seller; Aster 109.900 → 103.900 = -5,5%).
TOLERANSI_PAS = 0.01
TOLERANSI_POTONGAN = 0.15
PESANAN_DIPAKAI = 5


def _tz(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _amt(obj: Any) -> float | None:
    try:
        v = float(((obj or {}).get("activity_price") or {}).get("amount"))
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def jenis_lapisan(tipe: str, nama: str) -> str:
    smart = bool(POLA_SMART.search(nama or ""))
    if tipe == "flash_sale":
        return "flash_smart" if smart else "flash"
    if tipe == "diskon":
        return "diskon_smart" if smart else "diskon_tetap"
    if tipe == "voucher":
        return "voucher"
    return "campaign_smart" if smart else "campaign"


def bangun_lapisan(promos: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for p in promos:
        jenis = jenis_lapisan(p["tipe"], p["nama"])
        for prod in p.get("synced_products") or []:
            if not isinstance(prod, dict):
                continue
            pid = str(prod.get("tiktok_product_id") or prod.get("product_id") or "")
            if not pid:
                continue
            harga_sku = {str(s.get("tiktok_sku_id")): _amt(s)
                         for s in (prod.get("skus") or [])
                         if s.get("tiktok_sku_id") and _amt(s)}
            lap = {
                "promo_id": p["id"], "nama": p["nama"], "jenis": jenis,
                "mulai": _tz(p["mulai_at"]), "berakhir": _tz(p["berakhir_at"]),
                "harga_produk": _amt(prod), "harga_sku": harga_sku,
                # Sudah dimatikan (DEACTIVATED / dinonaktifkan): tidak lagi berlaku,
                # tapi pesanan yang masuk sebelum itu memang dibayar dengan harganya.
                "nonaktif": bool(p.get("nonaktif")),
            }
            if jenis == "voucher":
                lap["potongan"] = prod.get("potongan") or p.get("diskon_nominal")
                lap["persen"] = p.get("diskon_pct")
                lap["min_belanja"] = p.get("min_belanja")
            out.setdefault(pid, []).append(lap)
    return out


def _aktif(lap: dict, t: datetime) -> bool:
    return bool(lap["mulai"] and lap["berakhir"] and lap["mulai"] <= t <= lap["berakhir"])


def harga_lapisan(lap: dict, sku_id: str | None) -> float | None:
    if sku_id and lap["harga_sku"].get(sku_id):
        return lap["harga_sku"][sku_id]
    if lap["harga_produk"]:
        return lap["harga_produk"]
    if lap["harga_sku"] and not sku_id:
        return min(lap["harga_sku"].values())
    return None


def harga_diharapkan(lapisan: list[dict], sku_id: str | None, dasar: float | None,
                     t: datetime) -> tuple[float | None, dict | None]:
    """Harga yang berlaku SEKARANG (pada waktu t): lapisan aktif termurah, kalau
    tidak ada maka harga dasar listing. Program yang sudah dimatikan diabaikan."""
    terbaik: tuple[float, dict] | None = None
    for lap in lapisan:
        if (lap["jenis"] in ("voucher", "campaign", "campaign_smart")
                or lap.get("nonaktif") or not _aktif(lap, t)):
            continue
        h = harga_lapisan(lap, sku_id)
        if h and (terbaik is None or h < terbaik[0]):
            terbaik = (h, lap)
    if terbaik:
        return terbaik
    return dasar, None


def klasifikasi(dibayar: float, diharapkan: float | None) -> str:
    if not diharapkan:
        return "tanpa_acuan"
    sisa = (diharapkan - dibayar) / diharapkan
    if abs(sisa) <= TOLERANSI_PAS:
        return "pas"
    if 0 < sisa <= TOLERANSI_POTONGAN:
        return "pas_potongan"
    if sisa > TOLERANSI_POTONGAN:
        return "lebih_murah"
    return "lebih_mahal"


def cocokkan_pesanan(lapisan: list[dict], sku_id: str | None, dasar: float | None,
                     t: datetime, dibayar: float) -> str:
    """Satu pesanan → apakah harga bayarnya cocok dengan lapisan yang aktif PADA
    JAMNYA (termasuk program yang kini sudah dimatikan).

    pas / pas_potongan   : cocok dengan lapisan TERMURAH (dugaan terbukti)
    bukan_termurah       : cocok dengan lapisan lain, padahal ada yang lebih murah
    lebih_murah          : di bawah semua lapisan → ada yang tidak terbaca
    lebih_mahal          : di atas semua lapisan
    tanpa_acuan          : tak ada harga apa pun sebagai pembanding
    """
    harga: list[float] = []
    for lap in lapisan:
        if lap["jenis"] in ("voucher", "campaign", "campaign_smart") or not _aktif(lap, t):
            continue
        h = harga_lapisan(lap, sku_id)
        if h:
            harga.append(h)
    if not harga and dasar:
        harga.append(dasar)
    if not harga:
        return "tanpa_acuan"
    termurah = min(harga)
    cocok = [h for h in harga if -TOLERANSI_PAS <= (h - dibayar) / h <= TOLERANSI_POTONGAN]
    if cocok:
        if termurah in cocok:
            return "pas" if klasifikasi(dibayar, termurah) == "pas" else "pas_potongan"
        return "bukan_termurah"
    return klasifikasi(dibayar, termurah)


def nilai_produk(lapisan: list[dict], sku_dasar: dict[str, float], pesanan: list[dict],
                 sekarang: datetime) -> dict:
    efektif: list[tuple[float, dict | None]] = []
    for sid, dasar in (sku_dasar or {None: None}).items():
        h, lap = harga_diharapkan(lapisan, sid, dasar, sekarang)
        if h:
            efektif.append((h, lap))
    harga_min = min((h for h, _ in efektif), default=None)
    harga_max = max((h for h, _ in efektif), default=None)
    menang = next((lap for h, lap in efektif if h == harga_min and lap), None)

    terakhir = sorted(pesanan, key=lambda x: x["waktu"], reverse=True)[:PESANAN_DIPAKAI]
    hitung: dict[str, int] = {}
    for o in terakhir:
        k = cocokkan_pesanan(lapisan, o.get("sku_id"),
                             (sku_dasar or {}).get(o.get("sku_id")), o["waktu"], o["harga"])
        hitung[k] = hitung.get(k, 0) + 1

    n = len(terakhir)
    if n == 0:
        kepastian = "perkiraan"
    else:
        cocok = hitung.get("pas", 0) + hitung.get("pas_potongan", 0)
        if cocok * 2 > n:
            kepastian = "terkonfirmasi"
        elif hitung.get("lebih_murah", 0) * 2 >= n:
            kepastian = "ada_lapisan_tersembunyi"
        elif (hitung.get("lebih_mahal", 0) + hitung.get("bukan_termurah", 0)) * 2 >= n:
            kepastian = "harga_belum_berlaku"
        else:
            kepastian = "campur"
    return {
        "harga_min": harga_min, "harga_max": harga_max, "menang": menang,
        "kepastian": kepastian, "n_pesanan": n, "rincian": hitung,
        "median_dibayar": round(median(o["harga"] for o in terakhir)) if terakhir else None,
        "pesanan_terakhir": terakhir[0]["waktu"] if terakhir else None,
    }


def catatan(lapisan: list[dict], sekarang: datetime) -> list[str]:
    out: list[str] = []
    aktif = [l for l in lapisan if _aktif(l, sekarang) and not l.get("nonaktif")]
    harga_aktif = [l for l in aktif if l["jenis"] in ("diskon_tetap", "diskon_smart", "flash", "flash_smart")]
    if len({l["jenis"] for l in harga_aktif if l["jenis"] in ("diskon_tetap", "flash")}) == 2:
        out.append("Diskon Tetap dan flash sale aktif bersamaan; diasumsikan harga termurah yang dipakai.")
    for l in aktif:
        if l["jenis"] in ("campaign_smart", "diskon_smart", "flash_smart"):
            out.append(f"Dipegang program TikTok “{l['nama'][:46]}”, produk ini tidak bisa masuk flash sale lain.")
        elif l["jenis"] == "campaign":
            out.append(f"Ikut campaign “{l['nama'][:46]}”.")
    return list(dict.fromkeys(out))
