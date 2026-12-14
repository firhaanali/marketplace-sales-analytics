"""Penjualan affiliate TikTok per kreator — siapa yang benar-benar menjual produk toko.

POST /affiliate_seller/202410/orders/search (terbukti 25 Nov 2026): per pesanan ada `skus[]` berisi
creator_username, content_type, quantity, price, komisi. Hanya membaca; disimpan di memori beberapa jam.
"""
from __future__ import annotations

import time
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger

logger = get_logger(__name__)

JALUR = "/affiliate_seller/202410/orders/search"
MAKS_HALAMAN = 150
UMUR_CACHE_DETIK = 6 * 3600
_cache: dict = {}


def _uang(v) -> float:
    if isinstance(v, dict):
        v = v.get("amount")
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def ringkas(orders: list[dict]) -> list[dict]:
    per: dict[str, dict] = {}
    for o in orders:
        for s in o.get("skus") or []:
            u = s.get("creator_username")
            if not u:
                continue
            k = per.setdefault(u, {"username": u, "pesanan": set(), "qty": 0, "omzet": 0.0, "komisi": 0.0,
                                   "retur": 0, "jenis": defaultdict(int), "produk": defaultdict(int),
                                   "pertama": None, "terakhir": None, "kolaborasi_target": False})
            qty = int(s.get("quantity") or 0)
            k["pesanan"].add(o.get("id"))
            k["qty"] += qty
            k["omzet"] += _uang(s.get("price")) * max(qty, 1)
            k["komisi"] += _uang(s.get("actual_paid_commission")) or _uang(s.get("estimated_paid_commission"))
            k["retur"] += 1 if s.get("fully_return") is True else 0
            k["jenis"][str(s.get("content_type") or "?")] += qty
            k["produk"][(s.get("seller_sku") or "?").split("-")[0]] += qty
            # Already sold under one of our target collaborations = already invited by us.
            if s.get("target_collaboration_id") not in (None, "", "0", 0):
                k["kolaborasi_target"] = True
            t = int(o.get("create_time") or 0)
            k["pertama"] = min(k["pertama"] or t, t)
            k["terakhir"] = max(k["terakhir"] or t, t)
    hasil = []
    for k in per.values():
        hasil.append({**k, "pesanan": len(k["pesanan"]), "omzet": round(k["omzet"]), "komisi": round(k["komisi"]),
                      "jenis": dict(k["jenis"]),
                      "produk": dict(sorted(k["produk"].items(), key=lambda x: -x[1])[:5])})
    hasil.sort(key=lambda x: -x["omzet"])
    return hasil


def jual_kreator(orders: list[dict], username: str, mulai: int, akhir: int) -> dict:
    u, pcs, omzet = username.lower(), 0, 0.0
    for o in orders:
        t = int(o.get("create_time") or 0)
        if not mulai <= t < akhir:
            continue
        for s in o.get("skus") or []:
            if str(s.get("creator_username") or "").lower() == u:
                q = int(s.get("quantity") or 0)
                pcs += q
                omzet += _uang(s.get("price")) * max(q, 1)
    return {"pcs": pcs, "omzet": round(omzet)}


_BATAL_RETUR = ("batal", "cancel", "retur", "return", "pengembalian")


def kreator_per_baris(orders: list[dict]) -> dict[str, dict[str, str]]:
    peta: dict[str, dict[str, str]] = {}
    for o in orders:
        oid = str(o.get("id") or "")
        for s in o.get("skus") or []:
            u = s.get("creator_username")
            if oid and u:
                peta.setdefault(oid, {})[str(s.get("seller_sku") or "").strip().lower()] = u
    return peta


def tebak_kreator(peta: dict[str, dict[str, str]], order_id: str, sku: str) -> str | None:
    m = peta.get(str(order_id))
    if not m:
        return None
    u = m.get(str(sku or "").strip().lower())
    if u:
        return u
    # Affiliate SKU spelling can differ from clean_sales (alias); an order credited to one creator is theirs.
    semua = set(m.values())
    return semua.pop() if len(semua) == 1 else None


def ringkas_laba(baris: list[dict], peta: dict[str, dict[str, str]]) -> dict[str, dict]:
    """Seller profit vs creator commission per creator, on settled rows only (same basis as the dashboard)."""
    per: dict[str, dict] = {}
    for b in baris:
        u = tebak_kreator(peta, b["order_id"], b.get("seller_sku"))
        if not u:
            continue
        k = per.setdefault(u, {"pcs_cair": 0, "omzet_cair": 0.0, "komisi_cair": 0.0, "laba_seller": 0.0,
                               "tanpa_hpp": 0, "pcs_belum_cair": 0})
        qty = int(b.get("quantity") or 0)
        if b.get("laba_bersih") is None:
            status = str(b.get("order_status") or "").lower()
            if not any(t in status for t in _BATAL_RETUR):
                k["pcs_belum_cair"] += qty
            continue
        k["pcs_cair"] += qty
        k["omzet_cair"] += float(b.get("net_sales") or 0)
        k["komisi_cair"] += max(0.0, -float(b.get("affiliate_commission") or 0))
        k["laba_seller"] += float(b["laba_bersih"])
        k["tanpa_hpp"] += 0 if b.get("hpp_tersedia") else 1
    return {u: {**k, "omzet_cair": round(k["omzet_cair"]), "komisi_cair": round(k["komisi_cair"]),
                "laba_seller": round(k["laba_seller"])} for u, k in per.items()}


async def _baris_laba(db: AsyncSession, peta: dict[str, dict[str, str]]) -> list[dict]:
    import pandas as pd
    from sqlalchemy import select

    from models.models import CleanSales
    from services.calculator import calculate_profit
    from services.hpp_lookup import get_hpp_bulk
    from services.joiner import join_with_hpp
    from services.profit_fact import pasangan_hpp

    if not peta:
        return []
    kolom = ("order_id", "seller_sku", "quantity", "net_sales", "total_fees", "platform_discounts",
             "settlement_amount", "affiliate_commission", "order_status", "settlement_status", "paid_time")
    rows = (await db.execute(select(*(getattr(CleanSales, c) for c in kolom)).where(
        CleanSales.marketplace == "tiktok", CleanSales.order_id.in_(list(peta)),
        CleanSales.is_fake_order.is_not(True)))).all()
    baris = [dict(r._mapping) for r in rows]
    if not baris:
        return []
    hpp_map = await get_hpp_bulk(db, pasangan_hpp(baris), marketplace="tiktok")
    df = pd.DataFrame(baris)
    for c in ("net_sales", "total_fees", "platform_discounts", "settlement_amount", "affiliate_commission"):
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0).astype(float)
    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce").fillna(1).astype(int)
    df = calculate_profit(join_with_hpp(df, hpp_map))
    return df.astype(object).where(df.notna(), None).to_dict("records")


async def laba_per_kreator(db: AsyncSession, orders: list[dict]) -> dict[str, dict]:
    peta = kreator_per_baris(orders)
    return ringkas_laba(await _baris_laba(db, peta), peta)


def susun_pesanan_kreator(baris: list[dict], peta: dict[str, dict[str, str]], username: str,
                          jenis: dict[str, str]) -> list[dict]:
    u = username.lower()
    hasil = []
    for b in baris:
        if (tebak_kreator(peta, b["order_id"], b.get("seller_sku")) or "").lower() != u:
            continue
        bayar = float(b.get("net_sales") or 0)
        komisi = max(0.0, -float(b.get("affiliate_commission") or 0))
        cair = b.get("laba_bersih") is not None
        waktu = b.get("paid_time")
        hasil.append({
            "order_id": b["order_id"], "waktu": waktu.isoformat() if hasattr(waktu, "isoformat") else waktu,
            "sku": b.get("seller_sku"), "qty": int(b.get("quantity") or 0), "bayar": round(bayar),
            "komisi": round(komisi) if cair else None,
            "komisi_pct": round(komisi / bayar * 100, 1) if cair and bayar else None,
            "cair": round(float(b.get("laba_kotor") or 0)) if cair else None,
            "hpp": round(float(b.get("hpp_total") or 0)) if cair else None,
            "laba": round(float(b["laba_bersih"])) if cair else None,
            "tanpa_hpp": cair and not b.get("hpp_tersedia"),
            "status": b.get("order_status"), "jenis": jenis.get(str(b["order_id"])),
        })
    hasil.sort(key=lambda r: r["waktu"] or "", reverse=True)
    return hasil


async def pesanan_kreator(db: AsyncSession, orders: list[dict], username: str) -> list[dict]:
    u = username.lower()
    milik = [o for o in orders if any(str(s.get("creator_username") or "").lower() == u for s in o.get("skus") or [])]
    jenis = {str(o.get("id")): next((str(s.get("content_type") or "") for s in o.get("skus") or []
                                     if str(s.get("creator_username") or "").lower() == u), "") for o in milik}
    peta = kreator_per_baris(milik)
    return susun_pesanan_kreator(await _baris_laba(db, peta), peta, username, jenis)


async def pesanan_mentah(db: AsyncSession, hari: int = 60) -> list[dict]:
    await muat(db, hari)
    return (_cache.get(hari) or {}).get("mentah") or []


async def muat(db: AsyncSession, hari: int = 60, segar: bool = False) -> dict:
    c = _cache.get(hari)
    if c and not segar and time.time() - c["waktu"] < UMUR_CACHE_DETIK:
        return c["isi"]
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids
    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terhubung", "kreator": []}
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()
    akhir = int(datetime.now(timezone.utc).timestamp())
    isi = {"create_time_ge": akhir - hari * 86400, "create_time_lt": akhir}
    orders, token, halaman, galat = [], "", 0, None
    async with client:
        while halaman < MAKS_HALAMAN:
            params = {"page_size": 20, **({"page_token": token} if token else {})}
            try:
                d = await client._post(JALUR, isi, params)
            except Exception as e:  # noqa: BLE001 — keep what was read so far
                logger.warning("Pesanan affiliate gagal dibaca di halaman %s: %s", halaman + 1, e)
                galat = "Sebagian pesanan affiliate gagal dibaca dari TikTok"
                break
            orders += (d or {}).get("orders") or []
            halaman += 1
            token = (d or {}).get("next_page_token") or ""
            if not token:
                break
    hasil = {"status": "ok", "hari": hari, "pesanan_dibaca": len(orders), "lengkap": not token and not galat,
             "galat": galat, "diperiksa_pada": akhir, "kreator": ringkas(orders)}
    _cache[hari] = {"waktu": time.time(), "isi": hasil, "mentah": orders}
    return hasil
