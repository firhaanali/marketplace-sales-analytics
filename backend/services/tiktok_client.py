from __future__ import annotations

import asyncio
import hashlib
import hmac
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncGenerator

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings
from models.models import OAuthToken
from services.rincian_biaya import dari_tiktok

logger = get_logger(__name__)


BASE_URL = settings.TIKTOK_API_BASE
API_VERSION = "202309"

_ORDERS_SEARCH = f"/order/{API_VERSION}/orders/search"
_ORDERS_DETAIL = "/order/202507/orders"
_STATEMENTS    = f"/finance/{API_VERSION}/statements"
_STMT_TXN_VER  = "202501"

# Rate limit: TikTok finance endpoints lebih ketat. Delay antar-request +
# retry/backoff saat 429 (lihat _get/_post).
_REQUEST_DELAY_S = 0.2
_MAX_429_RETRY   = 6      # ~1+2+4+8+16+16 detik total backoff maksimum

ORDER_PAGE_SIZE = 100
SETTLEMENT_PAGE_SIZE = 100


@dataclass
class TikTokOrder:
    order_id: str
    order_status: str          # UNPAID, ON_HOLD, AWAITING_SHIPMENT, SHIPPED, DELIVERED, CANCELLED, etc.
    create_time: int
    update_time: int
    buyer_username: str
    total_amount: float
    payment_method: str
    fulfillment_type: str
    shipping_provider: str
    tracking_number: str
    cancel_reason: str
    cancel_by: str             # "User" / "System" / "Seller" — sudah dipetakan dari cancellation_initiator
    recipient_name: str
    recipient_phone: str
    province: str
    city: str
    district: str
    zipcode: str
    detail_address: str
    sku_list: list[dict]
    raw: dict = field(default_factory=dict)


@dataclass
class TikTokSettlement:
    settlement_id: str
    order_id: str
    settlement_time: int
    settlement_amount: float
    total_fees: float           # fee_tax_amount — semua fee digabung (negatif)
    platform_commission: float  # platform + bonus + pre_order + sfp + voucher + dynamic (negatif)
    affiliate_commission: float # affiliate + affiliate_ads (negatif)
    platform_discount: float    # diskon yang didanai marketplace (positif)
    rincian: dict | None = None


@dataclass
class TikTokPromotion:
    """
    Snapshot promosi/campaign/voucher dari TikTok Shop.

    Field di-normalisasi se-defensif mungkin karena nama field response
    berbeda antar tipe promosi (activity vs coupon). Raw data tetap disimpan
    di `raw` untuk diagnostic & finalisasi mapping.
    """
    external_id: str
    title: str
    promotion_type: str
    status: str
    begin_time: int
    end_time: int
    discount_pct: float | None
    discount_amount: float | None
    min_spend: float | None
    quota: int | None
    raw: dict = field(default_factory=dict)


def _sign(params: dict[str, Any], app_secret: str, body: str = "") -> str:
    # Standard TikTok V2 sign: exclude only sign, access_token, and _path (internal)
    # shop_id (IDLC87LLBE) and version (202507) MUST be included in the sign
    exclude = {"sign", "access_token", "_path"}
    sorted_keys = sorted(k for k in params if k not in exclude)
    parts = []
    for k in sorted_keys:
        v = params[k]
        if isinstance(v, list):
            for item in sorted(str(x) for x in v):
                parts.append(f"{k}{item}")
        else:
            parts.append(f"{k}{v}")
    param_str = "".join(parts)

    path = params.get("_path", "")

    base = app_secret + path + param_str + body + app_secret

    # Sign material berisi timestamp/app_key/cipher — turunkan ke DEBUG agar
    # tidak ramai di prod log dan tidak bocor ke aggregator log.
    logger.debug("TikTok sign keys [%s]: %s", path, sorted_keys)
    logger.debug("TikTok sign param_str [%s]: %s", path, param_str)

    return hmac.new(
        app_secret.encode("utf-8"),
        base.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


async def fetch_shop_info(
    access_token: str,
    app_key: str,
    app_secret: str,
) -> tuple[str | None, str | None]:
    """
    Ambil shop_cipher dan shop_code dari /authorization/202309/shops.
    Diperlukan untuk TikTok Custom App.

    Returns:
        (cipher, shop_code) — keduanya bisa None jika gagal.
    """
    _path = "/authorization/202309/shops"
    params: dict[str, Any] = {
        "app_key":      app_key,
        "timestamp":    str(int(time.time())),
        "_path":        _path,
        "access_token": access_token,
    }
    params["sign"] = _sign(params, app_secret)
    params.pop("_path", None)

    headers = {"x-tts-access-token": access_token}

    try:
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=15) as client:
            resp = await client.get(_path, params=params, headers=headers)

        if not resp.is_success:
            logger.warning(
                "TikTok %s HTTP %s", _path, resp.status_code,
            )
            return None, None

        data = resp.json()
        if data.get("code") != 0:
            logger.warning(
                "TikTok %s error: code=%s msg=%s",
                _path, data.get("code"), data.get("message"),
            )
            return None, None

        shops = data.get("data", {}).get("shops", [])
        if shops:
            shop = shops[0]
            return shop.get("cipher"), shop.get("code")

    except Exception as e:
        logger.warning("TikTok fetch_shop_info failed: %s", e)

    return None, None


class TikTokClient:
    def __init__(
        self,
        shop_id: str,
        access_token: str,
        app_key: str,
        app_secret: str,
        shop_cipher: str | None = None,
        shop_code: str | None = None,
    ):
        self.shop_id = shop_id
        self.access_token = access_token
        self.app_key = app_key
        self.app_secret = app_secret
        self.shop_cipher = shop_cipher
        self.shop_code = shop_code
        self._http: httpx.AsyncClient | None = None
        # Diisi oleh iter_settlements: biaya GMV ads + retur dari statement.
        self.ads_records: list[dict] = []
        self.return_records: list[dict] = []

    @staticmethod
    def _kredensial(app: str) -> tuple[str, str, str]:
        return ("tiktok", settings.TIKTOK_APP_KEY, settings.TIKTOK_APP_SECRET)

    @classmethod
    async def from_db(cls, db: AsyncSession, shop_id: str,
                      app: str = "main") -> "TikTokClient":
        mp, app_key, app_secret = cls._kredensial(app)
        token_row = (
            await db.execute(
                select(OAuthToken).where(
                    OAuthToken.marketplace == mp,
                    OAuthToken.shop_id == shop_id,
                    OAuthToken.is_active == True,
                )
            )
        ).scalar_one_or_none()

        if not token_row:
            raise ValueError(
                f"Tidak ada token aktif untuk TikTok shop_id={shop_id} (app={app})")

        now = datetime.now(timezone.utc)
        if token_row.expires_at and token_row.expires_at <= now:
            raise ValueError(
                f"Token TikTok shop {shop_id} sudah expired. "
                "Refresh token atau connect ulang dari halaman Koneksi API."
            )

        need_cipher = not token_row.shop_cipher and not settings.TIKTOK_SHOP_CIPHER
        need_code   = not token_row.shop_code and not settings.TIKTOK_SHOP_CODE

        if need_cipher or need_code:
            fetched_cipher, fetched_code = await cls._fetch_shop_info(
                token_row.access_token,
                app_key,
                app_secret,
            )
            changed = False
            if fetched_cipher and not token_row.shop_cipher:
                token_row.shop_cipher = fetched_cipher
                changed = True
            if fetched_code and not token_row.shop_code:
                token_row.shop_code = fetched_code
                changed = True
            if changed:
                await db.commit()
            logger.info("TikTok shop info fetched: shop=%s cipher_fetched=%s code_fetched=%s",
                        shop_id, fetched_cipher, fetched_code)

        if not token_row.shop_cipher:
            token_row.shop_cipher = settings.TIKTOK_SHOP_CIPHER or None
        if not token_row.shop_cipher:
            logger.warning("TikTok shop_cipher masih None: shop=%s. Set TIKTOK_SHOP_CIPHER di env.", shop_id)

        shop_code = token_row.shop_code or settings.TIKTOK_SHOP_CODE or None

        logger.info(
            "TikTokClient.from_db: shop=%s cipher=%s code=%s",
            shop_id,
            bool(token_row.shop_cipher),
            shop_code,
        )

        return cls(
            shop_id=shop_id,
            access_token=token_row.access_token,
            app_key=app_key,
            app_secret=app_secret,
            shop_cipher=token_row.shop_cipher,
            shop_code=shop_code,
        )

    @staticmethod
    async def _fetch_shop_info(access_token: str, app_key: str, app_secret: str) -> tuple[str | None, str | None]:
        return await fetch_shop_info(access_token, app_key, app_secret)

    async def __aenter__(self) -> "TikTokClient":
        self._http = httpx.AsyncClient(
            base_url=BASE_URL,
            timeout=30,
            headers={
                "Content-Type": "application/json",
                "x-tts-access-token": self.access_token,
            },
        )
        return self

    async def __aexit__(self, *args):
        if self._http:
            await self._http.aclose()

    def _build_params(self, path: str, extra: dict[str, Any] | None = None) -> dict:
        params: dict[str, Any] = {
            "app_key":   self.app_key,
            "timestamp": str(int(time.time())),
            "_path":     path,
        }
        if self.shop_cipher:
            params["shop_cipher"] = self.shop_cipher
        elif self.shop_id.isdigit():
            params["shop_id"] = self.shop_id
        else:
            params["shop_cipher"] = self.shop_id
        if extra:
            params.update(extra)

        params["sign"] = _sign(params, self.app_secret)

        params.pop("_path", None)
        return params

    async def _get(self, path: str, extra_params: dict | None = None) -> dict:
        if not self._http:
            raise RuntimeError("TikTokClient harus digunakan dalam konteks async with")

        last_text = ""
        for attempt in range(_MAX_429_RETRY):
            params = self._build_params(path, extra_params)
            await asyncio.sleep(_REQUEST_DELAY_S)
            resp = await self._http.get(path, params=params)
            if resp.status_code == 429:
                wait = min(2 ** attempt, 16)
                logger.warning("TikTok 429 GET [%s] backoff %ds (attempt %d/%d)",
                               path, wait, attempt + 1, _MAX_429_RETRY)
                last_text = resp.text
                await asyncio.sleep(wait)
                continue
            if resp.status_code >= 400:
                raise ValueError(f"TikTok API HTTP {resp.status_code} [{path}]: {resp.text}")
            body = resp.json()
            if not isinstance(body, dict):
                raise ValueError(f"TikTok API non-dict response [{path}]: {resp.text[:400]}")
            if body.get("code") != 0:
                raise ValueError(
                    f"TikTok API error [{path}]: code={body.get('code')} "
                    f"message={body.get('message')} request_id={body.get('request_id')}"
                )
            data = body.get("data")
            return data if isinstance(data, dict) else {}

        raise ValueError(f"TikTok API HTTP 429 [{path}] setelah {_MAX_429_RETRY}x retry: {last_text[:200]}")

    async def unggah_gambar(self, data: bytes, nama: str, mime: str, use_case: str = "MAIN_IMAGE") -> dict:
        """POST /product/202309/images/upload (multipart). Tanda tangan multipart tidak memuat body.
        Hasil: {uri, url, width, height}; `uri` dipakai sebagai image_id di API lain (mis. tolak retur)."""
        path = "/product/202309/images/upload"
        params = self._build_params(path)
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=60,
                                     headers={"x-tts-access-token": self.access_token}) as http:
            resp = await http.post(path, params=params, files={"data": (nama, data, mime)},
                                   data={"use_case": use_case})
        if resp.status_code >= 400:
            raise ValueError(f"TikTok API HTTP {resp.status_code} [{path}]: {resp.text[:300]}")
        body = resp.json()
        if body.get("code") != 0:
            raise ValueError(f"TikTok API error [{path}]: code={body.get('code')} message={body.get('message')}")
        return body.get("data") or {}

    async def _post(self, path: str, payload: dict, extra_params: dict | None = None) -> dict:
        if not self._http:
            raise RuntimeError("TikTokClient harus digunakan dalam konteks async with")

        import json
        body_str = json.dumps(payload, separators=(",", ":"))

        last_text = ""
        for attempt in range(_MAX_429_RETRY):
            params = self._build_params(path, extra_params)
            params["_path"] = path
            params["sign"] = _sign(params, self.app_secret, body_str)
            params.pop("_path", None)

            await asyncio.sleep(_REQUEST_DELAY_S)
            resp = await self._http.post(path, params=params, content=body_str)
            if resp.status_code == 429:
                wait = min(2 ** attempt, 16)
                logger.warning("TikTok 429 POST [%s] backoff %ds (attempt %d/%d)",
                               path, wait, attempt + 1, _MAX_429_RETRY)
                last_text = resp.text
                await asyncio.sleep(wait)
                continue
            if resp.status_code >= 400:
                raise ValueError(f"TikTok API HTTP {resp.status_code} [{path}]: {resp.text}")
            body = resp.json()
            if not isinstance(body, dict):
                raise ValueError(f"TikTok API non-dict response [{path}]: {resp.text[:400]}")
            if body.get("code") != 0:
                raise ValueError(
                    f"TikTok API error [{path}]: code={body.get('code')} "
                    f"message={body.get('message')} request_id={body.get('request_id')}"
                )
            data = body.get("data")
            return data if isinstance(data, dict) else {}

        raise ValueError(f"TikTok API HTTP 429 [{path}] setelah {_MAX_429_RETRY}x retry: {last_text[:200]}")

    async def _put(self, path: str, payload: dict, extra_params: dict | None = None) -> dict:
        if not self._http:
            raise RuntimeError("TikTokClient harus digunakan dalam konteks async with")

        import json
        body_str = json.dumps(payload, separators=(",", ":"))

        for attempt in range(_MAX_429_RETRY):
            params = self._build_params(path, extra_params)
            params["_path"] = path
            params["sign"] = _sign(params, self.app_secret, body_str)
            params.pop("_path", None)

            await asyncio.sleep(_REQUEST_DELAY_S)
            resp = await self._http.put(path, params=params, content=body_str)
            if resp.status_code == 429:
                wait = min(2 ** attempt, 16)
                logger.warning("TikTok 429 PUT [%s] backoff %ds (attempt %d/%d)",
                               path, wait, attempt + 1, _MAX_429_RETRY)
                await asyncio.sleep(wait)
                continue
            if resp.status_code >= 400:
                raise ValueError(f"TikTok API HTTP {resp.status_code} [{path}]: {resp.text}")
            body = resp.json()
            if not isinstance(body, dict):
                raise ValueError(f"TikTok API non-dict response [{path}]: {resp.text[:400]}")
            if body.get("code") != 0:
                raise ValueError(
                    f"TikTok API error [{path}]: code={body.get('code')} "
                    f"message={body.get('message')} request_id={body.get('request_id')}"
                )
            data = body.get("data")
            return data if isinstance(data, dict) else {}
        raise ValueError(f"TikTok API PUT [{path}] gagal setelah retry 429")

    async def update_inventory(self, product_id: str,
                               skus: list[dict]) -> dict:
        """Ubah stok satu produk TikTok.

        `skus` berisi `{"id": sku_id, "inventory": [{"warehouse_id": str,
        "quantity": int}]}`. Baru bisa dipakai sejak scope `Product` menyala.

        PERINGATAN: ini menulis ke toko yang sedang berjalan. Angka yang salah
        langsung terlihat pembeli dan bisa menyebabkan oversell — pesanan yang
        terlanjur masuk tidak bisa dibatalkan tanpa merugikan penilaian toko.
        """
        return await self._post(
            f"/product/202309/products/{product_id}/inventory/update",
            {"skus": skus},
        )

    async def iter_orders(
        self,
        from_ts: int,
        to_ts: int,
        order_status: str | None = None,
        use_update_time: bool = False,
    ) -> AsyncGenerator[TikTokOrder, None]:
        """
        Iterator async untuk orders dalam rentang waktu [from_ts, to_ts].

        use_update_time=False (default): filter by create_time — untuk sync per bulan.
        use_update_time=True: filter by update_time — untuk incremental sync agar
        order lama yang statusnya berubah (IN_TRANSIT→COMPLETED) ikut ter-update.
        """
        time_field = "update_time" if use_update_time else "create_time"
        page_token: str | None = None
        seen_ids: set[str] = set()
        fetched = 0

        while True:
            # TikTok V2 202309 search body pakai _ge (>=) dan _lt (<)
            body: dict[str, Any] = {
                f"{time_field}_ge": from_ts,
                f"{time_field}_lt": to_ts + 1,
            }
            if order_status:
                body["order_status"] = order_status

            qp: dict[str, Any] = {
                "page_size":  ORDER_PAGE_SIZE,
                "sort_field": time_field,
                "sort_order": "DESC",
            }
            if page_token:
                qp["page_token"] = page_token

            search_data = await self._post(_ORDERS_SEARCH, payload=body, extra_params=qp)

            order_ids: list[str] = []
            for item in (search_data.get("orders") or search_data.get("order_list", [])):
                if isinstance(item, str):
                    order_ids.append(item)
                elif isinstance(item, dict):
                    oid = str(item.get("id") or item.get("order_id", ""))
                    if oid:
                        order_ids.append(oid)

            if not order_ids:
                break

            # Hanya proses ID yang belum pernah dilihat (cegah pagination loop)
            new_ids = [oid for oid in order_ids if oid not in seen_ids]
            seen_ids.update(order_ids)

            logger.info(
                "TikTok search page (%s): total=%s ids=%d new=%d",
                time_field,
                search_data.get("total_count"),
                len(order_ids),
                len(new_ids),
            )

            if not new_ids:
                logger.info("TikTok iter_orders: pagination loop terdeteksi, berhenti")
                break

            # Fetch detail per batch of 50 — retry sekali jika 500
            for i in range(0, len(new_ids), 50):
                batch = sorted(new_ids[i : i + 50])
                for attempt in range(2):
                    try:
                        detail_data = await self._get(
                            _ORDERS_DETAIL, extra_params={"ids": ",".join(batch)}
                        )
                        break
                    except ValueError as exc:
                        if "HTTP 500" in str(exc) and attempt == 0:
                            logger.warning("TikTok detail 500, retry batch size=%d", len(batch))
                            await asyncio.sleep(2)
                        else:
                            raise
                for raw_order in detail_data.get("orders") or detail_data.get("order_list", []):
                    if not isinstance(raw_order, dict):
                        continue
                    order = self._parse_order(raw_order)
                    yield order
                    fetched += 1

            next_token = search_data.get("next_page_token")
            if not next_token:
                break
            page_token = next_token

        logger.info(
            "TikTok iter_orders: shop=%s from=%d to=%d filter=%s total=%d",
            self.shop_id, from_ts, to_ts, time_field, fetched,
        )

    async def get_order_details(self, order_ids: list[str]) -> list[TikTokOrder]:
        result = []
        for i in range(0, len(order_ids), 50):
            batch = sorted(order_ids[i : i + 50])
            ids_str = ",".join(batch)
            data = await self._get(_ORDERS_DETAIL, extra_params={"ids": ids_str})
            for raw_order in data.get("orders") or data.get("order_list", []):
                if isinstance(raw_order, dict):
                    result.append(self._parse_order(raw_order))

        return result

    async def get_order_statement(self, order_id: str) -> dict:
        params = {"version": _STMT_TXN_VER}
        if self.shop_code:
            params["shop_id"] = self.shop_code
        return await self._get(f"/finance/{_STMT_TXN_VER}/orders/{order_id}/statement_transactions",
                               extra_params=params)

    def _parse_order(self, raw: dict) -> TikTokOrder:
        recipient  = raw.get("recipient_address") or {}
        line_items = raw.get("line_items") or []

        province = city = district = ""
        for d in (recipient.get("district_info") or []):
            level = d.get("address_level", "")
            name  = d.get("address_name", "")
            if level == "L1":
                province = name
            elif level == "L2":
                city = name
            elif level == "L3":
                district = name

        tracking_number = line_items[0].get("tracking_number", "") if line_items else ""

        # Cancellation info — defensive: TikTok API kadang pakai nama field beda
        cancel_reason = (
            raw.get("cancel_reason")
            or raw.get("cancellation_reason")
            or (raw.get("cancellation") or {}).get("reason")
            or ""
        )
        _initiator = (
            raw.get("cancellation_initiator")
            or raw.get("cancel_initiator")
            or (raw.get("cancellation") or {}).get("initiator")
            or raw.get("cancel_role")
            or ""
        )
        _INIT_MAP = {
            "BUYER":    "User",
            "SELLER":   "Seller",
            "PLATFORM": "System",
            "OPERATOR": "System",
            "SYSTEM":   "System",
        }
        cancel_by = _INIT_MAP.get(str(_initiator).upper(), str(_initiator) if _initiator else "")

        return TikTokOrder(
            order_id          = str(raw.get("id", "")),
            order_status      = raw.get("status", ""),
            create_time       = raw.get("create_time", 0),
            update_time       = raw.get("update_time", 0),
            buyer_username    = raw.get("user_id", ""),
            total_amount      = float(raw.get("payment", {}).get("total_amount", 0) or 0),
            payment_method    = raw.get("payment_method_name", ""),
            fulfillment_type  = raw.get("fulfillment_type", ""),
            shipping_provider = raw.get("shipping_provider", ""),
            tracking_number   = tracking_number,
            cancel_reason     = str(cancel_reason or "").strip(),
            cancel_by         = cancel_by,
            recipient_name    = recipient.get("name", ""),
            recipient_phone   = recipient.get("phone_number", ""),
            province          = province,
            city              = city,
            district          = district,
            zipcode           = recipient.get("postal_code", ""),
            detail_address    = (
                recipient.get("full_address", "")
                or recipient.get("address_line1", "")
            ),
            sku_list          = line_items,
            raw               = raw,
        )

    async def iter_settlements(
        self,
        periode: str,
    ) -> AsyncGenerator[TikTokSettlement, None]:
        year, month = map(int, periode.split("-"))
        from calendar import monthrange
        _, last_day = monthrange(year, month)
        from_ts = int(datetime(year, month, 1, 0, 0, 0, tzinfo=timezone.utc).timestamp())
        to_ts   = int(datetime(year, month, last_day, 23, 59, 59, tzinfo=timezone.utc).timestamp())

        # Settlement & retur sebuah order sering cair di statement bulan berikutnya
        # (mis. order akhir Maret baru settle/diretur di April). Maka scan statement
        # diperluas dari awal bulan X sampai ~75 hari ke depan (dibatasi "now"),
        # agar fee/retur order bulan X yang telat cair tetap tertangkap.
        # GMV ads TIDAK ikut diperluas — tetap diatribusikan ke bulan statement-nya
        # (gating di Step 2) supaya tidak salah bulan.
        now_ts     = int(datetime.now(timezone.utc).timestamp())
        scan_to_ts = max(to_ts, min(now_ts, from_ts + 75 * 86400))

        statement_list: list[tuple[str, int]] = []
        page_token: str | None = None

        while True:
            params: dict[str, Any] = {
                "statement_time_ge": from_ts,
                "statement_time_lt": scan_to_ts + 1,
                "sort_field":        "statement_time",
                "sort_order":        "DESC",
                "page_size":         100,
                "access_token":      self.access_token,
                "version":           API_VERSION,
            }
            if self.shop_code:
                params["shop_id"] = self.shop_code
            if page_token:
                params["page_token"] = page_token

            data = await self._get(_STATEMENTS, extra_params=params)
            stmts = data.get("statements", [])
            for s in stmts:
                pay_time = int(s.get("payment_time") or s.get("statement_time") or 0)
                statement_list.append((str(s["id"]), pay_time))

            next_token = data.get("next_page_token")
            if not next_token or not stmts:
                break
            page_token = next_token

        logger.info(
            "TikTok statements: shop=%s periode=%s count=%d",
            self.shop_id, periode, len(statement_list),
        )

        from collections import Counter
        _type_counts: Counter = Counter()
        self.ads_records = []
        self.return_records = []

        fetched = 0
        for stmt_id, pay_time in statement_list:
            txn_path = f"/finance/{_STMT_TXN_VER}/statements/{stmt_id}/statement_transactions"
            page_token = None
            _stmt_bulan = (
                datetime.fromtimestamp(pay_time, tz=timezone.utc).strftime("%Y-%m")
                if pay_time else periode
            )

            while True:
                params = {
                    "sort_field":   "order_create_time",
                    "page_size":    100,
                    "access_token": self.access_token,
                    "version":      _STMT_TXN_VER,
                }
                if self.shop_code:
                    params["shop_id"] = self.shop_code
                if page_token:
                    params["page_token"] = page_token

                data = await self._get(txn_path, extra_params=params)
                txns = data.get("transactions", [])

                for txn in txns:
                    _ttype = str(txn.get("type") or "")
                    _type_counts[_ttype] += 1

                    # Biaya iklan GMV: settlement_amount negatif (= adjustment_amount).
                    # Hanya hitung GMV dari statement bulan X (periode) agar GMV
                    # bulan berikutnya yang ikut ter-scan tidak salah atribusi.
                    if _ttype == "GMV_PAYMENT_FOR_TIKTOK_ADS":
                        if _stmt_bulan == periode:
                            self.ads_records.append({
                                "order_id": str(txn.get("adjustment_id") or txn.get("id") or ""),
                                "amount":   float(txn.get("settlement_amount") or txn.get("adjustment_amount") or 0),
                            })
                        continue

                    if _ttype != "ORDER":
                        # LOGISTICS_REIMBURSEMENT dll — diabaikan (konsisten dgn flow manual)
                        continue

                    _settle  = float(txn.get("settlement_amount") or 0)
                    _revenue = float(txn.get("revenue_amount") or 0)
                    _fee     = float(txn.get("fee_tax_amount") or 0)
                    if _settle < 0:
                        self.return_records.append({
                            "order_id": str(txn.get("order_id") or ""),
                            "tipe_retur": "full_return",
                            "refund_subtotal": _revenue,
                            "fees_tetap": _fee,
                            "settlement_retur": _settle,
                            "kerugian_komisi": abs(_fee),
                            "kerugian_total": abs(_settle),
                        })
                    elif _revenue < 0 and _settle == 0:
                        self.return_records.append({
                            "order_id": str(txn.get("order_id") or ""),
                            "tipe_retur": "partial_return",
                            "refund_subtotal": _revenue,
                            "fees_tetap": _fee,
                            "settlement_retur": _settle,
                            "kerugian_komisi": 0.0,
                            "kerugian_total": abs(_revenue),
                        })

                    fee = (txn.get("fee_tax_breakdown") or {}).get("fee", {})

                    def _f(k: str) -> float:
                        return float(fee.get(k) or 0)

                    platform_commission = (
                        _f("platform_commission_amount")
                        + _f("bonus_cashback_service_fee_amount")
                        + _f("pre_order_service_fee_amount")
                        + _f("sfp_service_fee_amount")
                        + _f("voucher_xtra_service_fee_amount")
                        + _f("dynamic_commission_amount")
                    )
                    affiliate_commission = (
                        _f("affiliate_commission_amount")
                        + _f("affiliate_ads_commission_amount")
                    )

                    supp = txn.get("supplementary_component") or {}
                    platform_discount = float(supp.get("platform_discount_amount") or 0)

                    yield TikTokSettlement(
                        settlement_id       = str(txn.get("id", "")),
                        order_id            = str(txn.get("order_id", "")),
                        settlement_time     = pay_time,
                        settlement_amount   = float(txn.get("settlement_amount") or 0),
                        total_fees          = float(txn.get("fee_tax_amount") or 0),
                        platform_commission = platform_commission,
                        affiliate_commission= affiliate_commission,
                        platform_discount   = platform_discount,
                        rincian             = dari_tiktok(txn),
                    )
                    fetched += 1

                next_token = data.get("next_page_token")
                if not next_token or not txns:
                    break
                page_token = next_token

        logger.info(
            "TikTok iter_settlements: shop=%s periode=%s total=%d types=%s ads=%d returns=%d",
            self.shop_id, periode, fetched, dict(_type_counts),
            len(self.ads_records), len(self.return_records),
        )

    async def iter_promotions(
        self,
        promo_types: list[str] | None = None,
    ) -> AsyncGenerator[TikTokPromotion, None]:
        statuses = ["ONGOING", "UPCOMING"]
        path = "/promotion/202309/activities/search"

        self.promo_diag = {
            "endpoint": path,
            "statuses_queried": statuses,
            "sample_response": None,
            "sample_item": None,
            "total_seen": 0,
        }
        seen_ids: set[str] = set()

        for status in statuses:
            page_token: str | None = None
            while True:
                # Endpoint promotion ini menolak page_size dari query string
                # ("expected type:int32"); harus di body sebagai int.
                body: dict[str, Any] = {
                    "status":    status,
                    "page_size": 50,
                }
                if promo_types:
                    body["promotion_type"] = promo_types
                if page_token:
                    body["page_token"] = page_token

                try:
                    data = await self._post(path, payload=body)
                except ValueError as e:
                    logger.warning(
                        "TikTok activities search [%s] gagal: %s", status, e
                    )
                    self.promo_diag.setdefault("errors", []).append(
                        {"status_query": status, "error": str(e)[:400]}
                    )
                    break

                if self.promo_diag["sample_response"] is None:
                    self.promo_diag["sample_response"] = {
                        "status_query": status,
                        "keys": list(data.keys()),
                        "total_count": data.get("total_count"),
                    }

                items = (
                    data.get("activities")
                    or data.get("activity_list")
                    or data.get("promotions")
                    or data.get("promotion_list")
                    or []
                )

                for item in items:
                    if not isinstance(item, dict):
                        continue
                    if self.promo_diag["sample_item"] is None:
                        self.promo_diag["sample_item"] = item
                    promo = self._parse_promotion(item)
                    if promo.external_id and promo.external_id in seen_ids:
                        continue
                    if promo.external_id:
                        seen_ids.add(promo.external_id)
                    self.promo_diag["total_seen"] += 1
                    yield promo

                next_token = data.get("next_page_token")
                if not next_token or not items:
                    break
                page_token = next_token

        logger.info(
            "TikTok iter_promotions: shop=%s total=%d sample_keys=%s",
            self.shop_id,
            self.promo_diag["total_seen"],
            list((self.promo_diag.get("sample_item") or {}).keys())[:20],
        )

    async def iter_vouchers(self) -> AsyncGenerator[TikTokPromotion, None]:
        # Versi 202406 TERVERIFIKASI jalan (6 Okt 2026): balas 25 kupon
        # ONGOING, termasuk voucher yang dibuat TikTok sendiri (SmartAuto_*).
        # Eksperimen 2026-06-01 hanya menguji 202309/310/312/405/407/410/501
        # yang semuanya balas "Invalid API version", lalu pencarian dihentikan —
        # jadi voucher tidak pernah tersinkron sama sekali selama empat bulan.
        # 202309 dipertahankan sebagai cadangan kalau 202406 ditarik.
        candidate_paths = [
            "/promotion/202406/coupons/search",
            "/promotion/202309/coupons/search",
        ]
        self.voucher_diag: dict[str, Any] = {
            "endpoints_tried": [],
            "endpoint_used": None,
            "sample_response_keys": None,
            "sample_item": None,
            "total_seen": 0,
            "errors": [],
            "terpotong": [],
        }
        seen_ids: set[str] = set()

        for path in candidate_paths:
            self.voucher_diag["endpoints_tried"].append(path)
            # 202406 hanya mengenal NOT_START / ONGOING / EXPIRED / DEACTIVATED —
            # "UPCOMING" ditolak (code 98001004), jadi voucher yang belum mulai
            # tidak pernah tersinkron.
            statuses = ["ONGOING", "NOT_START"] if "202406" in path else ["ONGOING", "UPCOMING"]
            endpoint_worked = False

            for status in statuses:
                page_token: str | None = None
                dibaca_status = 0
                while True:
                    # 202406 menolak `status` berupa string (code 36009004) —
                    # harus list. Tanpa filter, halaman pertama didominasi kupon
                    # DEACTIVATED sehingga yang ONGOING tampak jauh lebih sedikit
                    # daripada yang sebenarnya (15 terbaca vs 25 nyata).
                    body: dict[str, Any] = {
                        "status": [status] if "202406" in path else status,
                        "page_size": 50,
                    }
                    if page_token:
                        body["page_token"] = page_token

                    try:
                        data = await self._post(path, payload=body)
                    except ValueError as e:
                        msg = str(e)[:300]
                        self.voucher_diag["errors"].append(
                            {"path": path, "status_query": status, "error": msg}
                        )
                        if "HTTP 404" in msg or "not found" in msg.lower() or "invalid" in msg.lower():
                            break
                        break

                    endpoint_worked = True
                    if self.voucher_diag["sample_response_keys"] is None:
                        self.voucher_diag["sample_response_keys"] = list(data.keys())

                    items = (
                        data.get("coupons")
                        or data.get("coupon_list")
                        or data.get("vouchers")
                        or data.get("voucher_list")
                        or data.get("activities")
                        or []
                    )

                    baru_di_halaman_ini = False
                    dibaca_status += len(items)
                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        if self.voucher_diag["sample_item"] is None:
                            self.voucher_diag["sample_item"] = item
                        promo = self._parse_promotion(item)
                        if not promo.promotion_type:
                            promo.promotion_type = "VOUCHER"
                        if promo.external_id and promo.external_id in seen_ids:
                            continue
                        if promo.external_id:
                            seen_ids.add(promo.external_id)
                            baru_di_halaman_ini = True
                        self.voucher_diag["total_seen"] += 1
                        yield promo

                    # /promotion/202406/coupons/search MENGABAIKAN page_token:
                    # tiap permintaan balas halaman yang sama berikut
                    # next_page_token yang sama, jadi loop ini tak pernah
                    # berhenti sendiri (terbukti 6 Okt 2026 — sync menggantung).
                    # Dedup `seen_ids` TIDAK menolong: ia menahan yield, bukan
                    # menghentikan perulangan. Berhenti saat token tak bergerak
                    # atau halaman ini tak membawa id baru.
                    next_token = data.get("next_page_token")
                    if (not next_token or not items or next_token == page_token
                            or not baru_di_halaman_ini):
                        break
                    page_token = next_token

                # Satu halaman penuh = daftar bisa terpotong (page_token diabaikan
                # endpoint 202406) → pemanggil tak boleh menyimpulkan "yang tak
                # terbaca sudah mati".
                if dibaca_status >= 50:
                    self.voucher_diag["terpotong"].append(status)

            if endpoint_worked:
                self.voucher_diag["endpoint_used"] = path
                break

        logger.info(
            "TikTok iter_vouchers: shop=%s endpoint=%s total=%d tried=%d errors=%d",
            self.shop_id,
            self.voucher_diag["endpoint_used"] or "none",
            self.voucher_diag["total_seen"],
            len(self.voucher_diag["endpoints_tried"]),
            len(self.voucher_diag["errors"]),
        )

    async def iter_campaigns(self) -> AsyncGenerator[TikTokPromotion, None]:
        # Hasil eksperimen sebelumnya: SEMUA path /promotion/.../campaigns dan
        # /marketing/.../campaigns return HTTP 404 "Invalid path". Marketplace
        # Campaigns kemungkinan TIDAK exposed via TikTok Shop Open API —
        # konsep platform-level (TikTok host 6.6 Sale dll, seller "join" via
        # Seller Center UI tanpa programmatic access).
        #
        # Tetap coba beberapa kandidat sebagai best-effort; kalau semua 404,
        # iterator return empty tanpa error.
        candidate_paths = [
            "/promotion/202309/campaigns/search",
            "/event/202309/campaigns/search",
            "/marketing/202309/campaigns/search",
        ]
        self.campaign_diag: dict[str, Any] = {
            "endpoints_tried": [],
            "endpoint_used": None,
            "sample_response_keys": None,
            "sample_item": None,
            "total_seen": 0,
            "errors": [],
        }
        seen_ids: set[str] = set()

        for path in candidate_paths:
            self.campaign_diag["endpoints_tried"].append(path)
            statuses = ["ONGOING", "UPCOMING"]
            endpoint_worked = False

            for status in statuses:
                page_token: str | None = None
                while True:
                    body: dict[str, Any] = {"status": status, "page_size": 50}
                    if page_token:
                        body["page_token"] = page_token

                    try:
                        data = await self._post(path, payload=body)
                    except ValueError as e:
                        msg = str(e)[:300]
                        self.campaign_diag["errors"].append(
                            {"path": path, "status_query": status, "error": msg}
                        )
                        if "HTTP 404" in msg or "not found" in msg.lower() or "invalid" in msg.lower():
                            break
                        break

                    endpoint_worked = True
                    if self.campaign_diag["sample_response_keys"] is None:
                        self.campaign_diag["sample_response_keys"] = list(data.keys())

                    items = (
                        data.get("campaigns")
                        or data.get("campaign_list")
                        or data.get("activities")
                        or data.get("activity_list")
                        or []
                    )

                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        if self.campaign_diag["sample_item"] is None:
                            self.campaign_diag["sample_item"] = item
                        promo = self._parse_promotion(item)
                        if not promo.promotion_type:
                            promo.promotion_type = "CAMPAIGN"
                        if promo.external_id and promo.external_id in seen_ids:
                            continue
                        if promo.external_id:
                            seen_ids.add(promo.external_id)
                        self.campaign_diag["total_seen"] += 1
                        yield promo

                    next_token = data.get("next_page_token")
                    if not next_token or not items:
                        break
                    page_token = next_token

            if endpoint_worked:
                self.campaign_diag["endpoint_used"] = path
                break

        logger.info(
            "TikTok iter_campaigns: shop=%s endpoint=%s total=%d tried=%d errors=%d",
            self.shop_id,
            self.campaign_diag["endpoint_used"] or "none",
            self.campaign_diag["total_seen"],
            len(self.campaign_diag["endpoints_tried"]),
            len(self.campaign_diag["errors"]),
        )

    async def iter_promotion_products(
        self,
        activity_id: str,
    ) -> AsyncGenerator[dict, None]:
        # Eksperimen 2026-06-01 confirm: GET /activities/{id} return detail
        # dengan embedded products. Saat ini cuma satu kandidat (path lain
        # tidak perlu coba karena ini sudah work).
        candidate_specs = [
            (f"/promotion/202309/activities/{activity_id}", "GET"),
        ]
        self.product_diag = {
            "activity_id": activity_id,
            "endpoints_tried": [],
            "endpoint_used": None,
            "sample_item": None,
            "total_seen": 0,
            "errors": [],
        }

        for path, method in candidate_specs:
            self.product_diag["endpoints_tried"].append(f"{method} {path}")
            try:
                if method == "GET":
                    data = await self._get(path)
                elif method == "POST":
                    data = await self._post(path, payload={"activity_id": activity_id, "page_size": 100})
                elif method == "PUT":
                    # _post pakai HTTP POST — emulate PUT via raw client.
                    # Sign + auth header tetap pakai _build_params utk konsistensi.
                    import json as _json
                    body_str = _json.dumps({"activity_id": activity_id, "page_size": 100}, separators=(",", ":"))
                    params = self._build_params(path, None)
                    params["_path"] = path
                    params["sign"] = _sign(params, self.app_secret, body_str)
                    params.pop("_path", None)
                    resp = await self._http.put(path, params=params, content=body_str)
                    body = resp.json() if resp.status_code < 500 else {}
                    if not resp.is_success:
                        raise ValueError(f"TikTok API HTTP {resp.status_code} [{path}]: {resp.text[:300]}")
                    if body.get("code") != 0:
                        raise ValueError(f"TikTok API error [{path}]: code={body.get('code')} message={body.get('message')}")
                    data = body.get("data") or {}
                else:
                    continue
            except ValueError as e:
                msg = str(e)[:300]
                self.product_diag["errors"].append({"path": f"{method} {path}", "error": msg})
                continue

            self.product_diag["endpoint_used"] = f"{method} {path}"
            items = (
                data.get("products")
                or data.get("product_list")
                or data.get("items")
                or []
            )
            for item in items:
                if not isinstance(item, dict):
                    continue
                if self.product_diag["sample_item"] is None:
                    self.product_diag["sample_item"] = item
                self.product_diag["total_seen"] += 1
                yield item
            break

        logger.info(
            "TikTok iter_promotion_products: activity=%s endpoint=%s total=%d errors=%d",
            activity_id,
            self.product_diag["endpoint_used"] or "none",
            self.product_diag["total_seen"],
            len(self.product_diag["errors"]),
        )

    async def get_coupon(self, coupon_id: str) -> dict:
        """Detail satu kupon — satu-satunya tempat `product_ids` muncul.

        Pencarian kupon TIDAK menyertakan daftar produknya, jadi tanpa panggilan
        ini tidak ada cara tahu voucher mana memotong harga produk mana.
        """
        data = await self._get(f"/promotion/202406/coupons/{coupon_id}")
        return data.get("coupon") or data

    def _parse_promotion(self, raw: dict) -> TikTokPromotion:
        external_id = str(
            raw.get("activity_id")
            or raw.get("promotion_id")
            or raw.get("id")
            or raw.get("coupon_id")
            or ""
        )
        title = str(
            raw.get("title")
            or raw.get("activity_name")
            or raw.get("name")
            or raw.get("promotion_name")
            or ""
        )
        promotion_type = str(
            raw.get("promotion_type")
            or raw.get("activity_type")
            or raw.get("type")
            or ""
        )
        status = str(raw.get("status") or raw.get("activity_status") or "")

        def _ts(*keys: str) -> int:
            for k in keys:
                v = raw.get(k)
                if v:
                    try:
                        return int(v)
                    except (TypeError, ValueError):
                        continue
            return 0

        begin_time = _ts("begin_time", "start_time", "valid_from")
        end_time   = _ts("end_time", "expire_time", "valid_to")

        # Kupon (/promotion/202406/coupons) menyarangkan periodenya di
        # `claim_duration`, bukan di root seperti activity. Tanpa ini setiap
        # voucher kehilangan periode lalu dibuang `_promo_to_dict` — endpoint
        # yang benar pun tidak menolong.
        klaim = raw.get("claim_duration")
        if isinstance(klaim, dict):
            begin_time = begin_time or int(klaim.get("start_time") or 0)
            end_time   = end_time   or int(klaim.get("end_time") or 0)

        discount_pct: float | None = None
        discount_amount: float | None = None

        for k in ("discount_percentage", "discount_pct", "percentage_off"):
            if raw.get(k) is not None:
                try:
                    discount_pct = float(raw[k])
                    break
                except (TypeError, ValueError):
                    pass

        for k in ("discount_amount", "amount_off", "fixed_amount"):
            if raw.get(k) is not None:
                try:
                    discount_amount = float(raw[k])
                    break
                except (TypeError, ValueError):
                    pass

        # Kupon: {"discount": {"type": "AMOUNT_OFF",
        #                      "reduction_amount": {"amount": "70466"}}}
        # atau {"type": "PERCENTAGE_OFF", "percentage": 20}.
        disc = raw.get("discount")
        if isinstance(disc, dict):
            if discount_amount is None:
                try:
                    discount_amount = float(
                        (disc.get("reduction_amount") or {}).get("amount"))
                except (TypeError, ValueError):
                    pass
            if discount_pct is None:
                try:
                    discount_pct = float(disc.get("percentage"))
                except (TypeError, ValueError):
                    pass

        min_spend = None
        for k in ("min_spend", "threshold_amount", "min_purchase"):
            if raw.get(k) is not None:
                try:
                    min_spend = float(raw[k])
                    break
                except (TypeError, ValueError):
                    pass

        amb = raw.get("threshold")
        if min_spend is None and isinstance(amb, dict):
            try:
                min_spend = float((amb.get("min_spend") or {}).get("amount"))
            except (TypeError, ValueError):
                pass

        quota = None
        batas = raw.get("usage_limits")
        if isinstance(batas, dict):
            try:
                quota = int(batas.get("redemption_limit"))
            except (TypeError, ValueError):
                pass
        for k in ("total_quota", "claim_limit", "quota"):
            if quota is not None:
                break
            if raw.get(k) is not None:
                try:
                    quota = int(raw[k])
                    break
                except (TypeError, ValueError):
                    pass

        return TikTokPromotion(
            external_id     = external_id,
            title           = title,
            promotion_type  = promotion_type,
            status          = status,
            begin_time      = begin_time,
            end_time        = end_time,
            discount_pct    = discount_pct,
            discount_amount = discount_amount,
            min_spend       = min_spend,
            quota           = quota,
            raw             = raw,
        )

    async def fetch_all_orders(
        self, from_ts: int, to_ts: int, order_status: str | None = None
    ) -> list[TikTokOrder]:
        return [o async for o in self.iter_orders(from_ts, to_ts, order_status)]
