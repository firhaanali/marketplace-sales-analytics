from __future__ import annotations

import asyncio
import hashlib
import hmac
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import AsyncGenerator

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings
from models.models import OAuthToken

logger = get_logger(__name__)

ORDER_PAGE_SIZE      = 100
PAYMENT_PAGE_SIZE    = 100
DETAIL_BATCH_SIZE    = 50
_REQUEST_DELAY_S     = 0.2


@dataclass
class ShopeeOrderItem:
    item_id:     int
    model_id:    int
    seller_sku:  str
    variation:   str
    item_name:   str
    quantity:    int
    item_price:  float       # harga satuan sebelum diskon
    deal_price:  float       # harga satuan setelah diskon
    wholesale:   float = 0.0


@dataclass
class ShopeeOrder:
    order_sn:           str
    order_status:       str
    create_time:        int
    update_time:        int
    pay_time:           int | None
    buyer_username:     str
    payment_method:     str
    total_amount:       float
    buyer_paid_amount:  float
    cod_amount:         float
    platform_voucher:   float   # voucher dari Shopee
    seller_voucher:     float   # voucher dari seller
    estimated_shipping: float
    recipient_name:     str
    recipient_phone:    str
    full_address:       str
    province:           str
    city:               str
    district:           str
    zipcode:            str
    items:              list[ShopeeOrderItem] = field(default_factory=list)
    raw:                dict = field(default_factory=dict)
    # Pengiriman — kosong bila Shopee menolak field opsionalnya (lihat
    # get_order_details). No. resi TIDAK ada di order detail; diambil
    # terpisah lewat get_tracking_number.
    shipping_carrier:   str = ""
    pickup_done_time:   int | None = None
    cancel_by:          str = ""
    cancel_reason:      str = ""


@dataclass
class ShopeePayment:
    ordersn:              str
    order_sn:             str
    amount:               float   # jumlah yang diterima seller
    order_amount:         float   # total pembeli
    transaction_fee:      float   # biaya transaksi
    service_fee:          float   # biaya layanan
    campaign_fee:         float   # biaya kampanye / iklan
    commission_fee:       float   # komisi AMS / afiliasi
    ams_commission_fee:   float
    transaction_type:     str
    completion_time:      int | None
    raw:                  dict = field(default_factory=dict)


MARKETPLACE_AMS = "shopee_ams"   # penanda token app kedua (Affiliate) di oauth_tokens


def kredensial_app(app: str = "utama") -> tuple[str, int, str]:
    if app == "ams":
        return MARKETPLACE_AMS, settings.SHOPEE_AMS_PARTNER_ID, settings.SHOPEE_AMS_PARTNER_KEY
    return "shopee", settings.SHOPEE_PARTNER_ID, settings.SHOPEE_PARTNER_KEY


def _cek_status(resp: httpx.Response) -> None:
    """raise_for_status tanpa membocorkan URL.

    Pesan HTTPStatusError bawaan memuat URL lengkap — termasuk access_token dan
    sign di query string — dan banyak endpoint mengembalikan str(e) ke
    pemanggil. Tipe pengecualiannya tetap HTTPStatusError supaya penangkap
    yang sudah ada tidak berubah.
    """
    if resp.is_success:
        return
    raise httpx.HTTPStatusError(
        f"HTTP {resp.status_code} {resp.request.method} {resp.request.url.path}",
        request=resp.request, response=resp)


class ShopeeClient:
    def __init__(
        self,
        shop_id: int,
        access_token: str,
        partner_id: int | None = None,
        partner_key: str | None = None,
        base_url: str | None = None,
    ):
        self.shop_id      = shop_id
        self.access_token = access_token
        self.partner_id   = partner_id or settings.SHOPEE_PARTNER_ID
        self.partner_key  = partner_key or settings.SHOPEE_PARTNER_KEY
        self.base_url     = (base_url or settings.SHOPEE_API_BASE).rstrip("/")
        self._client: httpx.AsyncClient | None = None

    @classmethod
    async def from_db(cls, db: AsyncSession, shop_id: str, app: str = "utama") -> "ShopeeClient":
        marketplace, partner_id, partner_key = kredensial_app(app)
        if app == "ams" and not (partner_id and partner_key):
            raise ValueError("App Shopee Affiliate belum dikonfigurasi "
                             "(SHOPEE_AMS_PARTNER_ID / SHOPEE_AMS_PARTNER_KEY).")
        token = (
            await db.execute(
                select(OAuthToken).where(
                    OAuthToken.marketplace == marketplace,
                    OAuthToken.shop_id == shop_id,
                    OAuthToken.is_active == True,
                )
            )
        ).scalar_one_or_none()

        if not token:
            raise ValueError(f"Tidak ada token Shopee ({app}) aktif untuk shop_id={shop_id}")

        now = datetime.now(timezone.utc)
        if token.expires_at and token.expires_at < now:
            from services.shopee_client import _do_refresh
            token = await _do_refresh(db, token)

        return cls(
            shop_id=int(shop_id),
            access_token=token.access_token,
            partner_id=partner_id,
            partner_key=partner_key,
        )

    async def __aenter__(self) -> "ShopeeClient":
        self._client = httpx.AsyncClient(timeout=30)
        return self

    async def __aexit__(self, *args):
        if self._client:
            await self._client.aclose()

    def _sign(self, path: str, timestamp: int) -> str:
        base = f"{self.partner_id}{path}{timestamp}{self.access_token}{self.shop_id}"
        return hmac.new(
            self.partner_key.encode(),
            base.encode(),
            hashlib.sha256,
        ).hexdigest()

    def _common_params(self, path: str, timestamp: int) -> dict:
        return {
            "partner_id":   self.partner_id,
            "shop_id":      self.shop_id,
            "access_token": self.access_token,
            "timestamp":    timestamp,
            "sign":         self._sign(path, timestamp),
        }

    async def _get(self, path: str, extra: dict | None = None) -> dict:
        ts     = int(time.time())
        params = self._common_params(path, ts)
        if extra:
            params.update(extra)
        url = f"{self.base_url}{path}"
        resp = await self._client.get(url, params=params)
        _cek_status(resp)
        data = resp.json()
        err  = data.get("error") or ""
        if err and err not in ("", "error_none"):
            raise RuntimeError(f"Shopee API error [{path}]: {err}, {data.get('message', '')}")
        return data

    async def _post(self, path: str, body: dict) -> dict:
        ts     = int(time.time())
        params = self._common_params(path, ts)
        url = f"{self.base_url}{path}"
        resp = await self._client.post(url, params=params, json=body)
        _cek_status(resp)
        data = resp.json()
        err  = data.get("error") or ""
        if err and err not in ("", "error_none"):
            raise RuntimeError(f"Shopee API error [{path}]: {err}, {data.get('message', '')}")
        return data

    async def _post_raw(self, path: str, body: dict) -> bytes:
        ts     = int(time.time())
        params = self._common_params(path, ts)
        resp = await self._client.post(f"{self.base_url}{path}", params=params, json=body)
        _cek_status(resp)
        if "json" in (resp.headers.get("content-type") or ""):
            data = resp.json()
            raise RuntimeError(f"Shopee API error [{path}]: {data.get('error')}, {data.get('message', '')}")
        return resp.content

    async def _post_file(self, path: str, berkas: dict,
                         data: dict | None = None,
                         publik: bool = True) -> dict:
        """POST multipart (unggah berkas).

        `publik=True` memakai tanda tangan TINGKAT PARTNER: media_space bukan
        milik satu toko, jadi shop_id & access_token tidak ikut ditandatangani
        maupun dikirim. Mengirimnya tetap membuat Shopee membalas `wrong_sign`
        — basis tanda tangannya memang beda rumus, bukan sekadar beda isi.
        """
        ts = int(time.time())
        if publik:
            base = f"{self.partner_id}{path}{ts}"
            sign = hmac.new(self.partner_key.encode(), base.encode(),
                            hashlib.sha256).hexdigest()
            params = {"partner_id": self.partner_id, "timestamp": ts, "sign": sign}
        else:
            params = self._common_params(path, ts)
        resp = await self._client.post(f"{self.base_url}{path}", params=params,
                                       files=berkas, data=data or {})
        _cek_status(resp)
        hasil = resp.json()
        err = hasil.get("error") or ""
        if err and err not in ("", "error_none"):
            raise RuntimeError(f"Shopee API error [{path}]: {err}, {hasil.get('message', '')}")
        return hasil

    async def get_discount_list(self, status: str = "ongoing") -> dict:
        return await self._get("/api/v2/discount/get_discount_list", {
            "discount_status": status, "page_size": 100,
        })

    async def update_stock(self, item_id: int,
                           stock_list: list[dict]) -> dict:
        """Ubah stok satu produk Shopee.

        `stock_list` berisi `{"model_id": int, "seller_stock": [{"stock": int}]}`.
        Shopee memisahkan stok per gudang lewat `location_id`; tanpa itu
        berlaku untuk gudang baku, yang sesuai untuk penjual satu lokasi.

        PERINGATAN: stok yang sudah dikunci promo (flash sale) tidak ikut
        berkurang di sini dan tidak bisa ditarik kembali — menurunkan stok di
        bawah jumlah terkunci akan ditolak atau menyisakan selisih.
        """
        return await self._post("/api/v2/product/update_stock", {
            "item_id": item_id, "stock_list": stock_list,
        })

    async def update_price(self, item_id: int, price_list: list[dict]) -> dict:
        """Update harga DASAR item Shopee (gagal kalau item sedang dalam promosi
        Diskon aktif — pakai update_discount_item untuk itu)."""
        return await self._post("/api/v2/product/update_price", {
            "item_id": int(item_id),
            "price_list": [
                {"model_id": int(p["model_id"]), "original_price": float(p["original_price"])}
                for p in price_list
            ],
        })

    async def get_active_discount_id(self) -> int | None:
        data = await self.get_discount_list("ongoing")
        dl = (data.get("response") or {}).get("discount_list") or []
        return int(dl[0]["discount_id"]) if dl else None

    async def add_addon_deal(self, name: str, start_time: int, end_time: int) -> int:
        data = await self._post("/api/v2/add_on_deal/add_add_on_deal", {
            "add_on_deal_name": name, "start_time": int(start_time),
            "end_time": int(end_time), "promotion_type": 0,
            "promotion_purchase_limit": 5,
        })
        return int((data.get("response") or {}).get("add_on_deal_id"))

    async def add_addon_main_items(self, deal_id: int, item_ids: list[int]) -> dict:
        return await self._post("/api/v2/add_on_deal/add_add_on_deal_main_item", {
            "add_on_deal_id": int(deal_id),
            "main_item_list": [{"item_id": int(i), "status": 1} for i in item_ids],
        })

    async def add_addon_sub_items(self, deal_id: int, sub_items: list[dict]) -> dict:
        return await self._post("/api/v2/add_on_deal/add_add_on_deal_sub_item", {
            "add_on_deal_id": int(deal_id),
            "sub_item_list": [{
                "item_id": int(s["item_id"]), "model_id": int(s.get("model_id") or 0),
                "status": 1, "sub_item_input_price": float(s["price"]),
                "sub_item_limit": int(s.get("limit") or 100),
            } for s in sub_items],
        })

    async def add_voucher(self, payload: dict) -> int:
        """Buat voucher. Return voucher_id. Endpoint /api/v2/voucher/add_voucher.

        `voucher_type`: 1 = voucher TOKO (berlaku semua produk),
        2 = voucher PRODUK — wajib disertai `item_id_list`.
        Voucher produk berguna untuk mendorong barang baru tanpa menggerus
        margin produk lain yang sudah laku.
        """
        data = await self._post("/api/v2/voucher/add_voucher", payload)
        return int((data.get("response") or {}).get("voucher_id"))

    async def delete_voucher(self, voucher_id: int) -> dict:
        return await self._post("/api/v2/voucher/delete_voucher", {"voucher_id": int(voucher_id)})

    async def get_voucher(self, voucher_id: int) -> dict:
        data = await self._get("/api/v2/voucher/get_voucher", {"voucher_id": int(voucher_id)})
        return data.get("response") or {}

    async def get_voucher_list(self, status: str = "upcoming") -> dict:
        return await self._get("/api/v2/voucher/get_voucher_list", {
            "status": status, "page_size": 100, "page_no": 1,
        })

    async def get_flash_sale_slots(self, start_time: int, end_time: int) -> dict:
        return await self._get("/api/v2/shop_flash_sale/get_time_slot_id", {
            "start_time": int(start_time), "end_time": int(end_time),
        })

    async def create_flash_sale(self, timeslot_id: int) -> int:
        data = await self._post("/api/v2/shop_flash_sale/create_shop_flash_sale", {
            "timeslot_id": int(timeslot_id),
        })
        return int((data.get("response") or {}).get("flash_sale_id"))

    async def add_flash_sale_items(self, flash_sale_id: int, items: list[dict]) -> dict:
        return await self._post("/api/v2/shop_flash_sale/add_shop_flash_sale_items", {
            "flash_sale_id": int(flash_sale_id), "items": items,
        })

    async def get_bundle_deal_list(self, time_status: int = 1) -> list[dict]:
        """Bundle Deal (beli N hemat X). time_status: 1=upcoming 2=ongoing 3=expired."""
        data = await self._get("/api/v2/bundle_deal/get_bundle_deal_list",
                               {"time_status": int(time_status), "page_size": 100})
        return (data.get("response") or {}).get("bundle_deal_list") or []

    async def get_bundle_deal_items(self, bundle_deal_id: int) -> list[dict]:
        data = await self._get("/api/v2/bundle_deal/get_bundle_deal_item",
                               {"bundle_deal_id": int(bundle_deal_id)})
        return (data.get("response") or {}).get("item_list") or []

    async def add_bundle_deal(self, nama: str, start_time: int, end_time: int,
                              diskon_persen: int, min_amount: int = 2,
                              purchase_limit: int = 100) -> int:
        """Buat Bundle Deal persentase. Return bundle_deal_id.

        `nama` maks 25 karakter. `purchase_limit` TIDAK boleh 0 — Shopee menolak
        dengan "can't be nil or less than 1"; pakai angka besar kalau ingin
        praktis tanpa batas.
        """
        data = await self._post("/api/v2/bundle_deal/add_bundle_deal", {
            "name": nama[:25],
            "start_time": int(start_time), "end_time": int(end_time),
            "rule_type": 2,
            "discount_percentage": int(diskon_persen),
            "min_amount": int(min_amount),
            "purchase_limit": int(purchase_limit),
        })
        return int((data.get("response") or {}).get("bundle_deal_id"))

    async def add_bundle_deal_items(self, bundle_deal_id: int,
                                    item_ids: list[int]) -> tuple[int, list[dict]]:
        """Masukkan produk ke bundle. Return (jumlah_sukses, daftar_gagal).

        Tiap entri WAJIB punya `status` — tanpa itu Shopee menolak seluruh
        panggilan dengan "status:fe param error".

        ⚠️ Produk yang menjadi MAIN ITEM di add-on deal DITOLAK di sini, dan
        Shopee hanya menjawab `bundle_deal_error_unknown` tanpa keterangan.
        Sub item add-on justru boleh. Terbukti: dari 20 produk yang dikirim,
        11 gagal dan semuanya persis main item add-on (irisan main×bundle = 0,
        sub×bundle = 8).
        """
        data = await self._post("/api/v2/bundle_deal/add_bundle_deal_item", {
            "bundle_deal_id": int(bundle_deal_id),
            "item_list": [{"item_id": int(i), "status": 1} for i in item_ids],
        })
        gagal = (data.get("response") or {}).get("failed_list") or []
        return len(item_ids) - len(gagal), gagal

    async def get_follow_prize_list(self, status: str = "ongoing") -> list[dict]:
        data = await self._get("/api/v2/follow_prize/get_follow_prize_list",
                               {"status": status})
        return (data.get("response") or {}).get("follow_prize_list") or []

    async def get_flash_sale_model_count(self, flash_sale_id: int) -> tuple[int, list[str]]:
        """(jumlah MODEL aktif, alasan penolakan) di satu flash sale.

        `get_shop_flash_sale_items` mengembalikan `item_info` per ITEM tapi
        `models` per MODEL — menghitung baris item lalu membandingkannya dengan
        jumlah model yang dikirim memberi kesan banyak yang ditolak padahal
        tidak. Model ber-status 0 = varian lain dari item yang sama yang memang
        tidak diikutkan, bukan penolakan.
        """
        data = await self._get("/api/v2/shop_flash_sale/get_shop_flash_sale_items", {
            "flash_sale_id": int(flash_sale_id), "offset": 0, "limit": 100,
        })
        models = (data.get("response") or {}).get("models") or []
        aktif = sum(1 for m in models if m.get("status") == 1)
        tolak = [f'{m.get("model_name")}: {m["reject_reason"]}'
                 for m in models if m.get("reject_reason")]
        return aktif, tolak

    async def delete_flash_sale(self, flash_sale_id: int) -> dict:
        return await self._post("/api/v2/shop_flash_sale/delete_shop_flash_sale", {
            "flash_sale_id": int(flash_sale_id),
        })

    async def get_ads_campaign_ids(self, offset: int = 0, limit: int = 100) -> dict:
        """Daftar campaign iklan level PRODUK. Butuh izin Ads dari Shopee."""
        return await self._get("/api/v2/ads/get_product_level_campaign_id_list", {
            "offset": offset, "limit": limit,
        })

    async def get_ads_campaign_settings(self, campaign_ids: list[int]) -> dict:
        return await self._get("/api/v2/ads/get_product_level_campaign_setting_info", {
            "campaign_id_list": ",".join(str(c) for c in campaign_ids[:100]),
            "info_type_list": "1,2",
        })

    async def get_ads_daily_performance(self, campaign_ids: list[int],
                                        start_date: str, end_date: str) -> dict:
        return await self._get("/api/v2/ads/get_product_campaign_daily_performance", {
            "campaign_id_list": ",".join(str(c) for c in campaign_ids[:100]),
            "start_date": start_date, "end_date": end_date,
        })

    async def get_flash_sale_list(self, status_type: int, start_time: int, end_time: int) -> list[dict]:
        """Flash sale toko dalam rentang. type: 0=all 1=upcoming 2=ongoing 3=expired."""
        out: list[dict] = []
        offset = 0
        while True:
            data = await self._get("/api/v2/shop_flash_sale/get_shop_flash_sale_list", {
                "type": int(status_type), "start_time": int(start_time),
                "end_time": int(end_time), "offset": offset, "limit": 100,
            })
            resp = data.get("response")
            rows = resp.get("flash_sale_list") if isinstance(resp, dict) else (resp or [])
            if not rows:
                break
            out.extend(rows)
            if len(rows) < 100:
                break
            offset += len(rows)
        return out

    async def get_flash_sale_items(self, flash_sale_id: int) -> list[dict]:
        out: list[dict] = []
        offset = 0
        while True:
            data = await self._get("/api/v2/shop_flash_sale/get_shop_flash_sale_items", {
                "flash_sale_id": int(flash_sale_id), "offset": offset, "limit": 100,
            })
            resp = data.get("response") or {}
            rows = resp.get("item_info") or [] if isinstance(resp, dict) else []
            if not rows:
                break
            out.extend(rows)
            if len(rows) < 100:
                break
            offset += len(rows)
        return out

    async def get_busy_flash_items(self, days_ahead: int = 14) -> set[int]:
        """item_id yang SUDAH terpakai di flash sale ongoing/upcoming.

        Shopee tolak item yang sudah ada di flash sale lain → tanpa filter ini
        sesi berikutnya jadi kosong (semua item failed).
        """
        now = int(datetime.now(timezone.utc).timestamp())
        busy: set[int] = set()
        for st in (1, 2):
            try:
                sales = await self.get_flash_sale_list(st, now - 86400, now + days_ahead * 86400)
            except Exception as e:
                logger.warning("Shopee get_flash_sale_list(%s) gagal: %s", st, e)
                continue
            for fs in sales:
                fid = fs.get("flash_sale_id")
                if not fid or not (fs.get("enabled_item_count") or fs.get("item_count")):
                    continue
                try:
                    for it in await self.get_flash_sale_items(int(fid)):
                        if it.get("item_id"):
                            busy.add(int(it["item_id"]))
                except Exception as e:
                    logger.warning("Shopee get_flash_sale_items(%s) gagal: %s", fid, e)
        return busy

    async def get_addon_deal_list(self, status: str = "upcoming") -> dict:
        return await self._get("/api/v2/add_on_deal/get_add_on_deal_list", {
            "promotion_status": status, "page_size": 100,
        })

    async def delete_addon_deal(self, deal_id: int) -> dict:
        return await self._post("/api/v2/add_on_deal/delete_add_on_deal", {"add_on_deal_id": int(deal_id)})

    async def get_discount_members(self, discount_id: int) -> set[tuple[int, int]]:
        members: set[tuple[int, int]] = set()
        page = 1
        while True:
            data = await self._get("/api/v2/discount/get_discount", {
                "discount_id": int(discount_id), "page_no": page, "page_size": 100,
            })
            resp = data.get("response") or {}
            items = resp.get("item_list") or []
            for it in items:
                iid = int(it.get("item_id") or 0)
                models = it.get("model_list") or []
                if not models:
                    members.add((iid, 0))
                for m in models:
                    members.add((iid, int(m.get("model_id") or 0)))
            if not resp.get("more") or not items:
                break
            page += 1
        return members

    async def update_discount_item(self, discount_id: int, item_list: list[dict]) -> dict:
        """Ubah harga promo di kampanye Diskon. item_list = [{item_id,
        model_list:[{model_id, model_promotion_price}]}] (model_id=0 → item-level).
        Endpoint: /api/v2/discount/update_discount_item."""
        out = []
        for it in item_list:
            models = it.get("model_list") or []
            has_variant = any(int(m["model_id"]) != 0 for m in models)
            if has_variant:
                out.append({"item_id": int(it["item_id"]),
                            "model_list": [{"model_id": int(m["model_id"]),
                                            "model_promotion_price": float(m["price"])} for m in models]})
            else:
                out.append({"item_id": int(it["item_id"]),
                            "item_promotion_price": float(models[0]["price"])})
        return await self._post("/api/v2/discount/update_discount_item", {
            "discount_id": int(discount_id), "item_list": out,
        })

    async def fetch_all_ads(self, periode: str) -> list[dict]:
        """Ambil daily ad expense utk periode (YYYY-MM). Chunk <=15 hari (constraint
        API: range <=1 bulan) + cap end <= kemarin (API tolak tanggal future)."""
        from datetime import datetime as _dt, timezone as _tz, timedelta as _td
        y, m = int(periode[:4]), int(periode[5:7])
        first = _dt(y, m, 1, tzinfo=_tz.utc)
        month_end = (_dt(y + (m // 12), (m % 12) + 1, 1, tzinfo=_tz.utc) - _td(days=1))
        end = min(month_end, _dt.now(_tz.utc) - _td(days=1))
        if end < first:
            return []
        days: list[dict] = []
        cs = first
        while cs <= end:
            ce = min(cs + _td(days=14), end)
            try:
                raw = await self.fetch_ads_daily_raw(cs.strftime("%d-%m-%Y"), ce.strftime("%d-%m-%Y"))
                resp = raw.get("response")
                if isinstance(resp, list):
                    days.extend(resp)
                elif isinstance(resp, dict):
                    for v in resp.values():
                        if isinstance(v, list):
                            days.extend(v)
            except Exception as e:
                logger.warning("Shopee ads chunk %s gagal: %s", periode, e)
            cs = ce + _td(days=1)
            await asyncio.sleep(_REQUEST_DELAY_S)
        return days

    async def fetch_ads_daily_raw(self, start_date: str, end_date: str) -> dict:
        """Raw /api/v2/ads/get_all_cpc_ads_daily_performance (spend harian shop-level).
        Tanggal format 'DD-MM-YYYY'. Field utama tiap hari: expense (biaya iklan)."""
        return await self._get("/api/v2/ads/get_all_cpc_ads_daily_performance", {
            "start_date": start_date,
            "end_date":   end_date,
        })

    async def iter_orders(
        self, time_from: int, time_to: int
    ) -> AsyncGenerator[list[str], None]:
        """Yield batches of order_sn strings.

        Shopee API get_order_list hanya boleh window <=15 hari per call.
        Untuk window lebih besar (mis. 1 bulan), kita chunk jadi segmen
        15 hari + maintain pagination cursor per segmen.
        """
        path = "/api/v2/order/get_order_list"
        MAX_WINDOW_SECONDS = 15 * 24 * 3600

        chunk_start = time_from
        while chunk_start < time_to:
            chunk_end = min(chunk_start + MAX_WINDOW_SECONDS - 1, time_to)
            cursor = ""

            while True:
                params: dict = {
                    "time_range_field": "create_time",
                    "time_from":        chunk_start,
                    "time_to":          chunk_end,
                    "page_size":        ORDER_PAGE_SIZE,
                    "response_optional_fields": "order_status",
                }
                if cursor:
                    params["cursor"] = cursor

                data = await self._get(path, params)
                result = data.get("response", {})
                orders = result.get("order_list", [])

                if orders:
                    yield [o["order_sn"] for o in orders]

                if not result.get("more", False):
                    break
                cursor = result.get("next_cursor", "")
                await asyncio.sleep(_REQUEST_DELAY_S)

            chunk_start = chunk_end + 1
            await asyncio.sleep(_REQUEST_DELAY_S)

    _DETAIL_FIELDS_DASAR = (
        "buyer_username,recipient_address,item_list,"
        "payment_method,total_amount,buyer_paid_amount,"
        "estimated_shipping_fee,voucher_from_shopee,voucher_from_seller"
    )
    _DETAIL_FIELDS_KIRIM = "shipping_carrier,pickup_done_time,cancel_by,cancel_reason"

    async def get_order_details(self, order_sns: list[str]) -> list[ShopeeOrder]:
        """Ambil detail order termasuk item, alamat, buyer, dan kurir.

        Field pengiriman diminta bersama field dasar. Kalau Shopee menolak
        permintaan itu, batch diulang dengan field dasar saja dan sisa sync
        memakai field dasar — data pengiriman boleh kosong, pesanannya tidak
        boleh hilang.
        """
        path   = "/api/v2/order/get_order_detail"
        result = []
        fields = f"{self._DETAIL_FIELDS_DASAR},{self._DETAIL_FIELDS_KIRIM}"
        for i in range(0, len(order_sns), DETAIL_BATCH_SIZE):
            batch = order_sns[i : i + DETAIL_BATCH_SIZE]
            try:
                daftar = await self._detail_batch(path, batch, fields)
            except RuntimeError as e:
                if fields == self._DETAIL_FIELDS_DASAR:
                    raise
                logger.warning("Shopee menolak field pengiriman, lanjut tanpa: %s", e)
                fields = self._DETAIL_FIELDS_DASAR
                daftar = await self._detail_batch(path, batch, fields)
            for raw in daftar:
                result.append(self._parse_order(raw))
            await asyncio.sleep(_REQUEST_DELAY_S)
        return result

    async def _detail_batch(self, path: str, batch: list[str], fields: str) -> list[dict]:
        """One detail call. Shopee answers `error_not_found` for the WHOLE batch when one order in it no
        longer exists, which used to fail a full month's sync (Shopee 2026-01). Then the batch is fetched
        one order at a time and only the missing order is skipped."""
        try:
            data = await self._get(path, {"order_sn_list": ",".join(batch), "response_optional_fields": fields})
        except RuntimeError as e:
            if "error_not_found" not in str(e):
                raise
            if len(batch) == 1:
                logger.warning("Pesanan Shopee %s tidak ditemukan (error_not_found), dilewati", batch[0])
                return []
            hasil = []
            for sn in batch:
                hasil += await self._detail_batch(path, [sn], fields)
                await asyncio.sleep(_REQUEST_DELAY_S)
            return hasil
        return data.get("response", {}).get("order_list", [])

    def _parse_order(self, raw: dict) -> ShopeeOrder:
        addr = raw.get("recipient_address") or {}
        items = []
        for item in raw.get("item_list") or []:
            # Shopee v2 field names (verified dari production response):
            #   model_original_price  = harga sebelum diskon per unit
            #   model_discounted_price = harga net per unit (setelah diskon seller)
            # Fallback ke v1 names utk backward compat.
            orig_price = float(
                item.get("model_original_price")
                or item.get("original_price")
                or item.get("item_price")
                or 0
            )
            deal_price = float(
                item.get("model_discounted_price")
                or item.get("discounted_price")
                or item.get("deal_price")
                or 0
            )
            # Kalau deal_price 0 (no discount applied), pakai orig_price
            if deal_price == 0:
                deal_price = orig_price

            items.append(ShopeeOrderItem(
                item_id     = item.get("item_id", 0),
                model_id    = item.get("model_id", 0),
                seller_sku  = item.get("model_sku") or item.get("item_sku") or "",
                variation   = item.get("model_name") or "",
                item_name   = item.get("item_name") or "",
                quantity    = int(item.get("model_quantity_purchased") or item.get("quantity_purchased") or 1),
                item_price  = orig_price,
                deal_price  = deal_price,
            ))
        return ShopeeOrder(
            order_sn           = raw.get("order_sn", ""),
            order_status       = raw.get("order_status", ""),
            create_time        = int(raw.get("create_time") or 0),
            update_time        = int(raw.get("update_time") or 0),
            pay_time           = raw.get("pay_time"),
            buyer_username     = raw.get("buyer_username") or "",
            payment_method     = raw.get("payment_method") or "",
            total_amount       = float(raw.get("total_amount") or 0),
            buyer_paid_amount  = float(raw.get("buyer_paid_amount") or 0),
            cod_amount         = float(raw.get("cod_amount") or 0),
            platform_voucher   = float(raw.get("voucher_from_shopee") or 0),
            seller_voucher     = float(raw.get("voucher_from_seller") or 0),
            estimated_shipping = float(raw.get("estimated_shipping_fee") or 0),
            recipient_name     = addr.get("name") or "",
            recipient_phone    = addr.get("phone") or "",
            full_address       = addr.get("full_address") or "",
            province           = addr.get("state") or "",
            city               = addr.get("city") or "",
            district           = addr.get("district") or "",
            zipcode            = addr.get("zipcode") or "",
            items              = items,
            raw                = raw,
            shipping_carrier   = raw.get("shipping_carrier") or "",
            pickup_done_time   = raw.get("pickup_done_time") or None,
            cancel_by          = raw.get("cancel_by") or "",
            cancel_reason      = raw.get("cancel_reason") or "",
        )

    async def get_tracking_number(self, order_sn: str) -> str | None:
        """No. resi satu pesanan (/logistics/get_tracking_number, hanya BACA).
        Baru ada setelah pengiriman diatur; sebelum itu kosong."""
        data = await self._get("/api/v2/logistics/get_tracking_number",
                               {"order_sn": order_sn})
        return ((data.get("response") or {}).get("tracking_number") or "").strip() or None

    async def iter_payments(
        self, time_from: int, time_to: int
    ) -> AsyncGenerator[list[ShopeePayment], None]:
        """Yield batches of ShopeePayment (settlement/escrow records).

        Shopee deprecated /api/v2/payment/get_payment_list (404 now).
        Switch ke get_escrow_list (list order_sn yg sudah escrow released)
        + get_escrow_detail per order_sn untuk dapat fee breakdown.

        get_escrow_list limit: release_time window <= 15 hari, sama dgn
        order list. Jadi pakai chunking pattern yg sama.
        """
        list_path   = "/api/v2/payment/get_escrow_list"
        detail_path = "/api/v2/payment/get_escrow_detail"
        MAX_WINDOW  = 15 * 24 * 3600

        all_order_sns: list[str] = []
        chunk_start = time_from
        while chunk_start < time_to:
            chunk_end = min(chunk_start + MAX_WINDOW - 1, time_to)
            page_no = 1
            while True:
                try:
                    data = await self._get(list_path, {
                        "release_time_from": chunk_start,
                        "release_time_to":   chunk_end,
                        "page_no":           page_no,
                        "page_size":         PAYMENT_PAGE_SIZE,
                    })
                except Exception as e:
                    logger.warning("Shopee escrow_list chunk gagal: %s", e)
                    break

                result = data.get("response", {})
                escrow_list = result.get("escrow_list") or []

                for esc in escrow_list:
                    sn = esc.get("order_sn")
                    if sn:
                        all_order_sns.append(sn)

                if not result.get("more", False):
                    break
                page_no += 1
                await asyncio.sleep(_REQUEST_DELAY_S)

            chunk_start = chunk_end + 1
            await asyncio.sleep(_REQUEST_DELAY_S)

        batch: list[ShopeePayment] = []
        for sn in all_order_sns:
            try:
                detail_data = await self._get(detail_path, {"order_sn": sn})
            except Exception as e:
                logger.warning("Shopee escrow_detail %s gagal: %s", sn, e)
                await asyncio.sleep(_REQUEST_DELAY_S)
                continue

            response = detail_data.get("response", {})
            if response:
                batch.append(self._parse_escrow_detail(sn, response))

            if len(batch) >= 20:
                yield batch
                batch = []
            await asyncio.sleep(_REQUEST_DELAY_S)

        if batch:
            yield batch

    def _parse_escrow_detail(self, order_sn: str, raw: dict) -> ShopeePayment:
        """Map response get_escrow_detail ke ShopeePayment.

        Struktur Shopee escrow_detail:
          order_income.escrow_amount          = settlement_amount
          order_income.original_price         = order_amount
          order_income.commission_fee         = komisi marketplace
          order_income.service_fee            = service fee
          order_income.transaction_fee        = transaction fee
          order_income.campaign_fee           = biaya campaign
          order_income.shopee_voucher         = subsidi shopee
          order_income.seller_voucher         = subsidi seller
          order_income.ams_commission_fee     = AMS commission
        """
        income = raw.get("order_income") or {}
        return ShopeePayment(
            ordersn            = order_sn,
            order_sn           = order_sn,
            amount             = float(income.get("escrow_amount") or 0),
            order_amount       = float(income.get("original_price") or income.get("order_amount") or 0),
            transaction_fee    = float(income.get("transaction_fee") or 0),
            service_fee        = float(income.get("service_fee") or 0),
            campaign_fee       = float(income.get("campaign_fee") or 0),
            commission_fee     = float(income.get("commission_fee") or 0),
            ams_commission_fee = float(income.get("ams_commission_fee") or 0),
            transaction_type   = raw.get("buyer_payment_method") or "",
            completion_time    = raw.get("escrow_release_time"),
            raw                = raw,
        )

    async def fetch_all_orders(self, periode: str) -> list[ShopeeOrder]:
        year, month = int(periode[:4]), int(periode[5:7])
        wib = timezone(timedelta(hours=7))   # the WIB month, the same boundary as clean_sales.bulan
        start = int(datetime(year, month, 1, tzinfo=wib).timestamp())
        if month == 12:
            end = int(datetime(year + 1, 1, 1, tzinfo=wib).timestamp()) - 1
        else:
            end = int(datetime(year, month + 1, 1, tzinfo=wib).timestamp()) - 1

        all_sns: list[str] = []
        async for batch_sns in self.iter_orders(start, end):
            all_sns.extend(batch_sns)

        if not all_sns:
            return []

        return await self.get_order_details(all_sns)

    async def fetch_all_payments(self, periode: str) -> list[ShopeePayment]:
        """Ambil payment/escrow untuk order bulan tertentu (YYYY-MM).

        Escrow Shopee cair ~7-14 hari SETELAH order selesai → escrow utk order
        akhir bulan sering release di bulan berikutnya. Kalau window release_time
        cuma bulan itu, order tsb nyangkut 'belum_turun'. Jadi window di-lebarkan
        ~60 hari setelah akhir bulan (cap ke now). Match by order_sn → order bulan
        berikutnya yg ikut ter-scan diabaikan; upsert idempotent (per order_item_key).
        """
        year, month = int(periode[:4]), int(periode[5:7])
        start = int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp())
        if month == 12:
            month_end = int(datetime(year + 1, 1, 1, tzinfo=timezone.utc).timestamp()) - 1
        else:
            month_end = int(datetime(year, month + 1, 1, tzinfo=timezone.utc).timestamp()) - 1
        now_ts = int(datetime.now(timezone.utc).timestamp())
        end = min(month_end + 60 * 24 * 3600, now_ts)

        payments: list[ShopeePayment] = []
        async for batch in self.iter_payments(start, end):
            payments.extend(batch)
        return payments


async def _do_refresh(db: AsyncSession, token: OAuthToken) -> OAuthToken:
    ts   = int(time.time())
    path = "/api/v2/auth/access_token/get"

    def _sign_internal(partner_id: int, partner_key: str, path: str, ts: int) -> str:
        base = f"{partner_id}{path}{ts}"
        return hmac.new(partner_key.encode(), base.encode(), hashlib.sha256).hexdigest()

    # Token app kedua (shopee_ams) harus diperbarui dengan ID/key app-nya sendiri.
    _, partner_id, partner_key = kredensial_app(
        "ams" if token.marketplace == MARKETPLACE_AMS else "utama")
    params = {
        "partner_id": partner_id,
        "timestamp":  ts,
        "sign":       _sign_internal(partner_id, partner_key, path, ts),
    }
    payload = {
        "refresh_token": token.refresh_token,
        "shop_id":       int(token.shop_id),
        "partner_id":    partner_id,
    }

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(
            f"{settings.SHOPEE_API_BASE.rstrip('/')}{path}",
            params=params,
            json=payload,
        )
        _cek_status(resp)
        data = resp.json()

    err = data.get("error") or ""
    if err and err not in ("", "error_none"):
        raise RuntimeError(f"Shopee refresh error: {err}")

    now = datetime.now(timezone.utc)
    token.access_token       = data.get("access_token", token.access_token)
    token.refresh_token      = data.get("refresh_token", token.refresh_token)
    token.expires_at         = now + timedelta(seconds=int(data.get("expire_in", 14400)))
    token.refresh_expires_at = now + timedelta(seconds=int(data.get("refresh_token_expire_in", 86400 * 30)))
    token.raw_response       = data
    token.updated_at         = now
    await db.commit()
    return token
