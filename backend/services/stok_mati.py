"""
Laporan stok mati: berapa MODAL yang tertahan di barang yang tidak berputar, sudah
berapa lama, dan di harga berapa barang itu masih bisa dicairkan tanpa rugi.

Memakai `stok_efektif` (aturan proyek: satu definisi stok untuk semua fitur) dan
lantai harga yang sama dengan flash sale bertingkat (`shopee_promo.floor_tier`),
supaya saran di sini tidak bertentangan dengan harga yang dipasang otomasi.

Kategori dari penjualan 90 hari terakhir (pesanan non-batal, non-palsu):
  mati   = 0 unit         — modal tidak berputar sama sekali
  lambat = 1..2 unit      — 1 pesanan per kuartal itu noise, bukan perputaran
Selain itu produk dianggap berputar dan tidak masuk laporan.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.settings import settings
from services.hpp_lookup import get_hpp_bulk
from services.shopee_promo import floor_tier, harga_minimum
from services.stock_sync import kunci_produk
from services.stok_efektif import kecepatan, muat, terakhir_terjual

HARI_JENDELA = 90
AMBANG_LAMBAT = 3      # <3 unit dalam 90 hari = belum berputar


def kategori(terjual90: float) -> str | None:
    if terjual90 <= 0:
        return "mati"
    if terjual90 < AMBANG_LAMBAT:
        return "lambat"
    return None


def umur_bucket(hari: int | None) -> str:
    if hari is None:
        return "belum_pernah_laku"
    if hari < 90:
        return "<90"
    if hari < 180:
        return "90-180"
    if hari < 365:
        return "180-365"
    return ">365"


def saran_cairkan(hpp: float | None, tier: str) -> dict:
    if not hpp:
        return {"catatan": "HPP kosong: harga cairkan tidak bisa dihitung"}
    from services.harga_tangga import FEE_LAZADA
    fs, ft, fl = float(settings.FLASH_FEE_RATE_SHOPEE), float(settings.FLASH_FEE_RATE_TIKTOK), FEE_LAZADA
    return {
        "shopee": round(floor_tier(hpp, fs, tier) or 0),
        "tiktok": round(floor_tier(hpp, ft, tier) or 0),
        "lazada": round(floor_tier(hpp, fl, tier) or 0),
        # titik impas murni: HPP + fee, tanpa laba. Di bawah ini setiap unit yang laku RUGI.
        "impas_shopee": round(harga_minimum(hpp, fs, 0.0, 0.0) or 0),
        "impas_tiktok": round(harga_minimum(hpp, ft, 0.0, 0.0) or 0),
        "impas_lazada": round(harga_minimum(hpp, fl, 0.0, 0.0) or 0),
        "laba_min_pcs": settings.FLASH_LABA_MIN_MATI if tier == "mati" else settings.FLASH_LABA_MIN_LAMBAT,
    }


def potong_rugi(unit: int, modal: float, kas: float) -> dict:
    return {"unit": unit, "modal": round(modal), "kas_kembali": round(kas), "rugi": round(modal - kas)}


async def _harga_shopee(db: AsyncSession) -> dict[str, float]:
    """Harga etalase Shopee terakhir per SKU (huruf kecil). TikTok sengaja tidak dipakai:
    harga listing TikTok adalah harga coret, bukan harga yang dibayar pembeli."""
    rows = (await db.execute(text("""
        select lower(seller_sku) sku, min(price) harga from (
          select distinct on (shopee_model_id) seller_sku, price
          from shopee_stock_snapshot where price > 0 and seller_sku is not null
          order by shopee_model_id, fetched_at desc
        ) x group by 1
    """))).all()
    return {r.sku: float(r.harga) for r in rows}


async def laporan(db: AsyncSession, limit: int = 100) -> dict:
    stok, _label = await muat(db)
    harga_sp = await _harga_shopee(db)
    fee_sp = float(settings.FLASH_FEE_RATE_SHOPEE)
    kec = await kecepatan(db, HARI_JENDELA)
    terakhir = await terakhir_terjual(db)
    now = datetime.now(timezone.utc)
    hari_ini = date.today()

    punya_stok = {k: s for k, s in stok.items() if s.stok and s.stok > 0}
    hpp_map = await get_hpp_bulk(db, [(s.tampil, hari_ini) for s in punya_stok.values()])

    produk: dict[str, dict] = {}
    hpp_kosong = 0
    for k, s in punya_stok.items():
        # dibulatkan: 3 unit/90 hari dihitung 2,9999… oleh pecahan 30/90 dan salah masuk 'lambat'
        terjual90 = round(kec.get(k, 0.0) * (HARI_JENDELA / 30.0), 4)
        kat = kategori(terjual90)
        if kat is None:
            continue
        hpp = hpp_map.get((s.tampil, hari_ini))
        hpp = float(hpp) if hpp else None
        if hpp is None:
            hpp_kosong += 1
        t = terakhir.get(k)
        hari = (now - t).days if t else None

        kp = kunci_produk(s.tampil, s.nama) or k
        p = produk.setdefault(kp, {"kunci": kp, "nama": s.nama or s.tampil, "unit": 0, "modal": 0.0,
                                   "modal_tanpa_hpp_unit": 0, "sku": 0, "terjual90": 0.0,
                                   "hari_terakhir_laku": None, "tier": "mati", "hpp_maks": 0.0,
                                   "kanal": {}, "pr_unit": 0, "pr_modal": 0.0, "pr_kas": 0.0})
        p["unit"] += s.stok
        p["sku"] += 1
        p["terjual90"] += terjual90
        if hpp:
            p["modal"] += hpp * s.stok
            p["hpp_maks"] = max(p["hpp_maks"], hpp)
            # harga etalase Shopee di bawah lantai laba tipis → tak bisa dicairkan dengan laba
            hs = harga_sp.get(k)
            lantai = floor_tier(hpp, fee_sp, kat)
            if hs and lantai and hs < lantai:
                p["pr_unit"] += s.stok
                p["pr_modal"] += hpp * s.stok
                p["pr_kas"] += hs * (1 - fee_sp) * s.stok
        else:
            p["modal_tanpa_hpp_unit"] += s.stok
        if hari is not None:
            p["hari_terakhir_laku"] = hari if p["hari_terakhir_laku"] is None else min(p["hari_terakhir_laku"], hari)
        if kat == "lambat":
            p["tier"] = "lambat"
        for mp, jml in (s.per_mp or {}).items():
            p["kanal"][mp] = p["kanal"].get(mp, 0) + int(jml)

    daftar = []
    for p in produk.values():
        p["terjual90"] = round(p["terjual90"], 1)
        p["modal"] = round(p["modal"])
        p["umur"] = umur_bucket(p["hari_terakhir_laku"])
        p["saran"] = saran_cairkan(p["hpp_maks"] or None, p["tier"])
        p["potong_rugi"] = (potong_rugi(p["pr_unit"], p["pr_modal"], p["pr_kas"])
                            if p["pr_unit"] and p["pr_modal"] > p["pr_kas"] else None)
        for k in ("pr_unit", "pr_modal", "pr_kas"):
            del p[k]
        daftar.append(p)
    daftar.sort(key=lambda x: -x["modal"])

    ringkas = {"modal_tertahan": sum(p["modal"] for p in daftar), "produk": len(daftar),
               "unit": sum(p["unit"] for p in daftar), "sku_tanpa_hpp": hpp_kosong,
               "per_umur": {}, "per_tier": {"mati": 0, "lambat": 0},
               "potong_rugi": {"produk": 0, "modal": 0, "kas_kembali": 0, "rugi": 0}}
    for p in daftar:
        b = ringkas["per_umur"].setdefault(p["umur"], {"produk": 0, "modal": 0})
        b["produk"] += 1
        b["modal"] += p["modal"]
        ringkas["per_tier"][p["tier"]] += p["modal"]
        if p["potong_rugi"]:
            pr = ringkas["potong_rugi"]
            pr["produk"] += 1
            for f in ("modal", "kas_kembali", "rugi"):
                pr[f] += p["potong_rugi"][f]
    return {"ringkasan": ringkas, "produk": daftar[:limit], "total_produk": len(daftar),
            "jendela_hari": HARI_JENDELA}
