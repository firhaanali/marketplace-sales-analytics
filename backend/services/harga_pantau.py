"""Pemantau harga harian: Lazada vs TikTok (HANYA membaca; tidak menulis ke toko).

Perbandingan & margin dihitung KODE. LLM (bila ada) hanya merangkum temuan menjadi beberapa
kalimat — dengan data produk agregat saja.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict

from config.logging_config import get_logger
from config.settings import settings

logger = get_logger(__name__)

FEE_LAZADA = 0.17
_terakhir: str | None = None   # sidik temuan terakhir yang dikabari — tak mengulang pesan yang sama

_SISTEM = (
    "Kamu merangkum temuan harga untuk owner toko fashion. Gunakan HANYA angka yang diberikan; "
    "jangan menghitung ulang atau mengarang angka. Bahasa Indonesia, maksimal 4 kalimat, "
    "sebut produk yang paling perlu ditindak lebih dulu dan alasannya."
)


def reguler_tiktok(p: dict) -> float | None:
    """Harga TikTok reguler = diskon tetap aktif (bukan flash sale yang sementara); tanpa itu, harga dasar."""
    tetap = [l.get("harga_min") for l in (p.get("lapisan") or [])
             if l.get("jenis") == "diskon_tetap" and l.get("status") == "aktif" and l.get("harga_min")]
    if tetap:
        return float(min(tetap))
    return float(p["harga_dasar"]) if p.get("harga_dasar") else None


def bandingkan(lazada: dict[str, dict], tiktok: dict[str, float],
               fee: float = FEE_LAZADA, batas: float | None = None) -> list[dict]:
    """lazada[k] = {stok, normal, eff_min, eff_max, hpp}; tiktok[k] = harga reguler.
    Hanya produk yang ADA stoknya di Lazada. Mengembalikan temuan, stok terbesar dulu."""
    batas = settings.PANTAU_HARGA_BATAS if batas is None else batas
    abaikan = {x.strip().lower() for x in (settings.PANTAU_HARGA_ABAIKAN or "").split(",") if x.strip()}
    hasil = []
    for k, g in lazada.items():
        if (g.get("stok") or 0) <= 0 or k in abaikan:
            continue
        t = tiktok.get(k)
        temuan = []
        hpp = g.get("hpp")
        if hpp and g["eff_min"] * (1 - fee) < hpp:
            temuan.append("di_bawah_impas")
        if t:
            if g["eff_min"] > t * (1 + batas):
                temuan.append("lazada_lebih_mahal")
            elif g["eff_max"] < t * (1 - batas):
                temuan.append("lazada_lebih_murah")
        if not temuan:
            continue
        hasil.append({"produk": k, "temuan": temuan, "stok": g["stok"], "tanpa_diskon": g["eff_min"] >= g["normal"],
                      "lazada": g["eff_min"] if g["eff_min"] == g["eff_max"] else [g["eff_min"], g["eff_max"]],
                      "normal": g["normal"], "tiktok": t, "hpp": hpp})
    return sorted(hasil, key=lambda x: -x["stok"])


async def kumpulkan(db) -> tuple[dict, dict]:
    from datetime import datetime, timezone
    from sqlalchemy import select
    from api.harga_berlaku import harga_berlaku
    from models.models import LazadaStockSnapshot, TikTokStockSnapshot
    from services.hpp_lookup import get_hpp_bulk
    from services.lazada_publish import _kunci

    rows = (await db.execute(select(LazadaStockSnapshot).where(
        LazadaStockSnapshot.status.ilike("active"), LazadaStockSnapshot.seller_sku.isnot(None),
        LazadaStockSnapshot.price.isnot(None)))).scalars().all()
    hari = datetime.now(timezone.utc).date()
    hpp = await get_hpp_bulk(db, [(r.seller_sku, hari) for r in rows], marketplace="lazada")
    lz: dict[str, dict] = defaultdict(lambda: {"stok": 0, "normal": 0.0, "eff_min": 1e18, "eff_max": 0.0, "hpp": None})
    for r in rows:
        k = _kunci(r.seller_sku)
        if not k:
            continue
        g = lz[k]
        eff = float(r.original_price or r.price)   # snapshot: harga efektif (diskon bila ada)
        g["stok"] += int(r.stock_available or 0)
        g["normal"] = max(g["normal"], float(r.price))
        g["eff_min"], g["eff_max"] = min(g["eff_min"], eff), max(g["eff_max"], eff)
        h = hpp.get((r.seller_sku, hari))
        if h:
            g["hpp"] = max(g["hpp"] or 0, float(h))

    hb = await harga_berlaku(db)
    reg = {str(p["produk_id"]): reguler_tiktok(p) for p in (hb.get("produk") or [])}
    snap = (await db.execute(select(TikTokStockSnapshot.seller_sku, TikTokStockSnapshot.tiktok_product_id)
                             .where(TikTokStockSnapshot.status == "ACTIVATE"))).all()
    tt: dict[str, float] = {}
    for sku, pid in snap:
        k = _kunci(sku)
        if k and str(pid) in reg and reg[str(pid)]:
            tt[k] = reg[str(pid)]
    return dict(lz), tt


def _baris(t: dict) -> str:
    rp = lambda v: "-" if v is None else f"{v:,.0f}".replace(",", ".")
    lz = rp(t["lazada"]) if not isinstance(t["lazada"], list) else f"{rp(t['lazada'][0])}–{rp(t['lazada'][1])}"
    arti = {"di_bawah_impas": "DI BAWAH IMPAS", "lazada_lebih_mahal": "lebih mahal dari TikTok",
            "lazada_lebih_murah": "lebih murah dari TikTok"}
    return (f"• {t['produk'].title()} (stok {t['stok']}): Lazada {lz} vs TikTok {rp(t['tiktok'])}, HPP {rp(t['hpp'])}, "
            + ", ".join(arti[x] for x in t["temuan"]) + (" [tanpa diskon]" if t["tanpa_diskon"] else ""))


async def jalankan(db, kabari: bool = True, pakai_llm: bool = True) -> dict:
    global _terakhir
    lz, tt = await kumpulkan(db)
    temuan = bandingkan(lz, tt)
    ringkasan = None
    if temuan and pakai_llm:
        from services.llm import ringkas
        fakta = "\n".join(_baris(t) for t in temuan[:15])
        ringkasan = await ringkas(_SISTEM, fakta)
    sidik = hashlib.sha1("|".join(f"{t['produk']}:{t['lazada']}:{t['tiktok']}:{','.join(t['temuan'])}"
                                  for t in temuan).encode()).hexdigest()
    terkirim = False
    if kabari and temuan and sidik != _terakhir:
        from services.telegram_notify import send_telegram_message
        teks = "Pemantau harga Lazada vs TikTok\n" + (f"{ringkasan}\n\n" if ringkasan else "") + \
            "\n".join(_baris(t) for t in temuan[:15]) + \
            ("\n…" if len(temuan) > 15 else "") + "\n(Hanya laporan, tidak ada harga yang diubah.)"
        terkirim = await send_telegram_message(teks, parse_mode="")
        if terkirim:
            _terakhir = sidik
    return {"produk_dibandingkan": len(lz), "tiktok_terpetakan": len(tt), "jumlah_temuan": len(temuan),
            "temuan": temuan, "ringkasan_llm": ringkasan, "terkirim": terkirim}
