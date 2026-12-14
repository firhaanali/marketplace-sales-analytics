from __future__ import annotations

import re

import secrets
from collections import defaultdict
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from config.logging_config import get_logger
from deps.auth import get_current_user, get_client_ip, require_role
from deps.staging import tolak_tulis_marketplace_di_staging
from services.hasil_promo import catat
from models.models import ShopeeStockSnapshot, User
from services.audit_service import log_action
from services.shopee_promo import peringatan_harga
from services.hpp_lookup import get_hpp_bulk
from services.shopee_client import ShopeeClient
from services.galat import pesan_galat

logger = get_logger(__name__)
router = APIRouter(prefix="/api/shopee/write", tags=["shopee-write"])

_TOKEN_TTL = 300
_pending: dict[str, dict] = {}


@router.get("/price-list")
async def price_list(db: AsyncSession = Depends(get_db)):
    from sqlalchemy import text
    rows = (await db.execute(
        select(ShopeeStockSnapshot).where(
            ShopeeStockSnapshot.price.isnot(None),
            ShopeeStockSnapshot.status == "NORMAL",
            ShopeeStockSnapshot.seller_sku.isnot(None),
        )
    )).scalars().all()
    skus = [r.seller_sku for r in rows if r.seller_sku]
    today = datetime.now(timezone.utc).date()
    hpp_map = await get_hpp_bulk(db, [(s, today) for s in skus], marketplace="shopee")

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
            "hpp":           hpp,
            "suggested_price": comp.get(_prefix(r.seller_sku)),
            "stock":         r.stock_available or 0,
        })
    out.sort(key=lambda x: (x["product_name"] or x["seller_sku"] or "").lower())
    return {"items": out, "count": len(out)}


@router.get("/_discounts")
async def list_discounts(shop_id: str, db: AsyncSession = Depends(get_db)):
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        try:
            data = await client.get_discount_list("ongoing")
        except Exception as e:
            return {"error": pesan_galat(e)[:300]}
    resp = data.get("response") or {}
    dl = resp.get("discount_list") or []
    return {"count": len(dl), "discounts": [
        {"id": d.get("discount_id"), "name": d.get("discount_name"),
         "start": d.get("start_time"), "end": d.get("end_time")} for d in dl[:10]]}


@router.get("/_discount-items")
async def discount_items(shop_id: str, discount_id: int, db: AsyncSession = Depends(get_db)):
    client = await ShopeeClient.from_db(db, shop_id)
    await db.commit()
    items, info, page = [], {}, 1
    async with client:
        while True:
            try:
                data = await client._get("/api/v2/discount/get_discount", {
                    "discount_id": discount_id, "page_no": page, "page_size": 100})
            except Exception as e:
                return {"error": pesan_galat(e)[:300]}
            resp = data.get("response") or {}
            info = info or {k: resp.get(k) for k in ("discount_name", "status", "start_time", "end_time")}
            batch = resp.get("item_list") or []
            for it in batch:
                models = it.get("model_list") or []
                items.append({
                    "item_id": it.get("item_id"), "nama": it.get("item_name"),
                    "harga_asli": it.get("item_original_price"),
                    "harga_promo": it.get("item_promotion_price"),
                    "varian": [{"model_id": m.get("model_id"), "nama": m.get("model_name"),
                                "harga_asli": m.get("model_original_price"),
                                "harga_promo": m.get("model_promotion_price"),
                                "stok_promo": m.get("model_promotion_stock")} for m in models],
                })
            if not resp.get("more") or not batch:
                break
            page += 1
    return {**info, "items": items}


class PriceChangeIn(BaseModel):
    seller_sku: str = Field(..., min_length=1)
    price:      float = Field(..., gt=0)


class PreviewIn(BaseModel):
    shop_id: str
    changes: list[PriceChangeIn] = Field(..., min_length=1, max_length=50)


class ExecuteIn(BaseModel):
    shop_id: str
    confirmation_token: str = Field(..., min_length=16)


class AddonSubIn(BaseModel):
    seller_sku: str
    price: float = Field(..., gt=0)

class AddonPreviewIn(BaseModel):
    shop_id: str
    name: str = Field(..., min_length=3, max_length=25)  # batas keras Shopee
    main_seller_skus: list[str] = Field(..., min_length=1, max_length=5)
    sub_items: list[AddonSubIn] = Field(..., min_length=1, max_length=20)
    days: int = Field(30, ge=1, le=180)


@router.post("/addon/preview")
async def preview_addon(body: AddonPreviewIn, db: AsyncSession = Depends(get_db)):
    all_skus = list(body.main_seller_skus) + [s.seller_sku for s in body.sub_items]
    rows = (await db.execute(
        select(ShopeeStockSnapshot).where(ShopeeStockSnapshot.seller_sku.in_(all_skus))
    )).scalars().all()
    snap = {r.seller_sku: r for r in rows}
    today = datetime.now(timezone.utc).date()
    hpp_map = await get_hpp_bulk(db, [(s, today) for s in [x.seller_sku for x in body.sub_items]], marketplace="shopee")

    errors, warnings = [], []
    main_ids: list[int] = []
    for sku in body.main_seller_skus:
        r = snap.get(sku)
        if not r or not r.shopee_item_id:
            errors.append(f"utama {sku}: tak ada di Shopee")
        elif int(r.shopee_item_id) not in main_ids:
            main_ids.append(int(r.shopee_item_id))

    subs, sub_view = [], []
    for s in body.sub_items:
        r = snap.get(s.seller_sku)
        hpp = hpp_map.get((s.seller_sku, today))
        iss = []
        if not r or not r.shopee_item_id:
            iss.append("tak ada di Shopee")
        if hpp and s.price < hpp:
            iss.append(f"harga add-on ({s.price:,.0f}) < HPP ({hpp:,.0f})")
        if iss:
            errors.append(f"add-on {s.seller_sku}: {'; '.join(iss)}")
        else:
            subs.append({"item_id": int(r.shopee_item_id), "model_id": int(r.shopee_model_id or 0), "price": s.price})
        sub_view.append({"seller_sku": s.seller_sku, "price": s.price, "hpp": hpp,
                         "margin_pct": round((s.price-hpp)/s.price*100) if (hpp and s.price) else None, "issues": iss})

    token = None
    if main_ids and subs and not errors:
        token = secrets.token_urlsafe(24)
        start = int(datetime.now(timezone.utc).timestamp()) + 7200  # +2 jam (Shopee minta >1 jam)
        _pending[token] = {
            "kind": "addon", "shop_id": body.shop_id, "name": body.name,
            "main_ids": main_ids, "subs": subs,
            "sub_skus": [x.seller_sku for x in body.sub_items],
            "start": start, "end": start + body.days * 86400,
            "expires": datetime.now(timezone.utc) + timedelta(seconds=_TOKEN_TTL),
        }
    return {"action": "shopee_addon_create", "main_count": len(main_ids),
            "sub_items": sub_view, "confirmation_token": token,
            "warnings": warnings, "errors": errors, "ready_to_execute": bool(token)}


@router.post("/addon/execute")
async def execute_addon(
    body: ExecuteIn, request: Request,
    db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),
):
    pend = _pending.get(body.confirmation_token)
    if not pend or pend.get("kind") != "addon":
        raise HTTPException(400, "Token tidak valid. Ulangi preview.")
    if pend["expires"] < datetime.now(timezone.utc):
        _pending.pop(body.confirmation_token, None)
        raise HTTPException(400, "Token kadaluarsa. Ulangi preview.")
    if body.shop_id != pend["shop_id"]:
        raise HTTPException(400, "shop_id tidak sama dengan saat preview.")
    try:
        client = await ShopeeClient.from_db(db, body.shop_id)
        async with client:
            deal_id = await client.add_addon_deal(pend["name"], pend["start"], pend["end"])
            await client.add_addon_main_items(deal_id, pend["main_ids"])
            await client.add_addon_sub_items(deal_id, pend["subs"])
    except Exception as e:
        logger.exception("Shopee addon create error")
        return {"status": "error", "error": pesan_galat(e)[:300]}
    _pending.pop(body.confirmation_token, None)
    try:
        await log_action(db, user=user, action="SHOPEE_ADDON_CREATE",
                         resource_type="shopee_addon", resource_id=str(deal_id),
                         detail={"name": pend["name"], "main": pend["main_ids"],
                                 "subs": [s["item_id"] for s in pend["subs"]]},
                         ip_address=get_client_ip(request))
        await db.commit()
    except Exception as e:
        logger.warning("Audit addon gagal: %s", e)
    try:
        await catat(db, jenis="addon", marketplace="shopee", shop_id=pend["shop_id"],
                    external_id=str(deal_id), nama=pend["name"],
                    mulai_at=datetime.fromtimestamp(pend["start"], timezone.utc),
                    berakhir_at=datetime.fromtimestamp(pend["end"], timezone.utc),
                    skus=pend["sub_skus"], oleh=user.username, tujuan="cairkan stok mati")
        await db.commit()
    except Exception as e:
        await db.rollback()
        logger.warning("Catat hasil promo addon gagal: %s", e)
    return {"status": "ok", "add_on_deal_id": deal_id}


class FlashCreateIn(BaseModel):
    shop_id: str
    top_n: int = Field(15, ge=1, le=50)
    slot: str = Field("evening", pattern="^(evening|noon|next)$")
    day_offset: int = Field(1, ge=0, le=6)


@router.post("/flash/create")
async def create_flash(body: FlashCreateIn, request: Request,
                       db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    from services.shopee_promo import build_flash_sale
    try:
        res = await build_flash_sale(db, body.shop_id, body.top_n, body.slot, body.day_offset)
    except Exception as e:
        logger.exception("Shopee flash create error")
        return {"status": "error", "error": pesan_galat(e)[:300]}
    if res.get("status") == "ok":
        try:
            await log_action(db, user=user, action="SHOPEE_FLASH_CREATE",
                             resource_type="shopee_flash", resource_id=str(res["flash_sale_id"]),
                             detail={"slot": res["slot_wib"], "items": res.get("audit", [])[:50]},
                             ip_address=get_client_ip(request))
            await db.commit()
        except Exception as e:
            logger.warning("Audit flash gagal: %s", e)
    res.pop("audit", None)
    return res


class VoucherIn(BaseModel):
    shop_id: str
    name: str = Field(..., min_length=3, max_length=30)
    code: str = Field(..., min_length=1, max_length=5)
    reward_type: int = Field(1, ge=1, le=2)   # 1=potongan Rp, 2=persentase
    amount: float = Field(..., gt=0)          # Rp (type 1) atau % (type 2)
    max_discount: float | None = None
    min_spend: float = Field(0, ge=0)
    quantity: int = Field(100, ge=1)
    days: int = Field(30, ge=1, le=180)


@router.post("/voucher/create")
async def create_voucher(body: VoucherIn, request: Request,
                         db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    start = int(datetime.now(timezone.utc).timestamp()) + 3600
    payload = {
        "voucher_name": body.name,
        "voucher_code": body.code.upper(),
        "start_time": start,
        "end_time": start + body.days * 86400,
        "voucher_type": 1,
        "reward_type": body.reward_type,
        "usage_quantity": body.quantity,
        "min_basket_price": body.min_spend,
    }
    if body.reward_type == 1:
        payload["discount_amount"] = body.amount
    else:
        payload["percentage"] = int(body.amount)
        payload["max_price"] = body.max_discount or 0
    try:
        client = await ShopeeClient.from_db(db, body.shop_id)
        async with client:
            vid = await client.add_voucher(payload)
    except Exception as e:
        logger.exception("Shopee voucher create error")
        return {"status": "error", "error": pesan_galat(e)[:300]}
    try:
        await log_action(db, user=user, action="SHOPEE_VOUCHER_CREATE",
                         resource_type="shopee_voucher", resource_id=str(vid),
                         detail={"name": body.name, "code": body.code, "type": body.reward_type,
                                 "amount": body.amount, "min_spend": body.min_spend},
                         ip_address=get_client_ip(request))
        await db.commit()
    except Exception as e:
        logger.warning("Audit voucher gagal: %s", e)
    return {"status": "ok", "voucher_id": vid}


@router.get("/voucher/detail")
async def detail_voucher(shop_id: str, voucher_id: int | None = None, status: str = "expired",
                         db: AsyncSession = Depends(get_db)):
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        try:
            if voucher_id:
                return {"voucher": [await client.get_voucher(voucher_id)]}
            data = await client.get_voucher_list(status)
            ids = [v.get("voucher_id") for v in (data.get("response") or {}).get("voucher_list") or []][:20]
            return {"voucher": [await client.get_voucher(i) for i in ids if i]}
        except Exception as e:
            return {"error": pesan_galat(e)[:300]}


class VoucherUlangIn(BaseModel):
    shop_id: str
    voucher_id: int
    kode: str = Field(..., min_length=1, max_length=5, pattern="^[A-Za-z0-9]+$")
    hari: int = Field(30, ge=1, le=180)


class VoucherUlangEksekusiIn(BaseModel):
    shop_id: str
    confirmation_token: str = Field(..., min_length=16)


_pending_ulang: dict[str, dict] = {}


@router.post("/voucher/ulang/pratinjau")
async def pratinjau_voucher_ulang(body: VoucherUlangIn, db: AsyncSession = Depends(get_db)):
    client = await ShopeeClient.from_db(db, body.shop_id)
    async with client:
        lama = await client.get_voucher(body.voucher_id)
        if not lama:
            raise HTTPException(404, "Voucher tidak ditemukan.")
        item_lama = [int(i) for i in lama.get("item_id_list") or []]
        aktif, dibuang = [], []
        for i in range(0, len(item_lama), 50):
            d = await client._get("/api/v2/product/get_item_base_info",
                                  {"item_id_list": ",".join(str(x) for x in item_lama[i:i + 50])})
            ada = {int(it["item_id"]): it.get("item_status")
                   for it in ((d or {}).get("response") or {}).get("item_list") or []}
            for x in item_lama[i:i + 50]:
                (aktif if ada.get(x) == "NORMAL" else dibuang).append(
                    x if ada.get(x) == "NORMAL" else {"item_id": x, "status": ada.get(x) or "tidak ditemukan"})
    mulai = int(datetime.now(timezone.utc).timestamp()) + 600
    payload = {k: lama[k] for k in ("voucher_name", "voucher_type", "reward_type", "usage_quantity",
                                    "min_basket_price", "display_channel_list") if lama.get(k) is not None}
    payload.update({"voucher_code": body.kode.upper(), "start_time": mulai,
                    "end_time": mulai + body.hari * 86400})
    if lama.get("reward_type") == 2:
        payload.update({"percentage": lama.get("percentage"), "max_price": lama.get("max_price") or 0})
    else:
        payload["discount_amount"] = lama.get("discount_amount")
    if lama.get("voucher_type") == 2:
        payload["item_id_list"] = aktif
    errors = ["Semua produk voucher lama sudah tidak aktif."] if lama.get("voucher_type") == 2 and not aktif else []
    token = None
    if not errors:
        token = secrets.token_urlsafe(24)
        _pending_ulang[token] = {"shop_id": body.shop_id, "payload": payload, "dari": body.voucher_id,
                                 "expires": datetime.now(timezone.utc) + timedelta(seconds=_TOKEN_TTL)}
    wib = timezone(timedelta(hours=7))
    return {"voucher_lama": {k: lama.get(k) for k in ("voucher_id", "voucher_name", "voucher_code",
                                                      "start_time", "end_time", "current_usage")},
            "payload": payload, "produk_dibuang": dibuang,
            "mulai_wib": datetime.fromtimestamp(payload["start_time"], wib).strftime("%d/%m/%Y %H:%M"),
            "berakhir_wib": datetime.fromtimestamp(payload["end_time"], wib).strftime("%d/%m/%Y %H:%M"),
            "errors": errors, "confirmation_token": token, "valid_until_seconds": _TOKEN_TTL}


@router.post("/voucher/ulang/eksekusi")
async def eksekusi_voucher_ulang(body: VoucherUlangEksekusiIn, request: Request,
                                 db: AsyncSession = Depends(get_db),
                                 user: User = Depends(get_current_user)):
    """MENULIS ke Shopee: buat voucher dari pratinjau, lalu baca kembali voucher yang terbuat."""
    pend = _pending_ulang.pop(body.confirmation_token, None)
    if not pend or pend["expires"] < datetime.now(timezone.utc):
        raise HTTPException(400, "Token tidak valid / kedaluwarsa. Ulangi pratinjau.")
    if pend["shop_id"] != body.shop_id:
        raise HTTPException(400, "shop_id tidak cocok dgn token.")
    client = await ShopeeClient.from_db(db, body.shop_id)
    async with client:
        try:
            vid = await client.add_voucher(pend["payload"])
        except Exception as e:
            return {"status": "error", "error": pesan_galat(e)[:300],
                    "catatan": "Periksa daftar voucher sebelum mengulang, balasan gagal belum tentu tidak terbuat."}
        audit_error = None
        try:
            await log_action(db, user=user, action="SHOPEE_VOUCHER_ULANG", resource_type="shopee_voucher",
                             resource_id=str(vid), detail={"dari": pend["dari"], "payload": pend["payload"]},
                             ip_address=get_client_ip(request))
            await db.commit()
        except Exception:
            logger.exception("Audit voucher ulang gagal id=%s", vid)
            audit_error = "Voucher terbuat, tetapi audit gagal dicatat."
            try:
                await db.rollback()
            except Exception:
                logger.exception("Rollback audit voucher gagal id=%s", vid)
        try:
            baca = await client.get_voucher(vid)
        except Exception:
            logger.exception("Baca ulang voucher gagal id=%s", vid)
            return {"status": "perlu_pemeriksaan", "voucher_id": vid, "terbaca": None,
                    "audit_error": audit_error,
                    "catatan": "Voucher terbuat, tetapi baca ulang gagal. Periksa Shopee sebelum mengulang."}

    berbeda = []
    for key, nilai in pend["payload"].items():
        aktual = baca.get(key)
        if key in ("item_id_list", "display_channel_list") and isinstance(aktual, list):
            cocok = sorted(map(str, aktual)) == sorted(map(str, nilai))
        elif key == "voucher_code":
            # Shopee menambah awalan toko: kirim "PREM2" → terbaca "TKCOPREM2" (terbukti 16 Nov 2026).
            cocok = str(aktual or "").upper().endswith(str(nilai).upper())
        else:
            cocok = aktual == nilai
        if not cocok:
            berbeda.append(key)
    return {"status": "ok" if not berbeda and not audit_error else "perlu_pemeriksaan",
            "voucher_id": vid, "terbaca": baca, "field_berbeda": berbeda, "audit_error": audit_error}


@router.post("/voucher/delete")
async def delete_voucher(shop_id: str, voucher_id: int, db: AsyncSession = Depends(get_db)):
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        try:
            await client.delete_voucher(voucher_id)
            return {"status": "ok"}
        except Exception as e:
            return {"status": "error", "error": pesan_galat(e)[:200]}


@router.get("/voucher/list")
async def list_voucher(shop_id: str, status: str = "upcoming", db: AsyncSession = Depends(get_db)):
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        try:
            data = await client.get_voucher_list(status)
        except Exception as e:
            return {"error": pesan_galat(e)[:200]}
    vl = (data.get("response") or {}).get("voucher_list") or []
    return {"count": len(vl), "vouchers": [
        {"id": v.get("voucher_id"), "name": v.get("voucher_name"), "code": v.get("voucher_code")} for v in vl[:20]]}


@router.post("/flash/delete")
async def delete_flash(shop_id: str, flash_sale_id: int, db: AsyncSession = Depends(get_db)):
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        try:
            await client.delete_flash_sale(flash_sale_id)
            return {"status": "ok"}
        except Exception as e:
            return {"status": "error", "error": pesan_galat(e)[:200]}


class FlashDayIn(BaseModel):
    shop_id: str
    per_slot: int = Field(15, ge=1, le=50)
    day_offset: int = Field(1, ge=0, le=6)
    max_slots: int = Field(4, ge=1, le=8)


@router.post("/flash/day")
async def create_flash_day(body: FlashDayIn, db: AsyncSession = Depends(get_db),
                           user: User = Depends(get_current_user)):
    from services.shopee_promo import build_flash_sale_day
    try:
        return await build_flash_sale_day(db, body.shop_id, body.per_slot,
                                          body.day_offset, body.max_slots)
    except Exception as e:
        logger.exception("Shopee flash day error")
        return {"status": "error", "error": pesan_galat(e)[:300]}


@router.get("/flash/events")
async def flash_events(days: int = 14):
    from datetime import date as _date
    from services.event_calendar import flash_plan
    today = _date.today()
    out = []
    for i in range(max(1, min(days, 60))):
        d = today + timedelta(days=i)
        p = await flash_plan(d)
        if p["label"]:
            out.append({"tanggal": str(d), "event": p["label"],
                        "potongan_tambahan": p["boost"], "slot": p["slot"]})
    return {"status": "ok", "count": len(out), "events": out}


@router.get("/ads/probe")
async def probe_ads(shop_id: str, db: AsyncSession = Depends(get_db)):
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        try:
            data = await client.get_ads_campaign_ids(limit=200)
            resp = data.get("response") or {}
            ids = resp.get("campaign_id_list") or resp.get("campaign_list") or []
            from collections import Counter
            tipe = Counter(str(c.get("ad_type", "?")) for c in ids if isinstance(c, dict))
            non_produk = [c for c in ids if isinstance(c, dict)
                          and str(c.get("ad_type", "")).lower() not in ("manual", "auto", "")]
            return {"status": "ok", "akses": True, "jumlah_campaign": len(ids),
                    "per_tipe": dict(tipe), "non_produk": non_produk[:10]}
        except Exception as e:
            return {"status": "error", "akses": False, "error": pesan_galat(e)[:300]}


@router.get("/ads/saldo")
async def ads_saldo(shop_id: str, db: AsyncSession = Depends(get_db)):
    """Read only: the prepaid Shopee ads balance. Rp0 = no ad is shown, whatever the campaign status says."""
    from services.iklan_otomatis import saldo_iklan
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        saldo = await saldo_iklan(client)
    return {"shop_id": shop_id, "saldo": saldo, "terbaca": saldo is not None}


@router.get("/ads/probe-harian")
async def probe_ads_harian(days: int = 7, shop_id: str | None = None, db: AsyncSession = Depends(get_db)):
    from services.shopee_sync import get_connected_shop_ids
    shop_id = shop_id or next(iter(await get_connected_shop_ids(db)), None)
    if not shop_id:
        raise HTTPException(status_code=400, detail="Shopee belum terhubung.")
    akhir = datetime.now(timezone.utc) - timedelta(days=1)
    awal = akhir - timedelta(days=max(1, min(days, 14)) - 1)
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        raw = await client.fetch_ads_daily_raw(awal.strftime("%d-%m-%Y"), akhir.strftime("%d-%m-%Y"))
    resp = raw.get("response")
    hari = resp if isinstance(resp, list) else [x for v in (resp or {}).values() if isinstance(v, list) for x in v]
    return {"shop_id": shop_id, "jumlah_hari": len(hari), "kunci": sorted({k for h in hari if isinstance(h, dict) for k in h}),
            "contoh": hari[:3], "error": raw.get("error") or raw.get("message")}


@router.get("/ads/performance")
async def ads_performance(shop_id: str, days: int = 30, debug: bool = False,
                          db: AsyncSession = Depends(get_db)):
    from datetime import date as _date
    client = await ShopeeClient.from_db(db, shop_id)
    end = _date.today()
    start = end - timedelta(days=max(1, min(days, 90)))
    fmt = "%d-%m-%Y"
    async with client:
        try:
            ids_raw = await client.get_ads_campaign_ids()
            r0 = ids_raw.get("response") or {}
            lst = r0.get("campaign_id_list") or r0.get("campaign_list") or []
            # HANYA product ads — iklan toko/GMS ditolak endpoint ini
            cids = [int(c["campaign_id"]) for c in lst
                    if isinstance(c, dict) and c.get("campaign_id")
                    and str(c.get("ad_type", "")).lower() in ("manual", "auto", "")]
            if not cids:
                return {"status": "ok", "count": 0, "items": [],
                        "debug_ids": str(ids_raw)[:600]}
            # Batch 50 + toleran: satu campaign bermasalah tak menggagalkan sisanya
            setting = {"response": {"campaign_list": []}}
            perf = {"response": {"campaign_list": []}}
            for i in range(0, len(cids), 50):
                chunk = cids[i:i + 50]
                try:
                    r = await client.get_ads_campaign_settings(chunk)
                    setting["response"]["campaign_list"] += (r.get("response") or {}).get("campaign_list") or []
                except Exception as e:
                    logger.warning("Ads setting batch gagal: %s", str(e)[:120])
                try:
                    r = await client.get_ads_daily_performance(
                        chunk, start.strftime(fmt), end.strftime(fmt))
                    perf["response"]["campaign_list"] += (r.get("response") or {}).get("campaign_list") or []
                except Exception as e:
                    logger.warning("Ads performance batch gagal: %s", str(e)[:120])
        except Exception as e:
            return {"status": "error", "error": pesan_galat(e)[:400]}
    if debug:
        return {"setting": str(setting)[:1500], "perf": str(perf)[:1500]}

    item_of: dict[int, int] = {}
    nama_of: dict[int, str] = {}
    status_of: dict[int, str] = {}
    budget_of: dict[int, float] = {}
    for c in ((setting.get("response") or {}).get("campaign_list") or []):
        cid = c.get("campaign_id")
        if not cid:
            continue
        ci = c.get("common_info") or {}
        nama_of[int(cid)] = ci.get("ad_name") or ""
        status_of[int(cid)] = ci.get("campaign_status") or ""
        budget_of[int(cid)] = float(ci.get("campaign_budget") or 0)
        il = ci.get("item_id_list") or ([ci["item_id"]] if ci.get("item_id") else [])
        if il:
            item_of[int(cid)] = int(il[0])

    agg: dict[int, dict] = {}
    for c in ((perf.get("response") or {}).get("campaign_list") or []):
        cid = c.get("campaign_id")
        if not cid:
            continue
        a = agg.setdefault(int(cid), {"biaya": 0.0, "gmv": 0.0, "klik": 0, "impresi": 0, "order": 0})
        for d in (c.get("metrics_list") or []):
            a["biaya"] += float(d.get("expense") or 0)
            a["gmv"] += float(d.get("broad_gmv") or d.get("gmv") or 0)
            a["klik"] += int(d.get("clicks") or d.get("click") or 0)
            a["impresi"] += int(d.get("impression") or 0)
            a["order"] += int(d.get("broad_order") or d.get("order") or 0)

    rows = (await db.execute(select(ShopeeStockSnapshot))).scalars().all()
    sku_of = {int(r.shopee_item_id): r.seller_sku for r in rows if r.shopee_item_id}
    nama_prod = {int(r.shopee_item_id): r.product_name for r in rows if r.shopee_item_id}

    out = []
    aktif = {"ongoing", "scheduled", "ready", "paused"}
    # Gabungan pengaturan + performa: kampanye yang berjalan tanpa belanja
    # (mis. saldo iklan habis) tidak muncul di performa, tapi tetap berjalan.
    for cid in set(status_of) | set(agg):
        a = agg.get(cid) or {"biaya": 0.0, "gmv": 0.0, "klik": 0, "impresi": 0, "order": 0}
        if a["biaya"] <= 0 and (status_of.get(cid, "") or "").lower() not in aktif:
            continue
        iid = item_of.get(cid)
        roas = a["gmv"] / a["biaya"] if a["biaya"] else None
        out.append({
            "campaign_id": cid, "nama": nama_of.get(cid) or nama_prod.get(iid or 0) or "-",
            "seller_sku": sku_of.get(iid or 0), "item_id": iid,
            "biaya": round(a["biaya"]), "gmv": round(a["gmv"]),
            "roas": round(roas, 2) if roas else None,
            "klik": a["klik"], "impresi": a["impresi"], "order": a["order"],
            "status": status_of.get(cid, ""), "budget": budget_of.get(cid),
        })
    out.sort(key=lambda x: -x["biaya"])
    return {"status": "ok", "periode": f"{start} s/d {end}", "count": len(out), "items": out}


@router.get("/ads/rencana")
async def ads_rencana(shop_id: str, days: int = 7, budget_harian: float = 100_000,
                      db: AsyncSession = Depends(get_db)):
    """SIMULASI — penilaian untung/rugi tiap kampanye iklan produk + rencana
    jeda/pertahankan/nyalakan dalam batas budget harian. TIDAK menulis apa pun."""
    from datetime import date as _date
    from services.hpp_lookup import get_hpp_bulk
    from services.iklan_evaluasi import nilai_kampanye, roas_impas, susun_rencana
    from services.shopee_promo import fee_rate

    perf = await ads_performance(shop_id=shop_id, days=days, debug=False, db=db)
    if perf.get("status") != "ok":
        return perf

    rows = (await db.execute(select(ShopeeStockSnapshot).where(
        ShopeeStockSnapshot.status == "NORMAL"))).scalars().all()
    hari_ini = _date.today()
    hpp_map = await get_hpp_bulk(db, [(r.seller_sku, hari_ini) for r in rows if r.seller_sku],
                                 marketplace="shopee")
    # Kecepatan jual SEMUA kanal (alias-aware): Shopee sendiri hanya beberapa
    # pesanan/bulan, terlalu tipis untuk menilai produk mana yang terbukti laku.
    from services.stok_efektif import kecepatan as _kecepatan, _kunci as _kunci_sku, _peta_alias
    laju = await _kecepatan(db, 30)
    alias = await _peta_alias(db)

    def _laju(sku):
        k0 = _kunci_sku(sku)
        return laju.get(alias.get(("shopee", k0), k0), 0) if k0 else 0
    laku = {r.seller_sku: round(_laju(r.seller_sku)) for r in rows}
    fee = fee_rate("shopee")
    per_item: dict[int, dict] = {}
    for r in rows:
        if not r.shopee_item_id:
            continue
        d = per_item.setdefault(int(r.shopee_item_id), {
            "item_id": int(r.shopee_item_id), "nama": r.product_name or "", "stok": 0,
            "harga": None, "hpp": None, "unit_30hari": 0})
        d["stok"] += int(r.stock_qty or 0)
        d["unit_30hari"] += laku.get(r.seller_sku, 0)
        harga = float(r.price) if r.price else None
        hpp = hpp_map.get((r.seller_sku, hari_ini))
        # Varian paling tipis marginnya yang jadi patokan: harga terendah, HPP tertinggi.
        if harga and (d["harga"] is None or harga < d["harga"]):
            d["harga"] = harga
        if hpp and (d["hpp"] is None or float(hpp) > d["hpp"]):
            d["hpp"] = float(hpp)
    for d in per_item.values():
        d["roas_impas"] = roas_impas(d["harga"], d["hpp"], fee)
        d["margin_unit"] = (d["harga"] * (1 - fee) - d["hpp"]) if d["harga"] and d["hpp"] else None

    berjalan_status = {"ongoing", "scheduled", "ready"}
    kampanye, item_berjalan = [], set()
    for k in perf["items"]:
        d = per_item.get(k.get("item_id") or 0, {})
        n = nilai_kampanye(k["biaya"], k["gmv"], k["order"], d.get("roas_impas"), d.get("margin_unit"))
        jalan = (k.get("status") or "").lower() in berjalan_status
        if jalan and k.get("item_id"):
            item_berjalan.add(k["item_id"])
        kampanye.append({**k, **n, "berjalan": jalan, "stok": d.get("stok")})
    kandidat = [{**d, "roas_impas": round(d["roas_impas"], 2) if d["roas_impas"] else None,
                 "punya_kampanye_berjalan": d["item_id"] in item_berjalan}
                for d in per_item.values()]
    rencana = susun_rencana(kampanye, kandidat, budget_harian)
    return {"status": "ok", "simulasi": True, "periode": perf["periode"],
            "asumsi": {"biaya_marketplace_pct": round(fee * 100, 1), "hari": days},
            "kampanye": kampanye, "rencana": rencana,
            "kandidat_teratas": sorted(
                [c for c in kandidat if c["roas_impas"]],
                key=lambda c: (-(c["unit_30hari"]), c["roas_impas"]))[:15]}


@router.post("/ads/otomatis/jalankan")
async def ads_otomatis_jalankan(kabari: bool = False, db: AsyncSession = Depends(get_db)):
    """Jalankan pengatur iklan sekarang. Mengikuti saklar IKLAN_OTOMATIS_AKTIF:
    mati = simulasi (tidak mengubah apa pun), menyala = menjeda kampanye rugi."""
    from services.iklan_otomatis import jalankan
    return await jalankan(db, kabari=kabari)


@router.get("/ads/probe-tulis")
async def ads_probe_tulis(shop_id: str, db: AsyncSession = Depends(get_db)):
    client = await ShopeeClient.from_db(db, shop_id)
    hasil = {}
    async with client:
        for nama, jalan in (
            ("saldo", lambda: client._get("/api/v2/ads/get_total_balance")),
            ("rekomendasi_produk", lambda: client._get("/api/v2/ads/get_recommended_item_list")),
            ("ubah_manual", lambda: client._post("/api/v2/ads/edit_manual_product_ads", {
                "reference_id": "probe-0", "campaign_id": 0, "edit_action": "pause"})),
            ("ubah_auto", lambda: client._post("/api/v2/ads/edit_auto_product_ads", {
                "reference_id": "probe-0", "campaign_id": 0, "edit_action": "pause"})),
        ):
            try:
                hasil[nama] = {"status": "ok", "balasan": str(await jalan())[:500]}
            except Exception as e:  # noqa: BLE001 — probe: catat apa pun balasannya
                hasil[nama] = {"status": "galat", "pesan": pesan_galat(e)[:400]}
    return {"status": "ok", "hasil": hasil}


@router.get("/ams/ringkasan")
async def ams_ringkasan(db: AsyncSession = Depends(get_db)):
    from services.shopee_affiliate import ringkasan
    return await ringkasan(db)


@router.get("/ams/coba")
async def ams_coba(path: str = Query(..., pattern="^(get|query)_[a-z_]{3,60}$"),
                   params: str = Query("{}", max_length=500),
                   db: AsyncSession = Depends(get_db)):
    import json as _json
    from services.shopee_sync import get_connected_shop_ids
    try:
        extra = _json.loads(params)
        assert isinstance(extra, dict)
    except Exception:  # noqa: BLE001
        raise HTTPException(422, "params harus JSON objek")
    ids = await get_connected_shop_ids(db)
    if not ids:
        raise HTTPException(400, "Shopee belum terhubung.")
    try:
        client = await ShopeeClient.from_db(db, ids[0], app="ams")
    except Exception as e:  # noqa: BLE001
        return {"status": "belum_terhubung", "pesan": pesan_galat(e)[:200]}
    async with client:
        try:
            d = await client._get(f"/api/v2/ams/{path}", extra)
            return {"status": "ok", "balasan": str(d)[:3000]}
        except Exception as e:  # noqa: BLE001
            return {"status": "galat", "pesan": pesan_galat(e)[:400]}


@router.get("/ams/probe-kreator")
async def probe_kreator_ams(db: AsyncSession = Depends(get_db), _=Depends(require_role("superadmin"))):
    from services.shopee_undangan import _klien
    client = await _klien(db)
    async with client:
        d = await client._get("/api/v2/ams/get_recommended_affiliate_list", {"page_no": 1, "page_size": 2})
        c = await client._get("/api/v2/ams/get_targeted_campaign_list", {"page_no": 1, "page_size": 3})
    daftar = ((d or {}).get("response") or {}).get("affiliate_list") or []
    kampanye = ((c or {}).get("response") or {}).get("campaign_list") or []
    return {"kampanye": [{k: str(v)[:80] for k, v in x.items()} for x in kampanye[:3]],
            "kunci": sorted(daftar[0].keys()) if daftar else [],
            "contoh": {k: (str(v)[:160]) for k, v in (daftar[0].items() if daftar else [])}}


@router.get("/ams/undangan/rencana")
async def ams_undangan_rencana(maks: int = Query(5, ge=1, le=10), db: AsyncSession = Depends(get_db),
                               _=Depends(require_role("superadmin"))):
    from services.shopee_undangan import rencana
    try:
        return await rencana(db, maks)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Shopee: {pesan_galat(e)[:250]}")


class UndanganKirim(BaseModel):
    kreator_ids: list[int] = Field(min_length=1, max_length=10)
    item_ids: list[int] = Field(min_length=1, max_length=5)


@router.post("/ams/undangan/kirim", dependencies=[Depends(tolak_tulis_marketplace_di_staging)])
async def ams_undangan_kirim(request: Request, isi: UndanganKirim, konfirmasi: bool = Query(False),
                             db: AsyncSession = Depends(get_db), user: User = Depends(require_role("superadmin"))):
    """MENULIS KE SHOPEE — buat satu targeted campaign (kreator + produk + komisi), lalu dibaca ulang."""
    if not konfirmasi:
        raise HTTPException(400, "konfirmasi=false. Lihat /ams/undangan/rencana dulu.")
    from services.shopee_undangan import kirim
    from services.telegram_notify import notify_write_execute
    hasil = await kirim(db, isi.kreator_ids, isi.item_ids, user=user, ip=get_client_ip(request))
    await notify_write_execute(action="SHOPEE_UNDANG_KREATOR", user=user.username,
                               summary=f"Undangan Shopee: {hasil.get('status')}, cocok dibaca ulang {hasil.get('cocok')}"
                                       + (f" ({hasil.get('galat')})" if hasil.get("galat") else ""),
                               status="ok" if hasil.get("status") == "ok" else "gagal")
    return hasil


_AMS_TULIS = ("create_new_targeted_campaign", "edit_product_list_of_targeted_campaign",
              "edit_affiliate_list_of_targeted_campaign")


@router.get("/ams/skema-tulis")
async def ams_skema_tulis(path: str = Query(..., pattern="^(create_new|edit)_[a-z_]{3,60}$"),
                          body: str = Query("{}", max_length=800),
                          db: AsyncSession = Depends(get_db),
                          _=Depends(require_role("superadmin"))):
    """Diagnostic: cari parameter wajib endpoint TULIS AMS dari pesan galat Shopee. Body yang dikirim
    harus SENGAJA tidak sah (kosong, campaign_id 0, tanpa produk/affiliate, waktu lampau) sehingga tidak
    ada campaign atau undangan yang terbuat. Penjaga: body berisi affiliate_list/item_list tidak kosong ditolak."""
    import json as _json
    from services.shopee_sync import get_connected_shop_ids
    if path not in _AMS_TULIS:
        raise HTTPException(422, "path tidak dikenal")
    try:
        isi = _json.loads(body)
        assert isinstance(isi, dict)
    except Exception:  # noqa: BLE001
        raise HTTPException(422, "body harus JSON objek")
    if any(isinstance(v, list) and v for k, v in isi.items() if "affiliate" in k or "item" in k):
        raise HTTPException(422, "Probe tidak boleh berisi affiliate/produk (bisa membuat undangan sungguhan).")
    ids = await get_connected_shop_ids(db)
    if not ids:
        raise HTTPException(400, "Shopee belum terhubung.")
    client = await ShopeeClient.from_db(db, ids[0], app="ams")
    async with client:
        try:
            d = await client._post(f"/api/v2/ams/{path}", isi)
            return {"status": "ok", "balasan": str(d)[:1500]}
        except Exception as e:  # noqa: BLE001
            return {"status": "galat", "pesan": pesan_galat(e)[:500]}


@router.get("/ams/probe")
async def ams_probe(shop_id: str, app: str = Query("ams", pattern="^(ams|utama)$"),
                    db: AsyncSession = Depends(get_db)):
    try:
        client = await ShopeeClient.from_db(db, shop_id, app=app)
    except ValueError as e:
        return {"status": "belum_terhubung", "pesan": pesan_galat(e)}
    hasil = {}
    async with client:
        for nama, path, params in (
            # Parameter terbukti 23 Nov 2026 lewat /ams/coba: tanggal YYYYMMDD, order_type wajib.
            ("waktu_data", "/api/v2/ams/get_performance_data_update_time", {"marker_type": "AmsMarker"}),
            ("kinerja_toko", "/api/v2/ams/get_shop_performance", {
                "period_type": "Last30d", "order_type": "ConfirmedOrder",
                "start_date": (datetime.now(timezone.utc) - timedelta(days=31)).strftime("%Y%m%d"),
                "end_date": (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y%m%d")}),
            ("kreator_disarankan", "/api/v2/ams/get_recommended_affiliate_list", {"page_no": 1, "page_size": 10}),
            ("daftar_kreator", "/api/v2/ams/query_affiliate_list", {"page_no": 1, "page_size": 1}),
            ("kampanye_terbuka", "/api/v2/ams/get_open_campaign_added_product", {"page_no": 1, "page_size": 1}),
        ):
            try:
                d = await client._get(path, params) if params else await client._get(path)
                hasil[nama] = {"status": "ok", "balasan": str(d)[:400]}
            except Exception as e:  # noqa: BLE001 — probe: catat apa pun balasannya
                hasil[nama] = {"status": "galat", "pesan": pesan_galat(e)[:300]}
    return {"status": "ok", "hasil": hasil}


@router.post("/flash/cleanup")
async def cleanup_flash(shop_id: str, db: AsyncSession = Depends(get_db)):
    from services.shopee_promo import cleanup_empty_flash_sales
    try:
        return await cleanup_empty_flash_sales(db, shop_id)
    except Exception as e:
        logger.exception("Shopee flash cleanup error")
        return {"status": "error", "error": pesan_galat(e)[:300]}


@router.get("/flash/list")
async def flash_list(shop_id: str, db: AsyncSession = Depends(get_db)):
    client = await ShopeeClient.from_db(db, shop_id)
    now = int(datetime.now(timezone.utc).timestamp())
    out = []
    async with client:
        for st in (1, 2):
            try:
                for fs in await client.get_flash_sale_list(st, now - 86400, now + 30 * 86400):
                    fid = fs.get("flash_sale_id")
                    if not fid:
                        continue
                    try:
                        n = len(await client.get_flash_sale_items(int(fid)))
                    except Exception:
                        n = None
                    out.append({"flash_sale_id": int(fid), "status": fs.get("status"),
                                "start_time": fs.get("start_time"), "items": n})
            except Exception as e:
                return {"status": "error", "error": pesan_galat(e)[:300], "partial": out}
    return {"status": "ok", "count": len(out), "flash_sales": out}


@router.get("/flash/items")
async def flash_items(shop_id: str, db: AsyncSession = Depends(get_db)):
    client = await ShopeeClient.from_db(db, shop_id)
    await db.commit()
    now = int(datetime.now(timezone.utc).timestamp())
    out = []
    async with client:
        for st in (1, 2):
            for fs in await client.get_flash_sale_list(st, now - 86400, now + 30 * 86400):
                fid = fs.get("flash_sale_id")
                if not fid:
                    continue
                data = await client._get("/api/v2/shop_flash_sale/get_shop_flash_sale_items", {
                    "flash_sale_id": int(fid), "offset": 0, "limit": 100})
                resp = data.get("response") or {}
                nama = {i.get("item_id"): i.get("item_name") for i in (resp.get("item_info") or [])}
                for m in resp.get("models") or []:
                    if m.get("status") != 1:
                        continue
                    out.append({"flash_sale_id": int(fid), "mulai": fs.get("start_time"),
                                "selesai": fs.get("end_time"), "item_id": m.get("item_id"),
                                "nama": nama.get(m.get("item_id")), "model": m.get("model_name"),
                                "harga_asli": m.get("original_price"),
                                "harga_flash": m.get("input_promotion_price") or m.get("promotion_price"),
                                "stok": m.get("campaign_stock"),
                                "mentah": {k: v for k, v in m.items() if "price" in k}})
    return {"jumlah": len(out), "items": out}


@router.get("/flash/slots")
async def flash_slots(shop_id: str, db: AsyncSession = Depends(get_db)):
    client = await ShopeeClient.from_db(db, shop_id)
    now = int(datetime.now(timezone.utc).timestamp())
    async with client:
        try:
            data = await client.get_flash_sale_slots(now, now + 7 * 86400)
        except Exception as e:
            return {"error": pesan_galat(e)[:300]}
    resp = data.get("response")
    if isinstance(resp, dict):
        sl = resp.get("time_slot_list") or []
    elif isinstance(resp, list):
        sl = resp
    else:
        sl = []
    out = []
    for s in sl[:40]:
        st = s.get("start_time"); en = s.get("end_time")
        wib = datetime.fromtimestamp(st, timezone(timedelta(hours=7))) if st else None
        out.append({"timeslot_id": s.get("timeslot_id"),
                    "wib": wib.strftime("%a %d %b %H:%M") if wib else None,
                    "start": st, "end": en})
    return {"count": len(out), "slots": out}


@router.get("/addon/list")
async def list_addon(shop_id: str, status: str = "upcoming", db: AsyncSession = Depends(get_db)):
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        try:
            data = await client.get_addon_deal_list(status)
        except Exception as e:
            return {"error": pesan_galat(e)[:300]}
    resp = data.get("response") or {}
    dl = resp.get("add_on_deal_list") or []
    return {"count": len(dl), "deals": [
        {"id": d.get("add_on_deal_id"), "name": d.get("add_on_deal_name"),
         "start": d.get("start_time"), "end": d.get("end_time")} for d in dl[:20]]}


@router.post("/addon/delete")
async def delete_addon(shop_id: str, deal_id: int, db: AsyncSession = Depends(get_db)):
    """Hapus Add-on Deal (hanya bisa sebelum mulai)."""
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        try:
            await client.delete_addon_deal(deal_id)
            return {"status": "ok"}
        except Exception as e:
            return {"status": "error", "error": pesan_galat(e)[:200]}


@router.post("/price/preview")
async def preview_price(body: PreviewIn, db: AsyncSession = Depends(get_db)):
    skus = [c.seller_sku for c in body.changes]
    rows = (await db.execute(
        select(ShopeeStockSnapshot).where(ShopeeStockSnapshot.seller_sku.in_(skus))
    )).scalars().all()
    snap = {r.seller_sku: r for r in rows}

    today = datetime.now(timezone.utc).date()
    hpp_map = await get_hpp_bulk(db, [(s, today) for s in skus], marketplace="shopee")

    items, by_item, audit, warnings, errors = [], defaultdict(list), [], [], []
    for c in body.changes:
        r = snap.get(c.seller_sku)
        hpp = hpp_map.get((c.seller_sku, today))
        cur = float(r.price) if r and r.price is not None else None
        issues = []
        if not r or not r.shopee_item_id:
            issues.append("SKU tak ada di katalog Shopee")
        if hpp and c.price < hpp:
            issues.append(f"harga ({c.price:,.0f}) < HPP ({hpp:,.0f}), jual rugi")
        elif (w := peringatan_harga(c.seller_sku, c.price, hpp, "shopee")):
            warnings.append(w)
        if cur and abs(c.price - cur) / cur * 100 > 50:
            warnings.append(f"{c.seller_sku}: harga berubah {abs(c.price-cur)/cur*100:.0f}% (cek typo)")

        if issues:
            errors.append(f"{c.seller_sku}: {'; '.join(issues)}")
        else:
            by_item[int(r.shopee_item_id)].append(
                {"model_id": int(r.shopee_model_id or 0), "price": c.price})
            audit.append({"seller_sku": c.seller_sku, "old_price": cur, "new_price": c.price})
        items.append({
            "seller_sku":    c.seller_sku,
            "item_id":       r.shopee_item_id if r else None,
            "current_price": cur,
            "new_price":     c.price,
            "hpp":           hpp,
            "margin_pct":    round((c.price - hpp) / c.price * 100) if (hpp and c.price) else None,
            "issues":        issues,
        })

    token = None
    if by_item and not errors:
        token = secrets.token_urlsafe(24)
        _pending[token] = {
            "shop_id": body.shop_id, "by_item": dict(by_item), "audit": audit,
            "expires": datetime.now(timezone.utc) + timedelta(seconds=_TOKEN_TTL),
        }

    return {
        "action": "shopee_price_update",
        "items": items,
        "confirmation_token": token,
        "valid_until_seconds": _TOKEN_TTL,
        "warnings": warnings,
        "errors": errors,
        "meta": {"total": len(items), "valid": len(audit)},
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
    if not pend:
        raise HTTPException(400, "Token tidak valid / sudah dipakai. Ulangi preview.")
    if pend["expires"] < datetime.now(timezone.utc):
        _pending.pop(body.confirmation_token, None)
        raise HTTPException(400, "Token kadaluarsa (>5 menit). Ulangi preview.")
    if pend["shop_id"] != body.shop_id:
        raise HTTPException(400, "shop_id tidak cocok dgn token.")

    # Harga jual Shopee = harga promo di kampanye Diskon aktif ("Promo Toko").
    # Item YANG ADA di kampanye → update_discount_item; yg TIDAK → update_price
    # (harga dasar). Routing per-model berdasar keanggotaan kampanye.
    updated, errs = 0, []
    try:
        client = await ShopeeClient.from_db(db, body.shop_id)
        async with client:
            # Bisa ada beberapa Diskon berjalan sekaligus; tiap varian harus diubah di
            # Diskon tempat ia berada, bukan di "yang pertama" (itu membuat update_price
            # ditolak Shopee untuk item yang sedang dalam diskon).
            data = await client.get_discount_list("ongoing")
            aktif_ids = [int(d["discount_id"]) for d in
                         ((data.get("response") or {}).get("discount_list") or [])]
            anggota: dict[int, set] = {}
            for did in aktif_ids:
                anggota[did] = await client.get_discount_members(did)

            in_disc: dict[int, list[dict]] = {}
            base_by_item: dict[int, list] = {}
            for iid, models in pend["by_item"].items():
                b_models = []
                per_disc: dict[int, list] = {}
                for m in models:
                    did = next((d for d in aktif_ids if (iid, m["model_id"]) in anggota[d]), None)
                    if did is None:
                        b_models.append(m)
                    else:
                        per_disc.setdefault(did, []).append(m)
                for did, ms in per_disc.items():
                    in_disc.setdefault(did, []).append({"item_id": iid, "model_list": ms})
                if b_models:
                    base_by_item[iid] = b_models

            for did, daftar in in_disc.items():
                try:
                    res = await client.update_discount_item(did, daftar)
                    err_list = (res.get("response") or {}).get("error_list") or []
                    errs += [f"item {e.get('item_id')}: {e.get('fail_message') or e.get('fail_error')}" for e in err_list]
                    updated += sum(len(x["model_list"]) for x in daftar) - len(err_list)
                except Exception as e:
                    errs.append(f"diskon {did}: {str(e)[:150]}")
            for iid, b_models in base_by_item.items():
                try:
                    await client.update_price(iid, [{"model_id": m["model_id"], "original_price": m["price"]} for m in b_models])
                    updated += len(b_models)
                except Exception as e:
                    errs.append(f"item {iid} (harga dasar): {str(e)[:120]}")
    except Exception as e:
        logger.exception("Shopee price execute error")
        return {"status": "error", "error": pesan_galat(e)[:300]}

    _pending.pop(body.confirmation_token, None)
    logger.info("AUDIT shopee_price_update shop=%s items=%d", body.shop_id, updated)
    try:
        await log_action(
            db, user=user, action="SHOPEE_PRICE_UPDATE",
            resource_type="shopee_price", resource_id=body.shop_id,
            detail={"items": pend.get("audit", []), "errors": errs},
            ip_address=get_client_ip(request),
        )
        await db.commit()
    except Exception as e:
        logger.warning("Audit log shopee price gagal: %s", e)

    # Refresh snapshot di BACKGROUND (sync penuh Shopee lambat → cegah 502).
    import asyncio
    from config.database import AsyncSessionLocal

    async def _refresh(shop_id: str):
        try:
            async with AsyncSessionLocal() as bg:
                from services.shopee_inventory import sync_shopee_inventory
                await sync_shopee_inventory(bg, shop_id)
        except Exception as e:
            logger.warning("Refresh snapshot Shopee (bg) gagal: %s", e)
    asyncio.create_task(_refresh(body.shop_id))

    status = "ok" if not errs else ("partial" if updated else "error")
    return {"status": status, "updated": updated, "errors": errs}


@router.get("/promo/penahan-stok")
async def promo_penahan_stok(
    shop_id: str = Query(...),
    hari: int = Query(14, ge=1, le=60, description="Jangkauan flash sale ke depan"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin", "staff")),
):
    """Diagnostic HANYA-BACA — promo Shopee mana yang sedang menahan stok.

    Latar: 31 SKU punya stok di TikTok tapi `stock_available` 0 di Shopee,
    288 unit, dan hampir semuanya ter-reserve PENUH (qty 10 reserved 10).
    Pola itu tanda stok dialokasikan habis ke sebuah promo — tapi
    `promotions.synced_products` kosong untuk baris Shopee, jadi dari basis
    data sendiri tidak terbaca promo mana yang memegangnya.

    Dibaca langsung dari Shopee: daftar flash sale beserta itemnya, plus
    diskon yang sedang berjalan. Tidak membuat, mengubah, atau menghapus
    apa pun.
    """
    from services.shopee_client import ShopeeClient

    client = await ShopeeClient.from_db(db, shop_id)
    await db.commit()

    hasil: dict = {"flash_sale": [], "diskon": [], "galat": []}
    async with client:
        import time as _t
        now = int(_t.time())
        for label, st in (("berjalan", 1), ("akan datang", 2)):
            try:
                for fs in await client.get_flash_sale_list(st, now, now + hari * 86400):
                    fid = fs.get("flash_sale_id")
                    try:
                        items = await client.get_flash_sale_items(int(fid))
                    except Exception as e:
                        items = []
                        hasil["galat"].append(f"items {fid}: {str(e)[:120]}")
                    hasil["flash_sale"].append({
                        "flash_sale_id": fid,
                        "status": label,
                        "mulai": fs.get("start_time"),
                        "selesai": fs.get("end_time"),
                        "jumlah_item": len(items),
                        "item": [{
                            "item_id": it.get("item_id"),
                            "model_id": it.get("model_id"),
                            "stok_dialokasikan": it.get("campaign_stock") or it.get("stock"),
                        } for it in items[:200]],
                    })
            except Exception as e:
                hasil["galat"].append(f"flash_sale {label}: {str(e)[:160]}")

        try:
            d = await client.get_discount_list("ongoing")
            hasil["diskon"] = [{
                "discount_id": x.get("discount_id"),
                "nama": x.get("discount_name"),
                "mulai": x.get("start_time"),
                "selesai": x.get("end_time"),
            } for x in (d.get("discount_list") or d.get("response", {}).get("discount_list") or [])]
        except Exception as e:
            hasil["galat"].append(f"diskon: {str(e)[:160]}")

    return hasil


@router.get("/bundle/list")
async def bundle_list(shop_id: str = Query(...), db: AsyncSession = Depends(get_db),
                      user: User = Depends(require_role("superadmin", "staff"))):
    klien = await ShopeeClient.from_db(db, shop_id)
    await db.commit()
    hasil = []
    async with klien:
        for ts, label in ((1, "akan_datang"), (2, "berjalan")):
            for d in await klien.get_bundle_deal_list(ts):
                bid = d.get("bundle_deal_id")
                try:
                    item = [i.get("item_id") for i in await klien.get_bundle_deal_items(bid)]
                except Exception as e:  # noqa: BLE001
                    item = f"galat: {str(e)[:120]}"
                hasil.append({"status": label, "id": bid, "nama": d.get("name"),
                              "mulai": d.get("start_time"), "selesai": d.get("end_time"),
                              "aturan": d.get("rule") or d.get("bundle_deal_rule"), "item": item})
    return {"jumlah": len(hasil), "bundel": hasil}


@router.post("/bundle/stok-mati")
async def bundle_stok_mati(
    shop_id: str = Query(...),
    hari: int = Query(14, ge=1, le=60),
    maks_produk: int = Query(20, ge=1, le=50),
    terapkan: bool = Query(False, description="False = pratinjau saja"),
    hanya: str | None = Query(None, description="koma: kunci produk saja, mis. camelia,dahlia"),
    pct_tetap: int | None = Query(None, ge=5, le=20,
                                  description="persentase dipaksa owner (wajib bersama `hanya`); "
                                              "bersih setelah biaya tetap ≥70% HPP"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin", "staff")),
):
    from services.shopee_promo import susun_bundle_stok_mati
    if pct_tetap and not hanya:
        raise HTTPException(status_code=422, detail="pct_tetap hanya boleh bersama `hanya`.")
    return await susun_bundle_stok_mati(db, shop_id, hari=hari,
                                        maks_produk=maks_produk,
                                        terapkan=terapkan,
                                        hanya=[h for h in (hanya or "").split(",") if h.strip()] or None,
                                        pct_tetap=pct_tetap)


@router.get("/probe-retur")
async def probe_retur_shopee(
    hari: int = Query(90, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    """Diagnostic HANYA-BACA — alasan retur + foto bukti dari sisi Shopee.

    Hanya `get_return_list` dan `get_return_detail`. Endpoint
    `confirm` / `dispute` / `offer` SENGAJA tidak disentuh — itu bertindak
    atas sengketa pelanggan yang sedang berjalan dan tidak bisa ditarik.
    """
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi", "marketplace": "shopee"}
    await db.commit()

    sampai = int(_dt.now(_tz.utc).timestamp())
    sejak = int((_dt.now(_tz.utc) - _td(days=hari)).timestamp())

    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()

    hasil = []
    async with client:
        path = "/api/v2/returns/get_return_list"
        try:
            # Shopee menolak rentang > 15 hari (`error_param`), kendala yang
            # sama seperti `get_all_cpc_ads_daily_performance`. Jadi jendela
            # dipotong dan ditelusuri mundur sampai ketemu retur pertama —
            # bukan sekali panggil lalu menyimpulkan "tidak ada retur".
            daftar, dicoba_potong = [], 0
            akhir_p = sampai
            while akhir_p > sejak and not daftar:
                awal_p = max(sejak, akhir_p - 15 * 86400)
                dicoba_potong += 1
                data = await client._get(path, {"page_no": 0, "page_size": 20,
                                                "create_time_from": awal_p,
                                                "create_time_to": akhir_p})
                isi = (data or {}).get("response") or data or {}
                daftar = isi.get("return") or isi.get("return_list") or []
                akhir_p = awal_p - 1
            contoh = daftar[0] if daftar else {}
            hasil.append({"nama": "get_return_list", "path": path, "status": "HIDUP",
                          "jumlah": len(daftar), "potongan_15hari_ditelusuri": dicoba_potong,
                          "field_satu_baris": sorted(contoh.keys()) if isinstance(contoh, dict) else [],
                          "ada_alasan": [k for k in (contoh or {}) if "reason" in k.lower()],
                          "ada_gambar": [k for k in (contoh or {}) if "image" in k.lower() or "photo" in k.lower()]})
            sn = (contoh or {}).get("return_sn") if isinstance(contoh, dict) else None
            if sn:
                p2 = "/api/v2/returns/get_return_detail"
                try:
                    d2 = await client._get(p2, {"return_sn": sn})
                    isi2 = (d2 or {}).get("response") or d2 or {}
                    hasil.append({"nama": "get_return_detail", "path": p2, "status": "HIDUP",
                                  "field": sorted(isi2.keys()) if isinstance(isi2, dict) else [],
                                  "ada_gambar": [k for k in (isi2 or {}) if "image" in k.lower() or "photo" in k.lower()],
                                  "cuplikan": str(isi2)[:800]})
                except Exception as e:
                    hasil.append({"nama": "get_return_detail", "path": p2,
                                  "status": "gagal", "error": pesan_galat(e)[:200]})
        except Exception as e:
            hasil.append({"nama": "get_return_list", "path": path,
                          "status": "gagal", "error": pesan_galat(e)[:200]})

    hidup = [h for h in hasil if h.get("status") == "HIDUP"]
    return {"status": "ok", "marketplace": "shopee", "shop_id": shop_ids[0],
            "hidup": len(hidup), "dicoba": len(hasil), "hasil": hasil}


@router.get("/retur/probe-aksi")
async def probe_aksi_retur(return_sn: str = Query(..., min_length=5, max_length=40),
                           db: AsyncSession = Depends(get_db)):
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids

    hasil: dict = {}
    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=400, detail="Shopee belum terhubung.")
    client = await ShopeeClient.from_db(db, shop_ids[0])
    async with client:
        for nama, path in (("detail", "/api/v2/returns/get_return_detail"),
                           ("solusi", "/api/v2/returns/get_available_solutions")):
            try:
                d = await client._get(path, {"return_sn": return_sn})
                r = (d or {}).get("response") or d or {}
                hasil[nama] = {k: v for k, v in r.items() if not isinstance(v, (list, dict))
                               and not any(x in k for x in ("user", "address", "phone", "name"))} \
                    if nama == "detail" else r
                if nama == "detail":
                    hasil["kunci_detail"] = sorted(r.keys())
            except Exception as e:  # noqa: BLE001
                hasil[f"galat_{nama}"] = str(e)[:300]
    return hasil


@router.post("/retur/sync")
async def sync_retur(
    hari: int = Query(90, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    from services.return_sync import sync_retur_shopee
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=400, detail="Shopee belum terhubung.")
    try:
        return await sync_retur_shopee(db, shop_ids[0], hari=hari)
    except Exception as e:
        pesan = str(e)
        if "return_requests" in pesan and ("does not exist" in pesan
                                           or "UndefinedTable" in pesan):
            raise HTTPException(
                status_code=503,
                detail=("Tabel `return_requests` belum ada. Jalankan migrasi "
                        "backend/db/migrations/044_return_requests.sql lebih "
                        "dulu (lewat konsol Neon)."),
            )
        raise


@router.get("/probe-waktu-order")
async def probe_waktu_order_shopee(
    hari: int = Query(30, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    """Diagnostic HANYA-BACA — stempel waktu apa yang tersedia dari Shopee.

    `shopee_sync` tidak pernah mengisi `delivered_time` (sama seperti
    `tiktok_sync` sebelum diperbaiki), sehingga penanda "barang sudah sampai
    lalu diretur" selalu False untuk Shopee — bukan karena tidak terjadi,
    melainkan karena tidak pernah diperiksa.

    Dua sumber diuji berdampingan: field waktu di `get_order_detail`, dan
    peristiwa di `get_tracking_info`. Mana yang benar-benar memuat waktu
    penerimaan ditentukan dari balasan nyata, bukan dari dokumentasi.
    """
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()

    sampai = int(_dt.now(_tz.utc).timestamp())
    sejak = int((_dt.now(_tz.utc) - _td(days=min(hari, 15))).timestamp())

    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()

    hasil = {}
    async with client:
        data = await client._get("/api/v2/order/get_order_list", {
            "time_range_field": "create_time", "time_from": sejak,
            "time_to": sampai, "page_size": 20, "order_status": "COMPLETED",
        })
        isi = (data or {}).get("response") or {}
        sns = [o.get("order_sn") for o in (isi.get("order_list") or []) if o.get("order_sn")]
        hasil["order_completed_ditemukan"] = len(sns)

        if sns:
            d = await client._get("/api/v2/order/get_order_detail", {
                "order_sn_list": ",".join(sns[:5]),
                "response_optional_fields": (
                    "buyer_username,recipient_address,item_list,order_status,"
                    "pay_time,ship_by_date,update_time,package_list"
                ),
            })
            daftar = ((d or {}).get("response") or {}).get("order_list") or []
            satu = daftar[0] if daftar else {}
            hasil["order_detail_field_waktu"] = {
                k: v for k, v in satu.items() if "time" in k.lower() or "date" in k.lower()
            }
            hasil["order_detail_semua_kunci"] = sorted(satu.keys())

            try:
                t = await client._get("/api/v2/logistics/get_tracking_info",
                                      {"order_sn": sns[0]})
                isi_t = (t or {}).get("response") or {}
                # Urutannya TERBARU DI DEPAN — `[-3:]` memberi peristiwa
                # tertua dan membuat "tidak ada status DELIVERED" terlihat
                # benar padahal cuma salah ujung.
                peristiwa = isi_t.get("tracking_info") or []
                hasil["tracking_info"] = {
                    "kunci": sorted(isi_t.keys()),
                    "jumlah_peristiwa": len(peristiwa),
                    "status_yang_muncul": sorted({str(e.get("logistics_status"))
                                                  for e in peristiwa}),
                    "peristiwa_terbaru": peristiwa[:4],
                }
            except Exception as e:
                hasil["tracking_info_error"] = str(e)[:200]

    return {"status": "ok", **hasil}


@router.get("/probe-resi")
async def probe_resi_shopee(
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()

    sampai = int(_dt.now(_tz.utc).timestamp())
    sejak = int((_dt.now(_tz.utc) - _td(days=14)).timestamp())

    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()

    hasil = []
    async with client:
        sn = None
        for status in ("READY_TO_SHIP", "PROCESSED"):
            try:
                d = await client._get("/api/v2/order/get_order_list", {
                    "time_range_field": "create_time", "time_from": sejak,
                    "time_to": sampai, "page_size": 20, "order_status": status,
                })
                daftar = ((d or {}).get("response") or {}).get("order_list") or []
                hasil.append({"nama": f"order {status}", "status": "HIDUP",
                              "jumlah": len(daftar)})
                if daftar and not sn:
                    sn = daftar[0].get("order_sn")
            except Exception as e:
                hasil.append({"nama": f"order {status}", "status": "gagal",
                              "error": pesan_galat(e)[:180]})

        if not sn:
            hasil.append({"nama": "catatan", "status": "-",
                          "error": "Tidak ada pesanan siap kirim 14 hari terakhir; "
                                   "jalur dokumen tidak bisa diuji tanpa itu."})
        else:
            for nama, path, params in (
                ("parameter kirim", "/api/v2/logistics/get_shipping_parameter",
                 {"order_sn": sn}),
                ("nomor resi", "/api/v2/logistics/get_tracking_number",
                 {"order_sn": sn}),
                ("parameter dokumen",
                 "/api/v2/logistics/get_shipping_document_parameter",
                 {"order_list": [{"order_sn": sn}]}),
            ):
                try:
                    d = await client._get(path, params)
                    isi = (d or {}).get("response") or d or {}
                    hasil.append({"nama": nama, "path": path, "status": "HIDUP",
                                  "kunci": sorted(isi.keys())[:12],
                                  "cuplikan": str(isi)[:400]})
                except Exception as e:
                    hasil.append({"nama": nama, "path": path, "status": "gagal",
                                  "error": pesan_galat(e)[:200]})

    hidup = [h for h in hasil if h.get("status") == "HIDUP"]
    return {"status": "ok", "hidup": len(hidup), "dicoba": len(hasil),
            "hasil": hasil,
            "catatan": ("Endpoint pembuat resi sengaja tidak dipanggil, "
                        "menghasilkan resi sungguhan atas pesanan pelanggan "
                        "dan tidak bisa ditarik kembali.")}


@router.get("/probe-atribut")
async def probe_atribut_shopee(
    category_id: int = Query(..., description="kategori yang mau dibaca syaratnya"),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    """Syarat satu kategori Shopee untuk membuat listing — HANYA BACA.

    get_attributes sudah ditarik Shopee (403 api_suspended); penggantinya
    get_attribute_tree, terbukti hidup lewat /probe-buat-produk. Di sini
    isinya dibaca: atribut mana yang WAJIB, bentuk masukannya apa, dan nilai
    apa saja yang boleh — tiga hal yang menentukan bentuk payload add_item.
    """
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()
    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()

    async with client:
        d = await client._get("/api/v2/product/get_attribute_tree",
                              {"category_id_list": str(category_id), "language": "id"})
        pohon = (((d or {}).get("response") or {}).get("list") or [{}])[0]
        atribut = []
        for a in pohon.get("attribute_tree") or []:
            nilai = [v.get("display_value_name") or v.get("original_value_name")
                     for v in (a.get("attribute_value_list") or [])[:8]]
            atribut.append({
                "attribute_id":   a.get("attribute_id"),
                "nama":           a.get("display_attribute_name") or a.get("original_attribute_name"),
                "wajib":          bool(a.get("mandatory")),
                "input_type":     a.get("input_type"),
                "format":         a.get("format_type"),
                "jumlah_nilai":   len(a.get("attribute_value_list") or []),
                "contoh_nilai":   nilai,
            })
        try:
            dm = await client._get("/api/v2/product/get_brand_list",
                                   {"category_id": category_id, "offset": 0,
                                    "page_size": 5, "status": 1})
            rm = (dm or {}).get("response") or {}
            merek = {"wajib": rm.get("is_mandatory"),
                     "contoh": [b.get("display_brand_name")
                                for b in (rm.get("brand_list") or [])[:5]]}
        except Exception as e:
            merek = {"error": pesan_galat(e)[:160]}

    # Bentuk balasan get_attribute_tree TIDAK sama dengan get_attributes yang
    # sudah ditarik — nama fieldnya beda, dan menebaknya menghasilkan None di
    # mana-mana. Dua atribut mentah ikut dikirim supaya namanya dibaca dari
    # balasan sungguhan, bukan dari ingatan.
    mentah = (pohon.get("attribute_tree") or [])[:2]
    return {
        "category_id": category_id,
        "total_atribut": len(atribut),
        "wajib": [a for a in atribut if a["wajib"]],
        "opsional": [a for a in atribut if not a["wajib"]][:15],
        "merek": merek,
        "mentah": mentah,
    }


# Dipakai hanya bila Shopee tidak menyarankan kategori apa pun. Bukan kategori
# "benar" untuk semua produk — 100370 adalah "Jaket".
KATEGORI_CADANGAN = 100370


async def _bahan_listing(db: AsyncSession):
    """Produk TikTok + cetakan dari listing Shopee yang sudah hidup.

    Logistik dan panduan ukuran DISALIN dari listing yang sudah diterima
    Shopee di toko ini, bukan dipilih sendiri: kanal pengiriman yang dipakai
    toko adalah keputusan penjual, dan menyalakan kanal yang tidak dipakai
    berarti menjanjikan layanan kirim yang tidak pernah disepakati.
    """
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=400, detail="Shopee belum terhubung.")
    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()
    async with client:
        d = await client._get("/api/v2/product/get_item_list", {
            "offset": 0, "page_size": 1, "item_status": "NORMAL"})
        item = ((d or {}).get("response") or {}).get("item") or []
        if not item:
            raise HTTPException(status_code=400,
                                detail="Tidak ada listing Shopee aktif sebagai cetakan.")
        d2 = await client._get("/api/v2/product/get_item_base_info",
                               {"item_id_list": str(item[0]["item_id"])})
        contoh = (((d2 or {}).get("response") or {}).get("item_list") or [{}])[0]
    logistik = [l["logistic_id"] for l in (contoh.get("logistic_info") or [])
                if l.get("enabled")]
    # Dua bentuk panduan ukuran hidup berdampingan di Shopee: `size_chart`
    # (image id, bentuk lama) dan `size_chart_id` (template, bentuk baru).
    # Keduanya disalin apa adanya — add_item menolak listing tanpa panduan
    # ukuran di kategori pakaian, dan menebak bentuk mana yang dia terima
    # berarti satu percobaan gagal lagi ke toko sungguhan.
    panduan = {"size_chart": contoh.get("size_chart"),
               "size_chart_id": contoh.get("size_chart_id")}
    return shop_ids[0], logistik, panduan


async def _produk_tiktok(db: AsyncSession, kunci: str):
    from sqlalchemy import select as _sel
    from models.models import TikTokStockSnapshot
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids
    from services.lazada_publish import _kunci

    from services.stock_sync import _STATUS_AKTIF

    rows = (await db.execute(
        _sel(TikTokStockSnapshot.tiktok_product_id, TikTokStockSnapshot.seller_sku,
             TikTokStockSnapshot.price, TikTokStockSnapshot.original_price,
             TikTokStockSnapshot.stock_available, TikTokStockSnapshot.status)
    )).all()
    cocok = [r for r in rows if _kunci(r.seller_sku) == kunci]
    if not cocok:
        raise HTTPException(status_code=404,
                            detail=f"Tidak ada produk TikTok dengan kunci '{kunci}'.")

    # HANYA listing yang masih tayang. Satu produk sering punya beberapa
    # listing di snapshot — yang lama sudah dinonaktifkan tapi barisnya tetap
    # tersimpan, lengkap dengan harga lamanya yang TIDAK sedang diskon.
    # Tanpa saringan ini, harga listing mati bisa menang atas harga jual yang
    # sebenarnya: Violet tercatat 125.000 (listing lama) padahal yang tayang
    # 65.900. Menerbitkan 125.000 ke Shopee berarti memasang harga yang tidak
    # pernah dipakai di kanal mana pun.
    aktif = [r for r in cocok if str(r.status or "").upper() in _STATUS_AKTIF]
    if not aktif:
        raise HTTPException(
            status_code=422,
            detail=(f"Produk '{kunci}' tidak punya listing TikTok yang masih "
                    f"tayang ({len(cocok)} baris semuanya nonaktif), harganya "
                    f"tidak bisa dipercaya sebagai patokan."))

    per_produk: dict[str, list] = {}
    for r in aktif:
        per_produk.setdefault(str(r.tiktok_product_id), []).append(r)
    product_id, baris = max(per_produk.items(), key=lambda kv: len(kv[1]))
    cocok = baris

    # Satu kunci bisa punya BEBERAPA listing aktif (duplikat, atau versi baru
    # yang dibuat tanpa menutup yang lama). Pilihannya dilaporkan, bukan
    # diambil diam-diam: dua listing Violet sama-sama aktif dengan harga 65.900
    # dan 125.000, dan memilih yang salah berarti menerbitkan harga yang
    # berbeda hampir dua kali lipat.
    kandidat = sorted(
        ({"tiktok_product_id": pid,
          "varian": len(rs),
          "status": sorted({str(x.status or "?").upper() for x in rs}),
          "harga": sorted({float(x.price or 0) for x in rs}),
          "harga_coret": sorted({float(x.original_price or 0) for x in rs}),
          "stok": sum(int(x.stock_available or 0) for x in rs),
          "dipakai": pid == product_id}
         for pid, rs in per_produk.items()),
        key=lambda x: (not x["dipakai"], -x["varian"]))

    harga = {str(r.seller_sku): float(r.price or 0) for r in cocok if r.seller_sku}
    harga["_default"] = max(harga.values()) if harga else 0
    # Harga coret ikut dibawa. Harga jual TikTok bisa jauh di bawah harga
    # listing karena promo yang sedang berjalan; menerbitkannya sebagai harga
    # dasar Shopee membuat produk permanen lebih murah di sana tanpa ada yang
    # pernah memutuskannya.
    coret = {str(r.seller_sku): float(getattr(r, "original_price", 0) or 0)
             for r in cocok if r.seller_sku}

    tt = await get_connected_shop_ids(db)
    if not tt:
        raise HTTPException(status_code=400, detail="TikTok belum terhubung.")
    client = await TikTokClient.from_db(db, tt[0])
    await db.commit()
    async with client:
        detail = await client._get(f"/product/202309/products/{product_id}", {})
    return detail, harga, coret, kandidat


@router.get("/publish/kelayakan-harga")
async def kelayakan_harga(
    kunci: str = Query(..., description="kunci produk, pisahkan dengan koma"),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    from datetime import date as _date, datetime as _dt, timedelta as _td, timezone as _tz
    from sqlalchemy import select as _sel, func as _f
    from models.models import CleanSales, TikTokStockSnapshot
    from services.hpp_lookup import get_hpp_bulk
    from services.lazada_publish import _kunci
    from services.stock_sync import _STATUS_AKTIF
    from services.status_pesanan import STATUS_BUCKET
    from api.report import build_listed_items

    daftar = [k.strip().lower() for k in (kunci or "").split(",") if k.strip()]
    if not daftar:
        raise HTTPException(status_code=400, detail="kunci wajib diisi.")
    minat = set(daftar)

    snap = (await db.execute(
        _sel(TikTokStockSnapshot.seller_sku, TikTokStockSnapshot.stock_available,
             TikTokStockSnapshot.status)
    )).all()
    sku_per_kunci: dict[str, set[str]] = {}
    stok_per_kunci: dict[str, int] = {}
    for r in snap:
        k = _kunci(r.seller_sku)
        if k not in minat or str(r.status or "").upper() not in _STATUS_AKTIF:
            continue
        sku_per_kunci.setdefault(k, set()).add(str(r.seller_sku))
        stok_per_kunci[k] = stok_per_kunci.get(k, 0) + int(r.stock_available or 0)

    now = _dt.now(_tz.utc)
    waktu = _f.coalesce(CleanSales.paid_time, CleanSales.created_at)
    rows = (await db.execute(
        _sel(CleanSales.seller_sku, waktu.label("w"), CleanSales.quantity)
        .where(CleanSales.is_fake_order.is_not(True),
               STATUS_BUCKET != "dibatalkan")
    )).all()
    jual: dict[str, dict] = {}
    for r in rows:
        k = _kunci(r.seller_sku)
        if k not in minat:
            continue
        d = jual.setdefault(k, {"terakhir": None, "pertama": None, "total": 0,
                                "q30": 0, "q180": 0})
        q = int(r.quantity or 0)
        d["total"] += q
        if r.w:
            if d["terakhir"] is None or r.w > d["terakhir"]:
                d["terakhir"] = r.w
            if d["pertama"] is None or r.w < d["pertama"]:
                d["pertama"] = r.w
            if r.w >= now - _td(days=30):
                d["q30"] += q
            if r.w >= now - _td(days=180):
                d["q180"] += q

    # Harga per kunci dirangkum dari SEMUA varian, bukan dari varian pertama
    # yang kebetulan cocok: dalam satu produk sebagian varian bisa sedang
    # diskon dan sebagian tidak, dan memungut satu varian saja membuat produk
    # yang sedang didiskon tampak tidak didiskon (atau sebaliknya).
    harga_tt: dict[str, dict] = {}
    for it in (await build_listed_items(db)).get("items", []):
        if it.get("marketplace") != "tiktok" or not it.get("seller_sku"):
            continue
        k = _kunci(it["seller_sku"])
        if k not in minat or not it.get("is_active"):
            continue
        d = harga_tt.setdefault(k, {"dasar": 0.0, "berlaku": None, "promo": 0, "varian": 0})
        dasar = float(it.get("original_price") or it.get("price") or 0)
        berlaku = float(it.get("price") or 0)
        d["dasar"] = max(d["dasar"], dasar)
        d["berlaku"] = berlaku if d["berlaku"] is None else min(d["berlaku"], berlaku)
        d["varian"] += 1
        if berlaku and dasar and berlaku < dasar:
            d["promo"] += 1

    hari_ini = _date.today()
    pasangan = [(sk, hari_ini) for v in sku_per_kunci.values() for sk in v]
    hpp_map = await get_hpp_bulk(db, pasangan)
    hpp_per_kunci: dict[str, list[float]] = {}
    for (sk, _t), v in hpp_map.items():
        k = _kunci(sk)
        if k and v:
            hpp_per_kunci.setdefault(k, []).append(float(v))

    keluar = []
    for k in daftar:
        e = harga_tt.get(k) or {}
        dasar = float(e.get("dasar") or 0)
        berlaku = float(e.get("berlaku") or 0)
        hpps = hpp_per_kunci.get(k) or []
        hpp = round(sum(hpps) / len(hpps), 2) if hpps else None
        j = jual.get(k) or {}
        terakhir = j.get("terakhir")
        umur = (hari_ini - terakhir.date()).days if terakhir else None
        unit = stok_per_kunci.get(k, 0)
        v30 = j.get("q30", 0) * 1.0
        v180 = j.get("q180", 0) * (30.0 / 180.0)
        keluar.append({
            "kunci": k,
            "hpp": hpp,
            "sku_terbaca": len(sku_per_kunci.get(k, ())),
            "stok": unit,
            "modal_nganggur": round(hpp * unit) if hpp else None,
            "hari_sejak_terjual": umur,
            "pertama_terjual": j["pertama"].date().isoformat() if j.get("pertama") else None,
            "total_pernah_terjual": j.get("total", 0),
            "jual_per_bln_30h": round(v30, 1),
            "jual_per_bln_180h": round(v180, 1),
            "cukup_hari": round(unit / (v30 / 30)) if v30 > 0 else None,
            "harga_dasar": dasar,
            "harga_berlaku": berlaku,
            "varian_diskon": f"{e.get('promo', 0)}/{e.get('varian', 0)}",
            "margin_dasar": round(dasar - hpp) if hpp else None,
            "margin_berlaku": round(berlaku - hpp) if hpp else None,
        })
    return {"produk": keluar,
            "catatan": ("Margin di sini belum dipotong fee marketplace dan ongkir, "
                        "jadi margin yang tipis di sini berarti rugi sungguhan.")}


@router.get("/probe-size-chart")
async def probe_size_chart(
    category_id: int = Query(100370),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    """Apa yang Shopee minta soal panduan ukuran — HANYA BACA.

    add_item menolak dengan "Size Chart is required" padahal size_chart_id
    listing contoh sudah ikut dikirim. Tiga kemungkinan yang hanya bisa
    dipisahkan dengan membaca: templatenya bukan untuk kategori ini, field-nya
    bukan yang dipakai add_item, atau panduan ukuran memang dipasang lewat
    panggilan terpisah setelah item dibuat.
    """
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()

    hasil = {}
    async with client:
        for nama, path, params in (
            ("support", "/api/v2/product/support_size_chart",
             {"category_id": category_id}),
            ("daftar", "/api/v2/product/get_size_chart_list",
             {"category_id": category_id, "page_size": 20, "offset": 0}),
            ("daftar_tanpa_kategori", "/api/v2/product/get_size_chart_list",
             {"page_size": 20, "offset": 0}),
            ("detail", "/api/v2/product/get_size_chart_detail",
             {"size_chart_id": 506591281}),
        ):
            try:
                d = await client._get(path, params)
                hasil[nama] = {"status": "HIDUP",
                               "balasan": str((d or {}).get("response"))[:500]}
            except Exception as e:
                hasil[nama] = {"status": "gagal", "error": pesan_galat(e)[:250]}
    return hasil


@router.post("/perbaiki-harga")
async def perbaiki_harga_listing(
    request: Request,
    item_id: int = Query(...),
    harga: float = Query(..., gt=0),
    kunci: str = Query(..., description="kunci produk, untuk memeriksa HPP"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin")),
):
    """Ubah harga semua varian satu listing — DITOLAK bila merugi.

    Batas bawahnya titik impas bersama (`shopee_promo.titik_impas`, HPP varian
    termahal + biaya Shopee). Harga di bawahnya berarti tiap penjualan menambah
    kerugian, dan listing yang
    merugi JAUH lebih berbahaya daripada listing yang tidak terbit: tidak
    ada yang mengeluh, barangnya justru laku, dan ruginya baru terlihat di
    laporan bulan berikutnya.
    """
    from datetime import date as _date
    from sqlalchemy import select as _sel
    from models.models import TikTokStockSnapshot, ShopeeStockSnapshot
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids
    from services.hpp_lookup import get_hpp_bulk
    from services.lazada_publish import _kunci
    from services.shopee_promo import titik_impas, fee_rate

    kunci = (kunci or "").strip().lower()
    # Satu harga dipasang ke SEMUA varian, jadi patokannya HPP varian TERMAHAL
    # — rata-rata meloloskan harga di bawah modal untuk varian mahal (audit R2).
    sku_tt = (await db.execute(_sel(TikTokStockSnapshot.seller_sku))).scalars().all()
    sku_sp = (await db.execute(_sel(ShopeeStockSnapshot.seller_sku)
                               .where(ShopeeStockSnapshot.shopee_item_id == item_id))).scalars().all()
    sku = sorted({s for s in sku_tt if s and _kunci(s) == kunci} | {s for s in sku_sp if s})
    hari_ini = _date.today()
    hpp_map = await get_hpp_bulk(db, [(s, hari_ini) for s in sku], marketplace="shopee")
    nilai = [float(v) for v in hpp_map.values() if v]
    hpp = max(nilai) if nilai else None
    if hpp is None:
        raise HTTPException(status_code=422,
                            detail=f"HPP '{kunci}' belum ada, harga tidak bisa dinilai.")
    impas = titik_impas(hpp, "shopee")
    if impas and harga < impas:
        raise HTTPException(
            status_code=422,
            detail=(f"Harga {harga:,.0f} merugi: di bawah titik impas {impas:,.0f} "
                    f"(HPP tertinggi {hpp:,.0f} + biaya ±{fee_rate('shopee') * 100:.0f}%)."))
    masuk = harga * (1 - fee_rate("shopee"))

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=400, detail="Shopee belum terhubung.")
    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()
    async with client:
        d = await client._get("/api/v2/product/get_model_list", {"item_id": item_id})
        model = ((d or {}).get("response") or {}).get("model") or []
        if not model:
            raise HTTPException(status_code=404,
                                detail=f"item_id {item_id} tidak punya varian terbaca.")
        # Varian yang ikut Diskon aktif dijual di harga promo, bukan harga
        # dasar — mengubah harga dasarnya tidak mengubah harga yang dibayar
        # pembeli, dan cek rugi di atas jadi menyesatkan.
        discount_id = await client.get_active_discount_id()
        anggota = await client.get_discount_members(discount_id) if discount_id else set()
        if any((item_id, m.get("model_id")) in anggota for m in model):
            raise HTTPException(
                status_code=409,
                detail=("Listing ikut kampanye Diskon aktif, harga yang dibayar pembeli "
                        "adalah harga promo. Pakai /price/preview + /price/execute."))
        hasil = await client.update_price(
            item_id, [{"model_id": m["model_id"], "original_price": harga}
                      for m in model if m.get("model_id")])
        sesudah = await client._get("/api/v2/product/get_model_list", {"item_id": item_id})

    berbeda = []
    for m in ((sesudah or {}).get("response") or {}).get("model") or []:
        info = (m.get("price_info") or [{}])[0]
        harga_baru = info.get("original_price")
        if harga_baru is None or abs(float(harga_baru) - harga) > 0.5:
            berbeda.append({"model_id": m.get("model_id"), "harga_terbaca": harga_baru})

    await log_action(db, user=user, action="SHOPEE_PERBAIKI_HARGA",
                     resource_type="shopee_item", resource_id=str(item_id),
                     detail={"kunci": kunci, "harga": harga, "hpp": hpp, "impas": impas,
                             "masuk": round(masuk), "laba": round(masuk - hpp),
                             "berbeda": berbeda[:20]},
                     ip_address=get_client_ip(request))
    await db.commit()
    return {"status": "ok" if not berbeda else "sebagian", "item_id": item_id,
            "harga": harga, "hpp": hpp, "titik_impas": impas,
            "uang_masuk": round(masuk), "laba_per_unit": round(masuk - hpp),
            "varian": len(model), "terverifikasi": not berbeda, "berbeda": berbeda,
            "balasan": str(hasil)[:200]}


@router.post("/perbaiki-panduan-ukuran")
async def perbaiki_panduan_ukuran(
    request: Request,
    item_id: int = Query(...),
    kunci: str = Query(..., description="kunci produk, untuk mencocokkan nama panduan"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin")),
):
    """Ganti panduan ukuran satu listing ke yang BENAR untuk produk itu.

    Enam listing pertama terbit memakai panduan "Iris" — nama produk lain —
    karena panduannya disalin dari listing contoh, bukan dicocokkan. Shopee
    menerimanya tanpa keluhan selama panduan itu milik kategori yang sama,
    jadi kesalahannya hanya terlihat oleh pembeli yang membaca ukurannya.
    """
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids
    from services.shopee_publish import panduan_untuk

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=400, detail="Shopee belum terhubung.")
    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()
    kunci = (kunci or "").strip().lower()

    async with client:
        d = await client._get("/api/v2/product/get_item_base_info",
                              {"item_id_list": str(item_id)})
        satu = (((d or {}).get("response") or {}).get("item_list") or [{}])[0]
        kategori = satu.get("category_id")
        if not kategori:
            raise HTTPException(status_code=404,
                                detail=f"item_id {item_id} tidak terbaca.")
        panduan = await panduan_untuk(client, int(kategori), kunci)
        if not panduan:
            raise HTTPException(
                status_code=422,
                detail=(f"Tidak ada panduan ukuran bernama '{kunci}' di kategori "
                        f"{kategori}. Buat dulu di Seller Center."))
        lama = satu.get("size_chart_id")
        # Dua jalur dicoba karena bentuk mana yang hidup belum terbukti:
        # update_item memakai struktur yang SAMA dengan add_item
        # (size_chart_info bersarang), sedangkan update_size_chart adalah
        # endpoint khusus yang mungkin tidak ada di versi ini. Kegagalan
        # keduanya dilaporkan apa adanya, bukan jadi 500 polos.
        galat = []
        hasil = None
        for path, body in (
            ("/api/v2/product/update_item",
             {"item_id": item_id, "size_chart_info": panduan}),
            ("/api/v2/product/update_size_chart",
             {"item_id": item_id, **panduan}),
        ):
            try:
                hasil = await client._post(path, body)
                galat.append(f"{path}: OK")
                break
            except Exception as e:
                galat.append(f"{path}: [{type(e).__name__}] {str(e)[:200]}")
        if hasil is None:
            raise HTTPException(status_code=502,
                                detail="Gagal mengganti panduan ukuran, " + " | ".join(galat))

    await log_action(db, user=user, action="SHOPEE_PERBAIKI_PANDUAN",
                     resource_type="shopee_item", resource_id=str(item_id),
                     detail={"kunci": kunci, "dari": lama, "ke": panduan},
                     ip_address=get_client_ip(request))
    await db.commit()
    return {"status": "ok", "item_id": item_id, "kategori": kategori,
            "panduan_lama": lama, "panduan_baru": panduan,
            "jalur": galat, "balasan": str(hasil)[:200]}


@router.get("/probe-panduan-listing")
async def probe_panduan_listing(
    item_id: int = Query(...),
    kunci: str = Query(..., description="kunci produk, mis. 'violet'"),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    from services.shopee_client import ShopeeClient
    from services.shopee_publish import panduan_untuk
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()
    async with client:
        d = await client._get("/api/v2/product/get_item_base_info",
                              {"item_id_list": str(item_id)})
        satu = (((d or {}).get("response") or {}).get("item_list") or [{}])[0]
        kategori = satu.get("category_id")
        terpasang = satu.get("size_chart_id")
        nama_terpasang = None
        if terpasang:
            try:
                dd = await client._get("/api/v2/product/get_size_chart_detail",
                                       {"size_chart_id": terpasang})
                nama_terpasang = ((dd or {}).get("response") or {}).get("size_chart_name")
            except Exception as e:
                nama_terpasang = f"gagal dibaca: {str(e)[:100]}"
        tersedia = await panduan_untuk(client, int(kategori), kunci) if kategori else None
    benar = (nama_terpasang or "").strip().lower() == (kunci or "").strip().lower()
    return {"item_id": item_id, "nama_item": satu.get("item_name"), "kategori": kategori,
            "terpasang": {"id": terpasang, "nama": nama_terpasang},
            "panduan_produk_di_kategori": tersedia,
            "kesimpulan": ("sudah_benar" if benar else
                           "siap_diganti" if tersedia else "harus_dibuat_di_seller_center")}


@router.get("/probe-endpoint-size-chart")
async def probe_endpoint_size_chart(
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()
    hasil = {}
    async with client:
        for nama in ("get_size_chart_list", "upload_size_chart", "add_size_chart",
                     "create_size_chart", "update_size_chart", "delete_size_chart",
                     "tidak_ada_endpoint_ini_xyz"):
            try:
                d = await client._get(f"/api/v2/product/{nama}", {})
                hasil[nama] = {"status": "HIDUP", "balasan": str((d or {}).get("response"))[:150]}
            except Exception as e:
                # Pesan HTTPStatusError memuat URL lengkap beserta access_token di query.
                pesan = re.sub(r"\?\S*", "", str(e))[:160]
                hasil[nama] = {"status": "galat", "error": f"[{type(e).__name__}] {pesan}"}
    return hasil


@router.get("/probe-panduan-kategori")
async def probe_panduan_kategori(
    category_id: int = Query(...),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    """Panduan ukuran yang BERLAKU untuk satu kategori, lengkap dengan namanya.

    add_item menolak `category_not_support_size_chart` ketika panduan ukuran
    yang dikirim bukan milik kategori itu. Panduan di toko ini dinamai
    mengikuti produk ("Iris"), jadi namanya ikut dibaca — memilih panduan
    sembarangan berarti menampilkan UKURAN YANG SALAH ke pembeli, kerusakan
    yang tidak menimbulkan error apa pun.
    """
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()
    keluar = []
    async with client:
        d = await client._get("/api/v2/product/get_size_chart_list",
                              {"category_id": category_id, "page_size": 50, "offset": 0})
        ids = [x.get("size_chart_id") for x in
               (((d or {}).get("response") or {}).get("size_chart_list") or [])]
        for sid in ids:
            try:
                dd = await client._get("/api/v2/product/get_size_chart_detail",
                                       {"size_chart_id": sid})
                r = (dd or {}).get("response") or {}
                keluar.append({"id": sid, "nama": r.get("size_chart_name")})
            except Exception as e:
                keluar.append({"id": sid, "error": pesan_galat(e)[:120]})
    return {"category_id": category_id, "jumlah": len(keluar), "panduan": keluar}


@router.get("/probe-saran-kategori")
async def probe_saran_kategori(
    nama: str = Query(..., min_length=5, description="judul produk"),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    """Kategori yang Shopee sarankan untuk sebuah judul produk — HANYA BACA.

    Kategori selama ini disalin dari listing contoh (100370 = "Jaket"), dan
    itu SALAH untuk sebagian besar produk: Violet adalah blouse, bukan jaket.
    Kategori yang keliru merusak lebih dari sekadar penempatan — atribut
    wajibnya beda, pencarian pembeli tidak menemukannya, dan moderasi bisa
    menolaknya.
    """
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()
    hasil = {}
    async with client:
        for label, path in (("v2", "/api/v2/product/category_recommend"),
                            ("alt", "/api/v2/product/get_recommend_category")):
            try:
                d = await client._get(path, {"item_name": nama[:255]})
                hasil[label] = {"status": "HIDUP",
                                "balasan": str((d or {}).get("response"))[:400]}
            except Exception as e:
                hasil[label] = {"status": "gagal", "error": pesan_galat(e)[:200]}
    return {"nama": nama, "hasil": hasil}


@router.get("/probe-kategori")
async def probe_kategori(
    category_id: int = Query(100370),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    """Kategori itu daun atau bukan, dan panduan ukurannya benar-benar miliknya?

    "Size Chart is required ... or change the category" bisa berarti dua hal
    yang sangat berbeda: panduan ukurannya bukan untuk kategori ini, atau
    kategorinya bukan kategori DAUN (Shopee hanya menerima listing di daun).
    Keduanya dipisahkan di sini, bukan ditebak.
    """
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()

    hasil: dict = {}
    async with client:
        d = await client._get("/api/v2/product/get_category", {"language": "id"})
        daftar = ((d or {}).get("response") or {}).get("category_list") or []
        peta = {c.get("category_id"): c for c in daftar}
        ini = peta.get(category_id) or {}
        anak = [c.get("category_id") for c in daftar
                if c.get("parent_category_id") == category_id]
        rantai, kur = [], ini
        while kur:
            rantai.append({"id": kur.get("category_id"),
                           "nama": kur.get("display_category_name")
                                   or kur.get("original_category_name")})
            kur = peta.get(kur.get("parent_category_id"))
        hasil["kategori"] = {
            "id": category_id,
            "nama": ini.get("display_category_name") or ini.get("original_category_name"),
            "has_children_flag": ini.get("has_children"),
            "anak_terlihat": len(anak),
            "daun": not anak,
            "rantai": list(reversed(rantai)),
        }
        banding = {}
        for cid in (category_id, 100017):
            try:
                dl = await client._get("/api/v2/product/get_size_chart_list",
                                       {"category_id": cid, "page_size": 50, "offset": 0})
                ids = [x.get("size_chart_id") for x in
                       (((dl or {}).get("response") or {}).get("size_chart_list") or [])]
                banding[str(cid)] = {"jumlah": len(ids), "id": ids[:10]}
            except Exception as e:
                banding[str(cid)] = {"error": pesan_galat(e)[:160]}
        hasil["panduan_per_kategori"] = banding
    return hasil


@router.get("/cari-listing")
async def cari_listing_shopee(
    q: str = Query(..., min_length=2, description="potongan nama produk / item_sku"),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    """Cari listing Shopee berdasarkan nama atau item_sku — HANYA BACA.

    Dibutuhkan karena publish bisa gagal DI TENGAH: item sudah terbuat di
    Shopee tapi balasannya tidak sampai (timeout). Mengulang tanpa memeriksa
    akan membuat listing kembar yang harus dibersihkan manual.
    """
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=400, detail="Shopee belum terhubung.")
    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()

    ql = q.strip().lower()
    ketemu = []
    async with client:
        for status in ("NORMAL", "UNLIST"):
            offset, putar = 0, 20
            while putar > 0:
                putar -= 1
                d = await client._get("/api/v2/product/get_item_list", {
                    "offset": offset, "page_size": 100, "item_status": status})
                isi = (d or {}).get("response") or {}
                item = isi.get("item") or []
                if not item:
                    break
                ids = [str(i["item_id"]) for i in item if i.get("item_id")]
                for i in range(0, len(ids), 50):
                    d2 = await client._get("/api/v2/product/get_item_base_info",
                                           {"item_id_list": ",".join(ids[i:i + 50])})
                    for it in (((d2 or {}).get("response") or {}).get("item_list") or []):
                        nama = str(it.get("item_name") or "")
                        sku = str(it.get("item_sku") or "")
                        if ql in nama.lower() or ql in sku.lower():
                            ketemu.append({
                                "item_id": it.get("item_id"), "nama": nama[:120],
                                "item_sku": sku, "status": status,
                                "has_model": it.get("has_model"),
                                "create_time": it.get("create_time"),
                            })
                if not isi.get("has_next_page"):
                    break
                offset = isi.get("next_offset", offset + 100)
    ketemu.sort(key=lambda x: -(x.get("create_time") or 0))
    return {"q": q, "jumlah": len(ketemu), "listing": ketemu[:20]}


@router.get("/probe-sumber-harga")
async def probe_sumber_harga(
    kunci: str = Query(..., description="kunci produk, mis. 'violet'"),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    from sqlalchemy import select as _sel
    from models.models import TikTokStockSnapshot
    from services.lazada_publish import _kunci

    rows = (await db.execute(
        _sel(TikTokStockSnapshot.tiktok_product_id, TikTokStockSnapshot.tiktok_sku_id,
             TikTokStockSnapshot.seller_sku, TikTokStockSnapshot.price,
             TikTokStockSnapshot.original_price, TikTokStockSnapshot.status,
             TikTokStockSnapshot.stock_qty, TikTokStockSnapshot.fetched_at)
    )).all()
    cocok = [r for r in rows if _kunci(r.seller_sku) == (kunci or "").strip().lower()]
    return {"kunci": kunci, "jumlah": len(cocok), "baris": [
        {"product_id": r.tiktok_product_id, "sku_id": r.tiktok_sku_id,
         "seller_sku": r.seller_sku, "price": float(r.price or 0),
         "original_price": float(r.original_price or 0), "status": r.status,
         "stok": r.stock_qty,
         "fetched_at": r.fetched_at.isoformat() if r.fetched_at else None}
        for r in sorted(cocok, key=lambda x: (str(x.tiktok_product_id), str(x.seller_sku)))]}


@router.get("/publish/pratinjau")
async def pratinjau_publish_shopee(
    kunci: str = Query(..., description="kunci produk, mis. 'violet'"),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    """Susun listing Shopee dari produk TikTok — TANPA membuat apa pun.

    Hanya endpoint BACA yang dipanggil. `add_item` tidak disentuh: listing
    yang terlanjur terbit salah sempat terlihat pembeli dan harus dibersihkan
    manual.
    """
    from services.shopee_publish import (susun_item, susun_varian,
                                         saran_kategori, atribut_untuk)
    from services.shopee_client import ShopeeClient

    kunci = (kunci or "").strip().lower()
    shop_id, logistik, panduan = await _bahan_listing(db)
    detail, harga, coret, kandidat = await _produk_tiktok(db, kunci)
    from services.lazada_publish import url_gambar
    gambar = [u for u in (url_gambar(g) for g in (detail.get("main_images") or [])) if u]

    judul = str(detail.get("title") or "")
    klien = await ShopeeClient.from_db(db, shop_id)
    await db.commit()
    async with klien:
        kategori = await saran_kategori(klien, judul) or KATEGORI_CADANGAN
        atribut = await atribut_untuk(klien, kategori, judul)
        from services.shopee_publish import panduan_untuk
        panduan = await panduan_untuk(klien, kategori, kunci)

    # Pratinjau HARUS menyusun payload dengan bahan yang sama dengan eksekusi.
    # Sebelumnya panduan ukuran tidak ikut, sehingga pratinjau menampilkan
    # payload yang berbeda dari yang benar-benar dikirim — dan kegagalan
    # "Size Chart is required" tidak bisa dilacak dari situ.
    item = susun_item(detail, harga, [], logistik, panduan_ukuran=panduan,
                      kategori=kategori, atribut=atribut)
    varian = susun_varian(detail, harga)
    kurang = []
    if not gambar:
        kurang.append("gambar produk")
    if len(item["item_name"]) < 5:
        kurang.append("judul terlalu pendek")
    if len(item["description"]) < 20:
        kurang.append("deskripsi < 20 karakter")
    if not varian["model"]:
        kurang.append("tidak ada varian")
    if not panduan:
        kurang.append(f"belum ada panduan ukuran bernama '{kunci}' di kategori "
                      f"{kategori}, buat dulu di Seller Center, jangan dipinjam "
                      f"dari produk lain")
    if item["original_price"] < 99:
        kurang.append("harga di bawah batas Shopee (99)")

    # Harga di snapshot = harga DASAR yang diinput saat upload. Harga yang
    # BENAR-BENAR dibayar pembeli TikTok ada di tabel Promosi (Diskon Tetap),
    # bukan di snapshot — itu sebabnya `original_price` snapshot kosong padahal
    # produknya sedang didiskon. build_listed_items() sudah menggabungkan
    # keduanya, jadi dipakai di sini daripada menghitung ulang dan berbeda.
    from api.report import build_listed_items
    efektif: dict[str, dict] = {}
    try:
        for it in (await build_listed_items(db)).get("items", []):
            if it.get("marketplace") == "tiktok" and it.get("seller_sku"):
                efektif[str(it["seller_sku"])] = it
    except Exception:
        efektif = {}

    banding = []
    for k, v in harga.items():
        if k == "_default":
            continue
        e = efektif.get(k) or {}
        banding.append({
            "seller_sku": k,
            "harga_dasar": v,
            "harga_coret_snapshot": coret.get(k, 0.0),
            "harga_berlaku_tiktok": e.get("price"),
            "dari_promo": bool(e.get("from_promo")),
        })
    banding.sort(key=lambda x: -(x["harga_dasar"] or 0))
    banding = banding[:8]
    # "Sedang promo" dinilai dari harga BERLAKU, bukan dari harga coret:
    # diskon TikTok tidak pernah muncul sebagai harga coret di snapshot.
    selisih = [b for b in banding
               if b["harga_berlaku_tiktok"] and b["harga_berlaku_tiktok"] < b["harga_dasar"]]

    return {"status": "ok", "kunci": kunci, "kurang": kurang,
            "gambar_sumber": gambar[:9], "panduan_ukuran": panduan,
            "kategori_dipakai": kategori,
            "item": item, "varian": varian,
            "banding_harga": banding,
            "harga_sedang_promo": len(selisih),
            "kandidat_listing": kandidat,
            "catatan": ("add_item TIDAK dipanggil. Periksa `kurang` dan "
                        "`banding_harga` dulu. Yang dipasang di Shopee adalah "
                        "harga DASAR TikTok; kalau TikTok sedang diskon, "
                        "diskonnya TIDAK ikut dan harus dibuat sendiri di Shopee.")}


# Penjaga staging tidak dipasang per-rute: main.py sudah memasangnya untuk
# SELURUH router ini (include_router(..., dependencies=_superadmin + _jaga_staging)).
@router.post("/publish/eksekusi")
async def eksekusi_publish_shopee(
    request: Request,
    kunci: str = Query(...),
    terbitkan: bool = Query(False, description="true = langsung NORMAL, bukan UNLIST"),
    harga_mode: str = Query("dasar", pattern="^(dasar|berlaku)$",
                            description="dasar = harga upload TikTok; "
                                        "berlaku = harga setelah diskon TikTok"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin")),
):
    """Buat listing Shopee sungguhan. Bawaannya UNLIST — belum terlihat pembeli."""
    kunci = (kunci or "").strip().lower()
    try:
        return await _jalankan_publish(request, kunci, terbitkan, harga_mode, db, user)
    except HTTPException:
        raise
    except Exception as e:
        # FastAPI membalas "Internal Server Error" polos untuk galat tak
        # tertangkap. Untuk endpoint yang MENULIS ke toko sungguhan itu tidak
        # cukup: operator tidak bisa membedakan izin kurang, gambar gagal, atau
        # bug kita — padahal tiap percobaan berikutnya menyentuh toko lagi.
        raise HTTPException(status_code=500,
                            detail=f"Publish gagal [{type(e).__name__}]: {str(e)[:400]}")


async def _jalankan_publish(request: Request, kunci: str, terbitkan: bool,
                            harga_mode: str, db: AsyncSession, user: User):
    from services.shopee_client import ShopeeClient
    from services.shopee_publish import susun_item, susun_varian, unggah_gambar
    from services.lazada_publish import url_gambar

    pra = await pratinjau_publish_shopee(kunci=kunci, db=db)
    if pra["kurang"]:
        raise HTTPException(status_code=422,
                            detail=f"Data belum lengkap: {', '.join(pra['kurang'])}")

    shop_id, logistik, panduan = await _bahan_listing(db)
    detail, harga, _coret, _kand = await _produk_tiktok(db, kunci)
    if harga_mode == "berlaku":
        # Harga yang BENAR-BENAR dibayar pembeli TikTok, bukan harga upload.
        # Dipakai untuk stok lama yang tidak bergerak: menahan harga penuh
        # hanya mengunci modal lebih lama, dan barang fashion kehilangan nilai
        # tiap musim.
        from api.report import build_listed_items
        for it in (await build_listed_items(db)).get("items", []):
            if (it.get("marketplace") == "tiktok" and it.get("seller_sku")
                    and it.get("is_active") and it.get("price")):
                sk = str(it["seller_sku"])
                if sk in harga:
                    harga[sk] = float(it["price"])
        nilai = [v for k, v in harga.items() if k != "_default" and v]
        harga["_default"] = max(nilai) if nilai else harga.get("_default", 0)
    asli = [u for u in (url_gambar(g) for g in (detail.get("main_images") or [])) if u]

    client = await ShopeeClient.from_db(db, shop_id)
    await db.commit()
    async with client:
        try:
            gambar = await unggah_gambar(client, asli)
        except Exception as e:
            # Jenis galat ikut disebut: "Internal Server Error" tanpa keterangan
            # tidak bisa dibedakan antara izin kurang, gambar tak terunduh, atau
            # bug kita sendiri — dan tiap percobaan menyentuh toko sungguhan.
            raise HTTPException(
                status_code=502,
                detail=f"Unggah gambar ke Shopee gagal [{type(e).__name__}]: {str(e)[:350]}")
        if not gambar:
            raise HTTPException(status_code=502,
                                detail="Gambar gagal diunggah: listing tidak dibuat.")

        from services.shopee_publish import saran_kategori, atribut_untuk
        judul = str(detail.get("title") or "")
        kategori = await saran_kategori(client, judul) or KATEGORI_CADANGAN
        atribut = await atribut_untuk(client, kategori, judul)
        from services.shopee_publish import panduan_untuk
        panduan = await panduan_untuk(client, kategori, kunci)
        if not panduan:
            raise HTTPException(
                status_code=422,
                detail=(f"Tidak ada panduan ukuran bernama '{kunci}' di kategori "
                        f"{kategori}. Buat dulu di Seller Center, meminjam "
                        f"panduan produk lain akan menampilkan ukuran yang salah "
                        f"ke pembeli tanpa error apa pun."))
        body = susun_item(detail, harga, gambar, logistik, terbitkan=terbitkan,
                          panduan_ukuran=panduan, kategori=kategori,
                          atribut=atribut)
        try:
            hasil = await client._post("/api/v2/product/add_item", body)
        except Exception as e:
            raise HTTPException(
                status_code=502,
                detail=f"add_item ditolak Shopee [{type(e).__name__}]: {str(e)[:400]}")
        item_id = (((hasil or {}).get("response") or {}).get("item_id"))
        if not item_id:
            raise HTTPException(status_code=502,
                                detail=f"add_item tidak mengembalikan item_id: {str(hasil)[:300]}")

        varian = susun_varian(detail, harga)
        try:
            await client._post("/api/v2/product/init_tier_variation",
                               {"item_id": item_id, **{k: varian[k]
                                                       for k in ("tier_variation", "model")}})
            varian_ok = True
            galat_varian = None
        except Exception as e:
            # Item sudah terbuat; kegagalan varian TIDAK disembunyikan —
            # listing tanpa varian harus dibereskan manual, dan diam soal ini
            # membuatnya terlihat sukses.
            varian_ok, galat_varian = False, str(e)[:300]

    await log_action(db, user=user, action="SHOPEE_PUBLISH",
                     resource_type="shopee_item", resource_id=str(item_id),
                     detail={"kunci": kunci, "item_id": item_id,
                             "harga_mode": harga_mode, "kategori": kategori,
                             "varian_ok": varian_ok, "galat_varian": galat_varian,
                             "terbitkan": terbitkan,
                             "varian_dilewati": varian.get("varian_dilewati")},
                     ip_address=get_client_ip(request))
    await db.commit()
    return {"status": "ok" if varian_ok else "sebagian", "item_id": item_id,
            "harga_mode": harga_mode, "harga_dipakai": body["original_price"],
            "varian": len(varian["model"]), "varian_ok": varian_ok,
            "galat_varian": galat_varian,
            "varian_dilewati": varian.get("varian_dilewati"),
            "item_status": "NORMAL" if terbitkan else "UNLIST"}


@router.get("/probe-contoh-listing")
async def probe_contoh_listing_shopee(
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()
    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()

    hasil: dict = {}
    async with client:
        d = await client._get("/api/v2/product/get_item_list", {
            "offset": 0, "page_size": 1, "item_status": "NORMAL"})
        item = ((d or {}).get("response") or {}).get("item") or []
        iid = item[0].get("item_id") if item else None
        hasil["item_id"] = iid
        if iid:
            d2 = await client._get("/api/v2/product/get_item_base_info",
                                   {"item_id_list": str(iid),
                                    "need_complaint_policy": "false"})
            satu = (((d2 or {}).get("response") or {}).get("item_list") or [{}])[0]
            hasil["contoh"] = {
                k: satu.get(k) for k in
                ("category_id", "brand", "condition", "description_type",
                 "weight", "dimension", "logistic_info", "attribute_list",
                 "item_status", "has_model", "size_chart", "size_chart_id",
                 "pre_order")
            }
        try:
            d3 = await client._get("/api/v2/logistics/get_channel_list", {})
            kanal = ((d3 or {}).get("response") or {}).get("logistics_channel_list") or []
            hasil["logistik"] = [
                {"id": k.get("logistics_channel_id"), "nama": k.get("logistics_channel_name"),
                 "aktif": k.get("enabled"), "preferred": k.get("preferred"),
                 "mass_unit": (k.get("weight_limit") or {})}
                for k in kanal if k.get("enabled")
            ]
        except Exception as e:
            hasil["logistik"] = {"error": pesan_galat(e)[:200]}
        try:
            d4 = await client._get("/api/v2/product/get_item_limit", {})
            hasil["batas"] = ((d4 or {}).get("response") or {})
        except Exception as e:
            hasil["batas"] = {"error": pesan_galat(e)[:200]}
    return hasil


@router.get("/probe-buat-produk")
async def probe_buat_produk_shopee(
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("superadmin")),
):
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()
    client = await ShopeeClient.from_db(db, shop_ids[0])
    await db.commit()

    hasil = []
    kategori = None
    async with client:
        try:
            d = await client._get("/api/v2/product/get_item_list", {
                "offset": 0, "page_size": 1, "item_status": "NORMAL"})
            isi = (d or {}).get("response") or {}
            item = (isi.get("item") or [])
            iid = item[0].get("item_id") if item else None
            hasil.append({"nama": "daftar produk", "status": "HIDUP",
                          "item_id": iid})
            if iid:
                d2 = await client._get("/api/v2/product/get_item_base_info",
                                       {"item_id_list": str(iid)})
                isi2 = (d2 or {}).get("response") or {}
                satu = (isi2.get("item_list") or [{}])[0]
                kategori = satu.get("category_id")
                hasil.append({
                    "nama": "contoh produk", "status": "HIDUP",
                    "category_id": kategori,
                    "field": sorted(satu.keys()),
                    "weight": satu.get("weight"),
                    "dimension": satu.get("dimension"),
                    "logistic": str(satu.get("logistic_info"))[:200],
                })
        except Exception as e:
            hasil.append({"nama": "daftar/contoh produk", "status": "gagal",
                          "error": pesan_galat(e)[:200]})

        if kategori:
            try:
                d3 = await client._get("/api/v2/product/get_attributes",
                                       {"category_id": kategori,
                                        "language": "id"})
                isi3 = (d3 or {}).get("response") or {}
                attrs = isi3.get("attribute_list") or []
                wajib = [a.get("original_attribute_name") for a in attrs
                         if a.get("is_mandatory")]
                hasil.append({"nama": "atribut kategori", "status": "HIDUP",
                              "total": len(attrs), "wajib": wajib})
            except Exception as e:
                hasil.append({"nama": "atribut kategori", "status": "gagal",
                              "error": pesan_galat(e)[:200]})

        # Jalur gambar: Shopee menolak URL luar seperti Lazada, gambar harus
        # masuk media space mereka dulu.
        try:
            d4 = await client._get("/api/v2/media_space/get_video_upload_result",
                                   {"video_upload_id": "probe"})
            hasil.append({"nama": "media space terjangkau", "status": "HIDUP",
                          "balasan": str(d4)[:160]})
        except Exception as e:
            hasil.append({"nama": "media space terjangkau", "status": "gagal",
                          "error": pesan_galat(e)[:200]})

        # AI Assistant Shopee (16 Okt 2026) menyatakan get_attributes SUDAH
        # DITARIK, bukan sekadar tidak diizinkan — jadi mengajukan ticket izin
        # akan sia-sia. Jawaban itu AI, bisa salah, jadi dibuktikan di sini:
        # endpoint pengganti dicoba satu per satu dan statusnya dilaporkan apa
        # adanya. Semua GET, tidak ada yang menulis.
        kandidat = [
            ("/api/v2/product/get_attribute_tree",
             {"category_id_list": str(kategori or 100370), "language": "id"}),
            ("/api/v2/product/get_attribute_tree",
             {"category_id": kategori or 100370, "language": "id"}),
            ("/api/v2/product/get_category", {"language": "id"}),
            ("/api/v2/product/get_brand_list",
             {"category_id": kategori or 100370, "offset": 0,
              "page_size": 10, "status": 1}),
            ("/api/v2/product/get_item_limit", {}),
            ("/api/v2/global_product/get_attribute_tree",
             {"category_id_list": str(kategori or 100370), "language": "id"}),
        ]
        for path, params in kandidat:
            nama = f"{path.rsplit('/', 1)[-1]} ({','.join(params) or 'tanpa param'})"
            try:
                dk = await client._get(path, params)
                isi = (dk or {}).get("response")
                hasil.append({"nama": nama, "status": "HIDUP",
                              "path": path,
                              "bentuk": sorted(isi.keys()) if isinstance(isi, dict) else type(isi).__name__,
                              "balasan": str(dk)[:200]})
            except Exception as e:
                hasil.append({"nama": nama, "status": "gagal", "path": path,
                              "error": pesan_galat(e)[:220]})

    hidup = [h for h in hasil if h.get("status") == "HIDUP"]
    return {"status": "ok", "hidup": len(hidup), "dicoba": len(hasil),
            "hasil": hasil,
            "catatan": "add_item tidak dipanggil, syaratnya dibaca dulu."}


# ── Promo Diskon baru (dari Saran Otomatis) ─────────────────────────────────
# MENULIS ke Shopee: membuat kampanye Diskon + memasukkan produk. Urutan: preview (baca,
# token 5 menit) → execute. Produk yang sedang/akan ikut Diskon lain dikecualikan (Shopee
# menolak satu produk di dua Diskon yang bertumpuk). Harga promo tidak boleh di bawah HPP.

class PromoPreviewIn(BaseModel):
    shop_id: str
    nama: str = Field(..., min_length=1, max_length=60)
    seller_skus: list[str] = Field(..., min_length=1, max_length=100)
    discount_pct: float = Field(..., gt=0, lt=90)
    begin_time: int
    end_time: int


_pending_promo: dict[str, dict] = {}
# Shopee menolak Diskon yang mulai terlalu dekat dengan waktu sekarang.
_JEDA_MULAI_S = 3600 + 300


@router.post("/promo/preview")
async def preview_promo(body: PromoPreviewIn, db: AsyncSession = Depends(get_db)):
    import time as _t
    sekarang = int(_t.time())
    mulai = max(body.begin_time, sekarang + _JEDA_MULAI_S)
    selesai = body.end_time + (mulai - body.begin_time)
    rows = (await db.execute(
        select(ShopeeStockSnapshot).where(ShopeeStockSnapshot.seller_sku.in_(body.seller_skus),
                                          ShopeeStockSnapshot.status == "NORMAL")
    )).scalars().all()
    snap = {r.seller_sku: r for r in rows}
    today = datetime.now(timezone.utc).date()
    hpp_map = await get_hpp_bulk(db, [(s, today) for s in body.seller_skus], marketplace="shopee")

    sibuk: set[int] = set()
    client = await ShopeeClient.from_db(db, body.shop_id)
    await db.commit()
    async with client:
        for status in ("ongoing", "upcoming"):
            daftar = ((await client.get_discount_list(status)).get("response") or {}).get("discount_list") or []
            for d in daftar:
                sibuk |= {iid for iid, _ in await client.get_discount_members(int(d["discount_id"]))}

    items, by_item, warnings = [], defaultdict(list), []
    for sku in body.seller_skus:
        r = snap.get(sku)
        cur = float(r.price) if r and r.price is not None else None
        harga = round(cur * (1 - body.discount_pct / 100)) if cur else None
        hpp = hpp_map.get((sku, today))
        issues = []
        if not r:
            issues.append("SKU tidak aktif di katalog Shopee")
        elif int(r.shopee_item_id) in sibuk:
            issues.append("produk sedang/akan ikut Diskon lain")
        elif hpp and harga is not None and harga < hpp:
            issues.append(f"harga promo ({harga:,.0f}) < HPP ({hpp:,.0f}), jual rugi")
        if not issues:
            iid, mid = int(r.shopee_item_id), int(r.shopee_model_id or 0)
            by_item[iid].append({"model_id": 0 if mid == iid else mid, "price": harga})
        items.append({"seller_sku": sku, "tiktok_sku_id": None, "tiktok_product_id": None,
                      "product_name": r.product_name if r else None,
                      "current_price": cur, "discounted_price": harga, "issues": issues})

    valid = sum(len(v) for v in by_item.values())
    token = None
    if valid:
        token = secrets.token_urlsafe(24)
        _pending_promo[token] = {"shop_id": body.shop_id, "nama": body.nama, "mulai": mulai, "selesai": selesai,
                                 "by_item": dict(by_item), "pct": body.discount_pct,
                                 "expires": datetime.now(timezone.utc) + timedelta(seconds=_TOKEN_TTL)}
    if mulai != body.begin_time:
        warnings.append("Waktu mulai digeser ±1 jam ke depan (syarat Shopee).")
    return {
        "action": "shopee_promo_create", "items": items, "confirmation_token": token,
        "valid_until_seconds": _TOKEN_TTL, "warnings": warnings,
        "errors": [] if valid else ["Tidak ada SKU yang bisa diikutkan."],
        "meta": {"nama": body.nama, "discount_pct": body.discount_pct, "begin_time": mulai, "end_time": selesai,
                 "duration_hours": round((selesai - mulai) / 3600), "total_skus": len(items), "valid_skus": valid},
        "ready_to_execute": bool(token),
    }


@router.post("/promo/execute")
async def execute_promo(body: ExecuteIn, request: Request, db: AsyncSession = Depends(get_db),
                        user: User = Depends(get_current_user)):
    pend = _pending_promo.pop(body.confirmation_token, None)
    if not pend or pend["expires"] < datetime.now(timezone.utc):
        raise HTTPException(400, "Token tidak valid / kedaluwarsa. Ulangi preview.")
    if pend["shop_id"] != body.shop_id:
        raise HTTPException(400, "shop_id tidak cocok dgn token.")
    item_list = []
    for iid, models in pend["by_item"].items():
        if len(models) == 1 and models[0]["model_id"] == 0:
            item_list.append({"item_id": int(iid), "item_promotion_price": float(models[0]["price"])})
        else:
            item_list.append({"item_id": int(iid), "model_list": [
                {"model_id": int(m["model_id"]), "model_promotion_price": float(m["price"])} for m in models]})
    client = await ShopeeClient.from_db(db, body.shop_id)
    await db.commit()
    discount_id, galat = None, []
    try:
        async with client:
            d = await client._post("/api/v2/discount/add_discount", {
                "discount_name": pend["nama"], "start_time": pend["mulai"], "end_time": pend["selesai"]})
            discount_id = int(((d.get("response") or {}).get("discount_id")) or 0) or None
            if not discount_id:
                raise RuntimeError(f"Shopee tidak mengembalikan discount_id: {str(d)[:200]}")
            r = await client._post("/api/v2/discount/add_discount_item",
                                   {"discount_id": discount_id, "item_list": item_list})
            galat = [f"item {e.get('item_id')}: {e.get('fail_message') or e.get('fail_error')}"
                     for e in ((r.get("response") or {}).get("error_list") or [])]
            masuk = len(await client.get_discount_members(discount_id))
    except Exception as e:
        logger.warning("Shopee promo create gagal: %s", e)
        return {"action": "shopee_promo_create", "status": "error", "activity_id": discount_id,
                "tiktok_response": {}, "error": pesan_galat(e)[:300],
                "executed_at": datetime.now(timezone.utc).isoformat()}
    await log_action(db, user=user, action="SHOPEE_PROMO_CREATE", resource_type="shopee_discount",
                     resource_id=str(discount_id),
                     detail={"nama": pend["nama"], "pct": pend["pct"], "item": len(item_list),
                             "terbaca_ulang": masuk, "galat": galat},
                     ip_address=get_client_ip(request))
    await db.commit()
    return {"action": "shopee_promo_create", "status": "ok" if not galat else "error",
            "activity_id": str(discount_id), "tiktok_response": {"produk_terbaca_ulang": masuk},
            "error": "; ".join(galat)[:300] or None, "executed_at": datetime.now(timezone.utc).isoformat()}
