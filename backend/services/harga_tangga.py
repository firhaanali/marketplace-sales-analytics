"""Tangga harga Lazada ("harga umpan").

Mulai dari harga umpan (harga TikTok), naik satu tangga tiap N unit terjual di Lazada, turun satu
tangga bila sepi. SEMUA angka dihitung kode (bukan LLM); LLM hanya merangkum laporannya.

Penjaga: tidak pernah di bawah impas (+margin minimal), tidak melewati harga TikTok + batas persen,
tidak melewati harga coret, satu perubahan per produk per hari, stok harus ada, SellerSku harus
unik & aktif, dan setelah menulis harga DIBACA ULANG dari Lazada. Bawaan: hanya laporan
(HARGA_TANGGA_AKTIF=false).
"""
from __future__ import annotations

import hashlib
import math
from datetime import datetime, timedelta, timezone

from config.logging_config import get_logger
from config.settings import settings

logger = get_logger(__name__)

FEE_LAZADA = 0.17
MARGIN_MIN = 1.05        # harga ≥ HPP/(1-fee) × 1,05
_terakhir: str | None = None


def bulatkan_terdekat(x: float) -> int:
    """Akhiran …900 terdekat (mis. 157.395 → 156.900; 164.890 → 164.900). Terdekat, bukan selalu ke atas,
    supaya tangga teratas tidak melewati batas atasnya hanya karena pembulatan."""
    return int(math.floor((x + 100) / 1000.0 + 0.5) * 1000 - 100)


def harga_tangga(umpan: float, rung: int, pct: float | None = None) -> int:
    pct = settings.HARGA_TANGGA_NAIK_PCT if pct is None else pct
    if rung <= 0:
        return int(round(umpan))
    return bulatkan_terdekat(umpan * (1 + pct / 100.0 * rung))


def batas_atas(tiktok: float | None, coret: float | None) -> float | None:
    kandidat = []
    if tiktok:
        kandidat.append(tiktok * (1 + settings.HARGA_TANGGA_BATAS_TIKTOK_PCT / 100.0))
    if coret:
        kandidat.append(float(coret))
    return min(kandidat) if kandidat else None


def putuskan(*, rung: int, umpan: float, sekarang: float, terjual: int, hari: float,
             tiktok: float | None, coret: float | None, hpp: float | None, stok: int) -> dict:
    maks = settings.HARGA_TANGGA_MAKS
    atas = batas_atas(tiktok, coret)
    lantai = (hpp / (1 - FEE_LAZADA) * MARGIN_MIN) if hpp else None
    if stok <= 0:
        return {"aksi": "tahan", "rung": rung, "harga": sekarang, "alasan": "stok 0"}

    # Harga sekarang di atas batas (mis. harga TikTok turun) → turunkan ke batas, apa pun penjualannya.
    if atas and sekarang > atas:
        r = max([i for i in range(0, rung + 1) if harga_tangga(umpan, i) <= atas] or [0])
        harga = min(harga_tangga(umpan, r), int(atas))
        return {"aksi": "turun", "rung": r, "harga": harga,
                "alasan": f"melewati batas atas {int(atas):,} (TikTok +{settings.HARGA_TANGGA_BATAS_TIKTOK_PCT:g}%)"}

    if rung < maks and terjual >= settings.HARGA_TANGGA_UNIT:
        harga = harga_tangga(umpan, rung + 1)
        if atas and harga > atas:
            return {"aksi": "tahan", "rung": rung, "harga": sekarang,
                    "alasan": f"tangga berikutnya {harga:,} melewati batas atas {int(atas):,}"}
        if lantai and harga < lantai:
            return {"aksi": "tahan", "rung": rung, "harga": sekarang, "alasan": "di bawah lantai margin"}
        return {"aksi": "naik", "rung": rung + 1, "harga": harga,
                "alasan": f"terjual {terjual} ≥ {settings.HARGA_TANGGA_UNIT} unit"}

    if rung > 0 and terjual == 0 and hari >= settings.HARGA_TANGGA_TURUN_HARI:
        harga = harga_tangga(umpan, rung - 1)
        if lantai and harga < lantai:
            return {"aksi": "tahan", "rung": rung, "harga": sekarang, "alasan": "di bawah lantai margin"}
        return {"aksi": "turun", "rung": rung - 1, "harga": harga,
                "alasan": f"tanpa penjualan {hari:.0f} hari"}

    return {"aksi": "tahan", "rung": rung, "harga": sekarang,
            "alasan": f"terjual {terjual}/{settings.HARGA_TANGGA_UNIT}"}


async def _kumpulkan(db, produk: list[str]) -> dict[str, dict]:
    from sqlalchemy import select
    from api.harga_berlaku import harga_berlaku
    from models.models import LazadaStockSnapshot, TikTokStockSnapshot
    from services.hpp_lookup import get_hpp_bulk
    from services.harga_pantau import reguler_tiktok
    from services.lazada_publish import _kunci

    rows = (await db.execute(select(LazadaStockSnapshot).where(
        LazadaStockSnapshot.status.ilike("active"), LazadaStockSnapshot.seller_sku.isnot(None),
        LazadaStockSnapshot.price.isnot(None)))).scalars().all()
    hari = datetime.now(timezone.utc).date()
    hpp = await get_hpp_bulk(db, [(r.seller_sku, hari) for r in rows], marketplace="lazada")
    hb = await harga_berlaku(db)
    reg = {str(p["produk_id"]): reguler_tiktok(p) for p in (hb.get("produk") or [])}
    snap = (await db.execute(select(TikTokStockSnapshot.seller_sku, TikTokStockSnapshot.tiktok_product_id)
                             .where(TikTokStockSnapshot.status == "ACTIVATE"))).all()
    tiktok = {}
    for sku, pid in snap:
        k = _kunci(sku)
        if k and reg.get(str(pid)):
            tiktok[k] = reg[str(pid)]

    data: dict[str, dict] = {}
    for r in rows:
        k = _kunci(r.seller_sku)
        if k not in produk:
            continue
        g = data.setdefault(k, {"skus": [], "stok": 0, "coret": 0.0, "eff": set(), "hpp": None,
                                "tiktok": tiktok.get(k), "ganda": set(), "item_ids": set()})
        if r.seller_sku in {x.seller_sku for x in g["skus"]}:
            g["ganda"].add(r.seller_sku)
        g["skus"].append(r)
        g["stok"] += int(r.stock_available or 0)
        g["coret"] = max(g["coret"], float(r.price))
        g["eff"].add(float(r.original_price or r.price))
        g["item_ids"].add(str(r.lazada_item_id))
        h = hpp.get((r.seller_sku, hari))
        if h:
            g["hpp"] = max(g["hpp"] or 0, float(h))
    return data


async def _terjual_sejak(db, produk: str, sejak) -> int:
    from sqlalchemy import func, select
    from models.models import CleanSales
    from services.lazada_publish import _kunci
    from services.status_pesanan import STATUS_BUCKET

    waktu = func.coalesce(CleanSales.paid_time, CleanSales.created_at)
    rows = (await db.execute(select(CleanSales.seller_sku, CleanSales.quantity).where(
        CleanSales.marketplace == "lazada", CleanSales.is_fake_order == False,  # noqa: E712
        STATUS_BUCKET != "dibatalkan", waktu >= sejak))).all()
    return sum(int(q or 0) for sku, q in rows if _kunci(sku) == produk)


async def _tulis_harga(db, g: dict, harga: int) -> dict:
    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()
    hari = datetime.now(timezone.utc).date()
    items = [{"sku_id": r.lazada_sku_id, "sale_price": int(harga),
              "sale_start": hari.strftime("%Y-%m-%d"), "sale_end": (hari + timedelta(days=365)).strftime("%Y-%m-%d")}
             for r in g["skus"]]
    async with client:
        await client.update_price_quantity(items)
        benar = total = 0
        for iid in g["item_ids"]:
            d = await client._request("/product/item/get", {"item_id": iid})
            for sk in ((d or {}).get("data") or {}).get("skus") or []:
                if str(sk.get("SellerSku")) in {r.seller_sku for r in g["skus"]}:
                    total += 1
                    try:
                        benar += int(float(sk.get("special_price") or 0)) == int(harga)
                    except (TypeError, ValueError):
                        pass
    return {"terbaca_benar": benar, "dari": total, "terverifikasi": total > 0 and benar == total}


async def jalankan(db, kabari: bool = True, pakai_llm: bool = True, terapkan: bool | None = None) -> dict:
    """Satu putaran tangga. `terapkan` default mengikuti HARGA_TANGGA_AKTIF (bawaan false = laporan saja)."""
    global _terakhir
    from sqlalchemy import text
    from services.audit_service import log_action

    live = settings.HARGA_TANGGA_AKTIF if terapkan is None else terapkan
    produk = [x.strip().lower() for x in settings.HARGA_TANGGA_PRODUK.split(",") if x.strip()]
    data = await _kumpulkan(db, produk)
    now = datetime.now(timezone.utc)
    laporan = []
    for k in produk:
        g = data.get(k)
        if not g or not g["skus"]:
            laporan.append({"produk": k, "aksi": "lewati", "alasan": "tidak ada listing Lazada aktif"})
            continue
        if g["ganda"]:
            laporan.append({"produk": k, "aksi": "lewati", "alasan": "SellerSku ganda di listing aktif"})
            continue
        sekarang = min(g["eff"])
        if len(g["eff"]) > 1:
            laporan.append({"produk": k, "aksi": "lewati", "alasan": f"harga tampil tidak seragam {sorted(g['eff'])}"})
            continue
        st = (await db.execute(text("select rung, harga_umpan, harga_sekarang, sejak from harga_tangga where produk=:p"),
                               {"p": k})).first()
        if not st:
            await db.execute(text("insert into harga_tangga (produk, rung, harga_umpan, harga_sekarang) "
                                  "values (:p, 0, :u, :u)"), {"p": k, "u": sekarang})
            await db.commit()
            laporan.append({"produk": k, "aksi": "mulai", "harga": sekarang, "alasan": "harga umpan dicatat"})
            continue
        rung, umpan, tercatat, sejak = int(st.rung), float(st.harga_umpan), float(st.harga_sekarang), st.sejak
        if abs(tercatat - sekarang) > 1:      # harga diubah di luar sistem → catat ulang sebagai titik awal
            await db.execute(text("update harga_tangga set harga_sekarang=:h, sejak=now(), diubah_at=now() where produk=:p"),
                             {"p": k, "h": sekarang})
            await db.commit()
            laporan.append({"produk": k, "aksi": "sinkron", "harga": sekarang,
                            "alasan": f"harga diubah di luar sistem ({tercatat:,.0f} → {sekarang:,.0f})"})
            continue
        terjual = await _terjual_sejak(db, k, sejak)
        hari = (now - sejak).total_seconds() / 86400
        d = putuskan(rung=rung, umpan=umpan, sekarang=sekarang, terjual=terjual, hari=hari,
                     tiktok=g["tiktok"], coret=g["coret"], hpp=g["hpp"], stok=g["stok"])
        item = {"produk": k, "rung": rung, "harga_sekarang": sekarang, "terjual": terjual, "hari": round(hari, 1),
                "tiktok": g["tiktok"], **{kk: d[kk] for kk in ("aksi", "alasan")}, "harga_baru": d["harga"]}
        if d["aksi"] in ("naik", "turun") and live:
            try:
                v = await _tulis_harga(db, g, d["harga"])
            except Exception as e:  # noqa: BLE001
                item["galat"] = type(e).__name__
                laporan.append(item)
                continue
            item["verifikasi"] = v
            if v["terverifikasi"]:
                await db.execute(text("update harga_tangga set rung=:r, harga_sekarang=:h, sejak=now(), diubah_at=now() "
                                      "where produk=:p"), {"p": k, "r": d["rung"], "h": d["harga"]})
                await log_action(db, user=None, action="LAZADA_HARGA_TANGGA", resource_type="lazada_harga",
                                 resource_id=k, detail=item, ip_address=None)
                await db.commit()
        laporan.append(item)

    berubah = [x for x in laporan if x.get("aksi") in ("naik", "turun")]
    ringkasan = None
    if berubah and pakai_llm:
        from services.llm import ringkas
        ringkasan = await ringkas(
            "Kamu merangkum perubahan harga bertahap untuk owner toko fashion. Gunakan HANYA angka yang diberikan; "
            "jangan menghitung ulang. Bahasa Indonesia, maksimal 3 kalimat.",
            "\n".join(f"{x['produk']}: {x['aksi']} {x['harga_sekarang']:,.0f} → {x['harga_baru']:,.0f} ({x['alasan']})"
                      for x in berubah))
    sidik = hashlib.sha1("|".join(f"{x['produk']}:{x['aksi']}:{x.get('harga_baru')}" for x in berubah).encode()).hexdigest()
    terkirim = False
    if kabari and berubah and sidik != _terakhir:
        from services.telegram_notify import send_telegram_message
        mode = "DITERAPKAN" if live else "ANDAI DITERAPKAN (mode laporan, belum menulis ke toko)"
        teks = f"Tangga harga Lazada: {mode}\n" + (f"{ringkasan}\n\n" if ringkasan else "") + "\n".join(
            f"• {x['produk'].title()}: {x['aksi']} {x['harga_sekarang']:,.0f} → {x['harga_baru']:,.0f} ({x['alasan']})"
            for x in berubah)
        terkirim = await send_telegram_message(teks.replace(",", "."), parse_mode="")
        if terkirim:
            _terakhir = sidik
    return {"mode": "diterapkan" if live else "laporan", "laporan": laporan, "ringkasan_llm": ringkasan, "terkirim": terkirim}
