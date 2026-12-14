from __future__ import annotations

import asyncio
import json
import secrets
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from config.logging_config import get_logger
from deps.auth import get_current_user, get_client_ip
from models.models import LazadaStockSnapshot, User
from services.audit_service import log_action
from services.shopee_promo import peringatan_harga
from services.hpp_lookup import get_hpp_bulk
from services.lazada_client import LazadaClient
from services.galat import pesan_galat

logger = get_logger(__name__)
router = APIRouter(prefix="/api/lazada/write", tags=["lazada-write"])

_TOKEN_TTL = 300
_pending: dict[str, dict] = {}


@router.get("/price-list")
async def price_list(db: AsyncSession = Depends(get_db)):
    from sqlalchemy import text
    rows = (await db.execute(
        select(LazadaStockSnapshot).where(
            LazadaStockSnapshot.price.isnot(None),
            LazadaStockSnapshot.status.ilike("active"),
            LazadaStockSnapshot.seller_sku.isnot(None),
        )
    )).scalars().all()
    skus = [r.seller_sku for r in rows if r.seller_sku]
    today = datetime.now(timezone.utc).date()
    hpp_map = await get_hpp_bulk(db, [(s, today) for s in skus], marketplace="lazada")
    comp = {}
    q = text("""
        SELECT regexp_replace(split_part(seller_sku,'-',1),'[0-9]+$','') produk,
               round(sum(net_sales)/NULLIF(sum(qty),0)) harga
        FROM sales_profit_fact
        WHERE bulan >= to_char(now() - interval '3 month','YYYY-MM')
        GROUP BY 1
    """)
    for r in (await db.execute(q)).all():
        comp[r.produk] = float(r.harga) if r.harga else None

    def _prefix(sku):
        import re
        return re.sub(r"\d+$", "", (sku or "").split("-")[0])

    out = []
    for r in rows:
        hpp = hpp_map.get((r.seller_sku, today))
        out.append({
            "seller_sku":    r.seller_sku,
            "product_name":  r.product_name,
            "current_price": float(r.price) if r.price is not None else None,
            "current_sale_price": float(r.original_price) if r.original_price is not None else None,
            "hpp":           hpp,
            "suggested_price": comp.get(_prefix(r.seller_sku)),
            "stock":         r.stock_available or 0,
        })
    out.sort(key=lambda x: (x["product_name"] or x["seller_sku"] or "").lower())
    return {"items": out, "count": len(out)}


class PriceChangeIn(BaseModel):
    seller_sku: str = Field(..., min_length=1)
    price:      float | None = Field(None, gt=0)   # harga normal (coret)
    sale_price: float | None = Field(None, gt=0)   # harga diskon (tampil)
    sale_start: str | None = None
    sale_end:   str | None = None


class PreviewIn(BaseModel):
    shop_id: str
    changes: list[PriceChangeIn] = Field(..., min_length=1, max_length=50)


class ExecuteIn(BaseModel):
    shop_id: str
    confirmation_token: str = Field(..., min_length=16)


@router.post("/price/preview")
async def preview_price(body: PreviewIn, db: AsyncSession = Depends(get_db)):
    skus = [c.seller_sku for c in body.changes]
    rows = (await db.execute(
        select(LazadaStockSnapshot).where(LazadaStockSnapshot.seller_sku.in_(skus))
    )).scalars().all()
    # Satu SellerSku bisa ada di beberapa listing (duplikat lama) — hanya yang AKTIF, dan
    # harus tepat satu. Memilih sembarang baris menulis harga ke listing yang salah
    # (kejadian 17 Nov 2026: Kenanga/Lavender, harga mendarat di listing lama).
    snap, ganda = {}, set()
    for r in rows:
        if str(r.status or "").lower() != "active":
            continue
        if r.seller_sku in snap:
            ganda.add(r.seller_sku)
        snap[r.seller_sku] = r
    for g in ganda:
        snap.pop(g, None)

    today = datetime.now(timezone.utc).date()
    hpp_map = await get_hpp_bulk(db, [(s, today) for s in skus], marketplace="lazada")

    default_start = today.strftime("%Y-%m-%d")
    default_end = (today + timedelta(days=365)).strftime("%Y-%m-%d")

    items, exec_items, warnings, errors = [], [], [], []
    for c in body.changes:
        r = snap.get(c.seller_sku)
        hpp = hpp_map.get((c.seller_sku, today))
        cur = float(r.price) if r and r.price is not None else None
        # harga efektif yg dilihat pembeli = sale_price kalau ada, else price
        eff = c.sale_price if c.sale_price is not None else c.price
        issues = []
        if c.seller_sku in ganda:
            issues.append("ada di beberapa listing aktif, ambigu, periksa listing ganda")
        elif not r or not r.lazada_sku_id:
            issues.append("SKU tak ada di listing Lazada yang aktif")
        if c.price is None and c.sale_price is None:
            issues.append("isi harga normal atau harga diskon")
        if c.sale_price is not None and c.price is not None and c.sale_price > c.price:
            issues.append("harga diskon > harga normal")
        if hpp and eff is not None and eff < hpp:
            issues.append(f"harga tampil ({eff:,.0f}) < HPP ({hpp:,.0f}), jual rugi")
        elif (w := peringatan_harga(c.seller_sku, eff, hpp, "lazada")):
            warnings.append(w)
        if cur and c.price:
            chg = abs(c.price - cur) / cur * 100
            if chg > 80:
                warnings.append(f"{c.seller_sku}: harga normal berubah {chg:.0f}% → Lazada re-QC produk")

        if issues:
            errors.append(f"{c.seller_sku}: {'; '.join(issues)}")
        else:
            ex = {"sku_id": r.lazada_sku_id}
            if c.price is not None:
                ex["price"] = int(c.price)
            if c.sale_price is not None:
                ex["sale_price"] = int(c.sale_price)
                ex["sale_start"] = c.sale_start or default_start
                ex["sale_end"] = c.sale_end or default_end
            exec_items.append(ex)
        items.append({
            "seller_sku":    c.seller_sku,
            "sku_id":        r.lazada_sku_id if r else None,
            "current_price": cur,
            "new_price":     c.price,
            "new_sale_price": c.sale_price,
            "hpp":           hpp,
            "margin_pct":    round((eff - hpp) / eff * 100) if (hpp and eff) else None,
            "issues":        issues,
        })

    token = None
    if exec_items and not errors:
        token = secrets.token_urlsafe(24)
        audit = [{"seller_sku": it["seller_sku"], "old_price": it["current_price"],
                  "new_price": it["new_price"], "new_sale_price": it["new_sale_price"]}
                 for it in items if not it["issues"]]
        _pending[token] = {
            "shop_id": body.shop_id, "items": exec_items, "audit": audit,
            "expires": datetime.now(timezone.utc) + timedelta(seconds=_TOKEN_TTL),
        }

    return {
        "action": "lazada_price_update",
        "items": items,
        "confirmation_token": token,
        "valid_until_seconds": _TOKEN_TTL,
        "warnings": warnings,
        "errors": errors,
        "meta": {"total": len(items), "valid": len(exec_items)},
        "ready_to_execute": bool(token),
    }


@router.post("/price/execute")
async def execute_price(
    body: ExecuteIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    pend = _pending.get(body.confirmation_token)
    if not pend or pend.get("jenis") is not None:
        raise HTTPException(400, "Token tidak valid / sudah dipakai. Ulangi preview.")
    if pend["expires"] < datetime.now(timezone.utc):
        _pending.pop(body.confirmation_token, None)
        raise HTTPException(400, "Token kadaluarsa (>5 menit). Ulangi preview.")
    if pend["shop_id"] != body.shop_id:
        raise HTTPException(400, "shop_id tidak cocok dgn token.")

    try:
        client = await LazadaClient.from_db(db, body.shop_id)
        async with client:
            res = await client.update_price_quantity(pend["items"])
    except Exception as e:
        logger.exception("Lazada price execute error")
        return {"status": "error", "error": pesan_galat(e)[:300]}

    _pending.pop(body.confirmation_token, None)
    logger.info("AUDIT lazada_price_update shop=%s items=%d", body.shop_id, len(pend["items"]))
    try:
        await log_action(
            db, user=user, action="LAZADA_PRICE_UPDATE",
            resource_type="lazada_price", resource_id=body.shop_id,
            detail={"items": pend.get("audit", [])},
            ip_address=get_client_ip(request),
        )
        await db.commit()
    except Exception as e:
        logger.warning("Audit log lazada price gagal: %s", e)
    try:
        from services.lazada_inventory import sync_lazada_inventory
        await sync_lazada_inventory(db, body.shop_id)
    except Exception as e:
        logger.warning("Refresh snapshot Lazada gagal: %s", e)

    # Lazada bisa membalas sukses di tingkat atas tapi menolak SKU tertentu di `detail`/`data`
    # (mis. harga diskon di luar batas) — jangan menyebut "ok" tanpa melaporkannya.
    detail = res.get("detail") or (res.get("data") or {}).get("detail") if isinstance(res, dict) else None
    return {"status": "ok" if not detail else "sebagian_gagal", "updated": len(pend["items"]),
            "request_id": res.get("request_id"),
            "detail_lazada": detail, "balasan": str(res)[:700]}


@router.get("/promo/daftar")
async def promo_daftar(shop_id: str = Query(...), db: AsyncSession = Depends(get_db)):
    client = await LazadaClient.from_db(db, shop_id)
    await db.commit()
    voucher, flexi = [], []
    async with client:
        for status in ("NOT_START", "ONGOING"):
            async for v in client.iter_vouchers("COLLECTIBLE_VOUCHER", status):
                voucher.append(v)
        async for f in client.iter_flexicombo():
            flexi.append(f)
    return {"voucher_kunci": sorted(voucher[0].keys()) if voucher else [],
            "flexi_kunci": sorted(flexi[0].keys()) if flexi else [],
            "voucher": voucher, "flexi": flexi}


# ── Akhiri voucher / Flexi Combo ────────────────────────────────────────────
# Endpoint terbukti ada (17 Nov 2026, diuji ID 0 → CAMPAIGN_NOT_FOUND): voucher memakai
# `id` + `voucher_type`, Flexi Combo memakai `id`. Voucher yang sudah diklaim pembeli bisa tetap
# dipakai sampai habis masa berlakunya (perilaku Lazada).

_PATH_AKHIRI = {"voucher": "/promotion/voucher/deactivate", "flexi": "/promotion/flexicombo/deactivate"}
_STATUS_AKTIF = {"ONGOING", "NOT_START"}


class AkhiriIn(BaseModel):
    shop_id: str
    jenis: str = Field(..., pattern="^(voucher|flexi)$")
    id: str = Field(..., pattern=r"^\d{6,24}$")


def masih_aktif(status: str | None) -> bool:
    return str(status or "").upper() in _STATUS_AKTIF


async def _cari_promo(client: LazadaClient, jenis: str, pid: str) -> dict | None:
    if jenis == "voucher":
        for status in ("NOT_START", "ONGOING"):
            async for v in client.iter_vouchers("COLLECTIBLE_VOUCHER", status):
                if str(v.get("id")) == pid:
                    return v
        return None
    async for f in client.iter_flexicombo():
        if str(f.get("id")) == pid:
            return f
    return None


@router.post("/promo/akhiri/preview")
async def akhiri_preview(body: AkhiriIn, db: AsyncSession = Depends(get_db)):
    client = await LazadaClient.from_db(db, body.shop_id)
    await db.commit()
    async with client:
        p = await _cari_promo(client, body.jenis, body.id)
    errors, token = [], None
    if not p:
        errors.append("Promo tidak ditemukan di daftar voucher/Flexi Combo toko ini")
    elif not masih_aktif(p.get("status")):
        errors.append(f"Promo sudah tidak aktif (status {p.get('status')})")
    ringkas = None
    if p:
        ringkas = {"id": str(p.get("id")), "nama": p.get("voucher_name") or p.get("name"),
                   "status": p.get("status"), "dipakai": p.get("order_used_budget") if body.jenis == "voucher"
                   else p.get("order_used_numbers")}
    if p and not errors:
        token = secrets.token_urlsafe(24)
        _pending[token] = {"jenis": "promo_akhiri", "shop_id": body.shop_id, "tipe": body.jenis, "id": body.id,
                           "nama": ringkas["nama"],
                           "expires": datetime.now(timezone.utc) + timedelta(seconds=_TOKEN_TTL)}
    return {"action": "lazada_promo_akhiri", "promo": ringkas, "errors": errors,
            "peringatan": ["Pembeli yang sudah mengklaim voucher masih bisa memakainya sampai masa berlaku habis"]
            if body.jenis == "voucher" else [],
            "confirmation_token": token, "ready_to_execute": bool(token), "valid_until_seconds": _TOKEN_TTL}


@router.post("/promo/akhiri/execute")
async def akhiri_execute(body: ExecuteIn, request: Request, db: AsyncSession = Depends(get_db),
                         user: User = Depends(get_current_user)):
    pend = _pending.get(body.confirmation_token)
    if not pend or pend.get("jenis") != "promo_akhiri":
        raise HTTPException(400, "Token tidak valid / sudah dipakai. Ulangi preview.")
    if pend["expires"] < datetime.now(timezone.utc):
        _pending.pop(body.confirmation_token, None)
        raise HTTPException(400, "Token kadaluarsa (>5 menit). Ulangi preview.")
    if pend["shop_id"] != body.shop_id:
        raise HTTPException(400, "shop_id tidak cocok dgn token.")
    _pending.pop(body.confirmation_token, None)
    client = await LazadaClient.from_db(db, body.shop_id)
    await db.commit()
    params = {"id": pend["id"]}
    if pend["tipe"] == "voucher":
        params["voucher_type"] = "COLLECTIBLE_VOUCHER"
    galat, sesudah = None, None
    try:
        async with client:
            await client._request(_PATH_AKHIRI[pend["tipe"]], params, method="POST")
            sesudah = await _cari_promo(client, pend["tipe"], pend["id"])
    except Exception as e:  # noqa: BLE001
        galat = str(e)[:300]
    selesai = galat is None and not masih_aktif((sesudah or {}).get("status"))
    await log_action(db, user=user, action="LAZADA_PROMO_AKHIRI" if selesai else "LAZADA_PROMO_AKHIRI_GAGAL",
                     resource_type="lazada_promo", resource_id=pend["id"],
                     detail={"tipe": pend["tipe"], "nama": pend["nama"], "galat": galat,
                             "status_sesudah": (sesudah or {}).get("status")},
                     ip_address=get_client_ip(request))
    await db.commit()
    if galat:
        return {"status": "error", "error": galat}
    return {"status": "ok" if selesai else "belum_berubah", "terverifikasi": selesai,
            "status_sesudah": (sesudah or {}).get("status", "tidak ada di daftar aktif")}


@router.get("/tes-llm")
async def tes_llm():
    from services.llm import diagnosa
    return await diagnosa()


@router.get("/harga-tangga")
async def harga_tangga_laporan(kabari: bool = False, ringkas: bool = False, db: AsyncSession = Depends(get_db)):
    from services.harga_tangga import jalankan
    return await jalankan(db, kabari=kabari, pakai_llm=ringkas, terapkan=False)


@router.get("/pantau-harga")
async def pantau_harga(kabari: bool = False, ringkas: bool = False, db: AsyncSession = Depends(get_db)):
    from services.harga_pantau import jalankan
    return await jalankan(db, kabari=kabari, pakai_llm=ringkas)


# ── Stok manual (sekali isi) ──────────────────────────────────────────────────
# Untuk mengisi listing baru/dipulihkan yang masih 0. Bukan pengganti cermin
# stok gudang: setelah diisi, stok Lazada tidak ikut berkurang oleh pesanan
# kanal lain sampai BigSeller/cermin gudang mengaturnya.

class StokChangeIn(BaseModel):
    seller_sku: str = Field(..., min_length=1)
    quantity: int = Field(..., ge=0, le=10000)


class StokPreviewIn(BaseModel):
    shop_id: str
    changes: list[StokChangeIn] = Field(..., min_length=1, max_length=50)


@router.post("/stok/preview")
async def preview_stok(body: StokPreviewIn, db: AsyncSession = Depends(get_db)):
    skus = [c.seller_sku for c in body.changes]
    rows = (await db.execute(
        select(LazadaStockSnapshot).where(LazadaStockSnapshot.seller_sku.in_(skus))
    )).scalars().all()
    snap: dict[str, list] = {}
    for r in rows:
        if str(r.status or "").lower() == "active":
            snap.setdefault(r.seller_sku, []).append(r)
    items, exec_items, errors = [], [], []
    for c in body.changes:
        cocok = snap.get(c.seller_sku) or []
        if len(cocok) != 1:
            errors.append(f"{c.seller_sku}: {'tidak ada listing aktif' if not cocok else 'ada di beberapa listing aktif'}")
            continue
        r = cocok[0]
        exec_items.append({"sku_id": r.lazada_sku_id, "quantity": c.quantity})
        items.append({"seller_sku": c.seller_sku, "sku_id": r.lazada_sku_id,
                      "item_id": r.lazada_item_id, "stok_sekarang": r.stock_qty,
                      "stok_baru": c.quantity})
    token = None
    if exec_items and not errors:
        token = secrets.token_urlsafe(24)
        _pending[token] = {"shop_id": body.shop_id, "items": exec_items, "jenis": "stok",
                           "audit": items,
                           "expires": datetime.now(timezone.utc) + timedelta(seconds=_TOKEN_TTL)}
    return {"action": "lazada_stok_update", "items": items, "errors": errors,
            "confirmation_token": token, "ready_to_execute": bool(token)}


@router.post("/stok/execute")
async def execute_stok(
    body: ExecuteIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    pend = _pending.get(body.confirmation_token)
    if not pend or pend.get("jenis") != "stok":
        raise HTTPException(400, "Token tidak valid / sudah dipakai. Ulangi preview.")
    if pend["expires"] < datetime.now(timezone.utc):
        _pending.pop(body.confirmation_token, None)
        raise HTTPException(400, "Token kadaluarsa (>5 menit). Ulangi preview.")
    if pend["shop_id"] != body.shop_id:
        raise HTTPException(400, "shop_id tidak cocok dgn token.")
    _pending.pop(body.confirmation_token, None)
    client = await LazadaClient.from_db(db, body.shop_id)
    galat = None
    try:
        async with client:
            res = await client.update_price_quantity(pend["items"])
    except Exception as e:  # noqa: BLE001
        galat, res = str(e)[:300], {}
    await log_action(db, user=user,
                     action="LAZADA_STOK_UPDATE" if not galat else "LAZADA_STOK_UPDATE_GAGAL",
                     resource_type="lazada_stok", resource_id=body.shop_id,
                     detail={"items": pend["audit"], "galat": galat},
                     ip_address=get_client_ip(request))
    await db.commit()
    if galat:
        raise HTTPException(502, galat)
    try:
        from services.lazada_inventory import sync_lazada_inventory
        await sync_lazada_inventory(db, body.shop_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("Refresh snapshot Lazada gagal: %s", e)
    skus = [it["seller_sku"] for it in pend["audit"]]
    rows = (await db.execute(
        select(LazadaStockSnapshot).where(LazadaStockSnapshot.seller_sku.in_(skus))
    )).scalars().all()
    terbaca = {r.lazada_sku_id: r.stock_qty for r in rows}
    berbeda = [it for it in pend["audit"] if terbaca.get(it["sku_id"]) != it["stok_baru"]]
    return {"status": "ok" if not berbeda else "sebagian", "updated": len(pend["items"]),
            "terverifikasi": not berbeda, "berbeda": berbeda[:20],
            "request_id": res.get("request_id")}


# Lazada's promotion lists lag the create call: on 14 Dec 2026 a voucher read back at once was missing, and found
# seconds later. Read a few times before reporting "periksa".
_BACA_ULANG_JEDA_S = (0, 2, 4)


def _mulai(mulai_ms: int | None) -> datetime:
    """Start 10 minutes ahead, or at a scheduled time (Lazada refuses a Flexi Combo overlapping a running one, so the
    replacement is scheduled for the moment the old one ends)."""
    sekarang = datetime.now(timezone.utc)
    if mulai_ms is None:
        return sekarang + timedelta(minutes=10)
    mulai = datetime.fromtimestamp(mulai_ms / 1000, timezone.utc)
    if not sekarang + timedelta(minutes=5) <= mulai <= sekarang + timedelta(days=14):
        raise HTTPException(422, "Waktu mulai harus antara 5 menit dan 14 hari dari sekarang.")
    return mulai


# ── Voucher toko (buat) ──────────────────────────────────────────────────────
# Bentuk payload meniru voucher Lazada yang SUDAH pernah ada di toko ini
# (/promotion/vouchers/get): COLLECTIBLE_VOUCHER, apply ENTIRE_SHOP,
# MONEY_VALUE_OFF, display_area REGULAR_CHANNEL | STORE_NEW_BUYER_ONLY.

# STORE_NEW_BUYER_ONLY terbaca di voucher lama tetapi DITOLAK saat create lewat
# API (E023 invalid voucher display area, uji 2026-11-16) — hanya Seller Center.
_AREA_VOUCHER = {"toko": "REGULAR_CHANNEL", "pengikut": "STORE_FOLLOWER"}


class VoucherIn(BaseModel):
    shop_id: str
    jenis: str = Field(..., pattern="^(toko|pengikut)$")
    nama: str = Field(..., min_length=3, max_length=60)
    potongan: int = Field(..., gt=0)
    min_belanja: int = Field(..., gt=0)
    kuota: int = Field(..., ge=1, le=500)
    per_pembeli: int = Field(1, ge=1, le=5)
    hari: int = Field(30, ge=1, le=90)
    mulai_ms: int | None = None


@router.post("/voucher/preview")
async def preview_voucher(body: VoucherIn):
    galat = []
    if body.potongan > body.min_belanja * 0.10:
        galat.append("potongan > 10% min. belanja, terlalu besar untuk voucher toko")
    mulai = _mulai(body.mulai_ms)
    selesai = mulai + timedelta(days=body.hari)
    params = {
        "voucher_type": "COLLECTIBLE_VOUCHER",
        "display_area": _AREA_VOUCHER[body.jenis],
        "voucher_name": body.nama,
        "apply": "ENTIRE_SHOP",
        "voucher_discount_type": "MONEY_VALUE_OFF",
        "offering_money_value_off": str(body.potongan),
        "criteria_over_money": str(body.min_belanja),
        "issued": str(body.kuota),
        "limit": str(body.per_pembeli),
        "collect_start": str(int(mulai.timestamp() * 1000)),
        "period_start_time": str(int(mulai.timestamp() * 1000)),
        "period_end_time": str(int(selesai.timestamp() * 1000)),
    }
    token = None
    if not galat:
        token = secrets.token_urlsafe(24)
        _pending[token] = {"shop_id": body.shop_id, "jenis": "voucher", "params": params,
                           "expires": datetime.now(timezone.utc) + timedelta(seconds=_TOKEN_TTL)}
    return {"params": params, "mulai": mulai.isoformat(), "selesai": selesai.isoformat(),
            "biaya_maks": body.potongan * body.kuota, "errors": galat,
            "confirmation_token": token, "ready_to_execute": bool(token)}


@router.post("/voucher/execute")
async def execute_voucher(
    body: ExecuteIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    pend = _pending.get(body.confirmation_token)
    if not pend or pend.get("jenis") != "voucher":
        raise HTTPException(400, "Token tidak valid / sudah dipakai. Ulangi preview.")
    if pend["expires"] < datetime.now(timezone.utc):
        _pending.pop(body.confirmation_token, None)
        raise HTTPException(400, "Token kadaluarsa (>5 menit). Ulangi preview.")
    if pend["shop_id"] != body.shop_id:
        raise HTTPException(400, "shop_id tidak cocok dgn token.")
    _pending.pop(body.confirmation_token, None)
    p = pend["params"]
    client = await LazadaClient.from_db(db, body.shop_id)
    galat, hasil, terbaca = None, {}, None
    try:
        async with client:
            hasil = await client._request("/promotion/voucher/create", p, method="POST")
            # Baca ulang dari daftar voucher — balasan create saja tidak membuktikan
            # voucher benar-benar tersimpan dengan angka yang dikirim.
            for jeda in _BACA_ULANG_JEDA_S:
                await asyncio.sleep(jeda)
                for status in ("NOT_START", "ONGOING"):
                    async for v in client.iter_vouchers("COLLECTIBLE_VOUCHER", status):
                        if v.get("voucher_name") == p["voucher_name"]:
                            terbaca = v
                            break
                    if terbaca:
                        break
                if terbaca:
                    break
    except Exception as e:  # noqa: BLE001
        galat = str(e)[:400]
    berbeda = []
    if terbaca:
        for k in ("offering_money_value_off", "criteria_over_money", "issued", "limit", "display_area"):
            if str(terbaca.get(k)) != str(p[k]):
                berbeda.append({"kolom": k, "dikirim": p[k], "terbaca": terbaca.get(k)})
    await log_action(db, user=user,
                     action="LAZADA_VOUCHER_CREATE" if not galat else "LAZADA_VOUCHER_CREATE_GAGAL",
                     resource_type="lazada_voucher", resource_id=body.shop_id,
                     detail={"params": p, "galat": galat, "terbaca": terbaca, "berbeda": berbeda},
                     ip_address=get_client_ip(request))
    await db.commit()
    if galat:
        raise HTTPException(502, galat)
    return {"status": "ok" if terbaca and not berbeda else "periksa",
            "hasil_lazada": hasil, "terbaca": terbaca, "berbeda": berbeda}


# ── Flexi Combo (buat) ───────────────────────────────────────────────────────
# Bentuk meniru Flexi Combo yang SUDAH pernah ada di toko ini
# (/promotion/flexicombo/list): apply ENTIRE_SHOP, criteria_type QUANTITY,
# discount_type "discount" (persen) bertingkat, order_numbers = kuota pesanan.

class FlexiIn(BaseModel):
    shop_id: str
    nama: str = Field(..., min_length=3, max_length=60)
    tingkat: list[tuple[int, int]] = Field(..., min_length=1, max_length=3,
                                           description="[(jumlah_barang, persen_diskon), ...]")
    kuota_pesanan: int = Field(..., ge=1, le=500)
    hari: int = Field(30, ge=1, le=90)
    # Enum create TIDAK sama dengan yang dibaca dari /flexicombo/list
    # (apply ENTIRE_SHOP ditolak: "No enum constant FcScopeEnum.ENTIRE_SHOP").
    apply: str = Field("ENTIRE_STORE", pattern="^[A-Z_]{3,40}$")
    criteria_type: str = Field("QUANTITY", pattern="^[A-Za-z_]{3,40}$")
    discount_type: str = Field("discount", pattern="^[A-Za-z_]{3,40}$")
    mulai_ms: int | None = None


@router.post("/flexi/preview")
async def preview_flexi(body: FlexiIn):
    galat = []
    tingkat = sorted(body.tingkat)
    jumlah = [q for q, _ in tingkat]
    persen = [p for _, p in tingkat]
    if len(set(jumlah)) != len(jumlah) or any(q < 1 for q in jumlah):
        galat.append("jumlah barang per tingkat harus unik dan ≥ 1")
    if persen != sorted(persen) or any(p < 1 or p > 10 for p in persen):
        galat.append("persen diskon harus 1–10 dan naik per tingkat")
    mulai = _mulai(body.mulai_ms)
    selesai = mulai + timedelta(days=body.hari)
    params = {
        "name": body.nama,
        "apply": body.apply,
        "criteria_type": body.criteria_type,
        "criteria_value": json.dumps([str(q) for q in jumlah]),
        "discount_type": body.discount_type,
        "discount_value": json.dumps([str(p) for p in persen]),
        "order_numbers": str(body.kuota_pesanan),
        "stackable": "false",
        "start_time": str(int(mulai.timestamp() * 1000)),
        "end_time": str(int(selesai.timestamp() * 1000)),
    }
    token = None
    if not galat:
        token = secrets.token_urlsafe(24)
        _pending[token] = {"shop_id": body.shop_id, "jenis": "flexi", "params": params,
                           "expires": datetime.now(timezone.utc) + timedelta(seconds=_TOKEN_TTL)}
    return {"params": params, "mulai": mulai.isoformat(), "selesai": selesai.isoformat(),
            "errors": galat, "confirmation_token": token, "ready_to_execute": bool(token)}


@router.post("/flexi/execute")
async def execute_flexi(
    body: ExecuteIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    pend = _pending.get(body.confirmation_token)
    if not pend or pend.get("jenis") != "flexi":
        raise HTTPException(400, "Token tidak valid / sudah dipakai. Ulangi preview.")
    if pend["expires"] < datetime.now(timezone.utc):
        _pending.pop(body.confirmation_token, None)
        raise HTTPException(400, "Token kadaluarsa (>5 menit). Ulangi preview.")
    if pend["shop_id"] != body.shop_id:
        raise HTTPException(400, "shop_id tidak cocok dgn token.")
    _pending.pop(body.confirmation_token, None)
    p = pend["params"]
    client = await LazadaClient.from_db(db, body.shop_id)
    galat, hasil, terbaca = None, {}, None
    try:
        async with client:
            hasil = await client._request("/promotion/flexicombo/create", p, method="POST")
            for jeda in _BACA_ULANG_JEDA_S:
                await asyncio.sleep(jeda)
                async for f in client.iter_flexicombo():
                    if f.get("name") == p["name"]:
                        terbaca = f
                        break
                if terbaca:
                    break
    except Exception as e:  # noqa: BLE001
        galat = str(e)[:400]
    berbeda = []
    if terbaca:
        if [str(x) for x in (terbaca.get("criteria_value") or [])] != json.loads(p["criteria_value"]):
            berbeda.append({"kolom": "criteria_value", "terbaca": terbaca.get("criteria_value")})
        if [str(x) for x in (terbaca.get("discount_value") or [])] != json.loads(p["discount_value"]):
            berbeda.append({"kolom": "discount_value", "terbaca": terbaca.get("discount_value")})
        if str(terbaca.get("order_numbers")) != p["order_numbers"]:
            berbeda.append({"kolom": "order_numbers", "terbaca": terbaca.get("order_numbers")})
    await log_action(db, user=user,
                     action="LAZADA_FLEXI_CREATE" if not galat else "LAZADA_FLEXI_CREATE_GAGAL",
                     resource_type="lazada_flexi", resource_id=body.shop_id,
                     detail={"params": p, "galat": galat, "terbaca": terbaca, "berbeda": berbeda},
                     ip_address=get_client_ip(request))
    await db.commit()
    if galat:
        raise HTTPException(502, galat)
    return {"status": "ok" if terbaca and not berbeda else "periksa",
            "hasil_lazada": hasil, "terbaca": terbaca, "berbeda": berbeda}
