from __future__ import annotations

import asyncio

import hashlib
import hmac
import time
from datetime import datetime, timezone
from typing import Any, AsyncGenerator

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings
from models.models import OAuthToken

logger = get_logger(__name__)

ORDER_PAGE_SIZE  = 100
_REQUEST_DELAY_S = 0.2


def _sign(app_secret: str, api_path: str, params: dict[str, str]) -> str:
    """Signing resmi Lazada: HMAC-SHA256 hex UPPERCASE.
    base = api_path + concat(key+value) utk semua param (kecuali `sign`),
    key di-sort ascending. Value harus string."""
    ordered = "".join(f"{k}{params[k]}" for k in sorted(params) if k != "sign")
    base = f"{api_path}{ordered}"
    return hmac.new(
        app_secret.encode("utf-8"), base.encode("utf-8"), hashlib.sha256
    ).hexdigest().upper()


class LazadaClient:
    def __init__(self, access_token: str | None = None, shop_id: str | None = None):
        self.access_token = access_token
        self.shop_id = shop_id
        self.app_key = settings.LAZADA_APP_KEY
        self.app_secret = settings.LAZADA_APP_SECRET
        self.base = settings.LAZADA_API_BASE.rstrip("/")
        self._http = httpx.AsyncClient(base_url=self.base, timeout=30)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self._http.aclose()

    def _system_params(self, with_token: bool) -> dict[str, str]:
        p = {
            "app_key":     self.app_key,
            "timestamp":   str(int(time.time() * 1000)),
            "sign_method": "sha256",
        }
        if with_token and self.access_token:
            p["access_token"] = self.access_token
        return p

    async def _request(
        self, api_path: str, biz_params: dict[str, Any] | None = None,
        method: str = "GET", with_token: bool = True,
    ) -> dict:
        # ApiCallLimit = permintaan DITOLAK sebelum diproses ("ban will last
        # 1 seconds"), jadi mengulang aman juga untuk penulisan. Tanpa ini,
        # panggilan berurutan (baca → tulis → baca ulang) gagal di tengah.
        for percobaan in range(4):
            params = self._system_params(with_token)
            for k, v in (biz_params or {}).items():
                if v is not None:
                    params[k] = str(v)
            params["sign"] = _sign(self.app_secret, api_path, params)

            if method == "GET":
                resp = await self._http.get(api_path, params=params)
            else:
                resp = await self._http.post(api_path, data=params)

            data = resp.json() if resp.content else {}
            if str(data.get("code", "")) != "ApiCallLimit" or percobaan == 3:
                break
            await asyncio.sleep(1.5 * (percobaan + 1))
        # Lazada: code "0" = sukses; selain itu error (code + message).
        code = str(data.get("code", ""))
        if code not in ("0", ""):
            raise ValueError(
                f"Lazada API error [{api_path}]: code={code} "
                f"message={data.get('message')} detail={data.get('detail')}"
            )
        return data

    @classmethod
    async def exchange_code(cls, code: str) -> dict:
        c = cls()
        try:
            return await c._request(
                "/auth/token/create", {"code": code},
                method="GET", with_token=False,
            )
        finally:
            await c._http.aclose()

    @classmethod
    async def refresh(cls, refresh_token: str) -> dict:
        c = cls()
        try:
            return await c._request(
                "/auth/token/refresh", {"refresh_token": refresh_token},
                method="GET", with_token=False,
            )
        finally:
            await c._http.aclose()

    @classmethod
    async def from_db(cls, db: AsyncSession, shop_id: str) -> "LazadaClient":
        now = datetime.now(timezone.utc)
        row = (await db.execute(
            select(OAuthToken).where(
                OAuthToken.marketplace == "lazada",
                OAuthToken.shop_id == shop_id,
                OAuthToken.is_active == True,  # noqa: E712
            )
        )).scalar_one_or_none()
        if not row:
            raise ValueError(f"Tidak ada token aktif untuk Lazada shop_id={shop_id}")
        if row.expires_at and row.expires_at < now:
            raise ValueError(f"Token Lazada shop {shop_id} sudah expired, refresh dulu.")
        return cls(access_token=row.access_token, shop_id=shop_id)

    async def iter_orders(
        self, created_after: datetime, status: str | None = None,
    ) -> AsyncGenerator[dict, None]:
        """
        GET /orders/get (pagination offset/limit) → list order.
        Lalu /order/items/get per order utk item + harga.
        # TODO(verify): nama field response (orders, count, order_items) +
        # format created_after (ISO8601 dgn timezone).
        """
        offset = 0
        while True:
            data = await self._request("/orders/get", {
                "created_after": created_after.isoformat(),
                "status":        status,
                "offset":        offset,
                "limit":         ORDER_PAGE_SIZE,
                "sort_direction": "DESC",
            })
            orders = (data.get("data") or {}).get("orders") or []
            if not orders:
                break
            for o in orders:
                yield o
            if len(orders) < ORDER_PAGE_SIZE:
                break
            offset += ORDER_PAGE_SIZE

    async def get_order_items(self, order_id: str) -> list[dict]:
        data = await self._request("/order/items/get", {"order_id": order_id})
        return (data.get("data") or [])

    async def iter_finance(
        self, start_time: datetime, end_time: datetime,
    ) -> AsyncGenerator[dict, None]:
        """
        GET /finance/transaction/details/get — rincian transaksi (komisi,
        payment fee, ongkir, dll) utk rekonsiliasi settlement.
        # TODO(verify): path resmi + field. Mapping fee → platform_commission /
        # total_fees ditentukan setelah lihat 1 sample nyata.
        """
        offset = 0
        while True:
            data = await self._request("/finance/transaction/details/get", {
                "start_time": start_time.strftime("%Y-%m-%d"),
                "end_time":   end_time.strftime("%Y-%m-%d"),
                "offset":     offset,
                "limit":      ORDER_PAGE_SIZE,
            })
            rows = (data.get("data") or [])
            if not rows:
                break
            for r in rows:
                yield r
            if len(rows) < ORDER_PAGE_SIZE:
                break
            offset += ORDER_PAGE_SIZE

    async def update_price_quantity(self, items: list[dict]) -> dict:
        import xml.sax.saxutils as sx
        skus = []
        for it in items:
            # API baru wajib SkuId (SellerSku deprecated)
            parts = [f"<SkuId>{sx.escape(str(it['sku_id']))}</SkuId>"]
            if it.get("price") is not None:
                parts.append(f"<Price>{it['price']}</Price>")
            if it.get("sale_price") is not None:
                parts.append(f"<SalePrice>{it['sale_price']}</SalePrice>")
                # SalePrice butuh window; default today → +1thn kalau tak diisi
                if it.get("sale_start"):
                    parts.append(f"<SaleStartDate>{it['sale_start']}</SaleStartDate>")
                if it.get("sale_end"):
                    parts.append(f"<SaleEndDate>{it['sale_end']}</SaleEndDate>")
            if it.get("quantity") is not None:
                parts.append(f"<Quantity>{it['quantity']}</Quantity>")
            skus.append("<Sku>" + "".join(parts) + "</Sku>")
        payload = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<Request><Product><Skus>{"".join(skus)}</Skus></Product></Request>'
        )
        return await self._request(
            "/product/price_quantity/update", {"payload": payload}, method="POST"
        )

    async def iter_products(self, filter_: str | None = None) -> AsyncGenerator[dict, None]:
        """GET /products/get — katalog produk (stok, harga, status) utk snapshot.

        Tanpa filter Lazada memakai "all", yang TIDAK memuat produk Suspended
        (filter "rejected").
        """
        offset = 0
        while True:
            data = await self._request("/products/get", {
                "offset": offset, "limit": 50, "filter": filter_,
            })
            products = (data.get("data") or {}).get("products") or []
            if not products:
                break
            for p in products:
                yield p
            if len(products) < 50:
                break
            offset += 50

    async def _iter_halaman(self, path: str, params: dict[str, Any]) -> AsyncGenerator[dict, None]:
        halaman, ukuran = 1, 50
        while True:
            data = await self._request(path, {**params, "cur_page": halaman, "page_size": ukuran})
            isi = data.get("data") or {}
            rows = isi.get("data_list") or isi.get("dataList") or []
            for r in rows:
                yield r
            total = int(isi.get("total") or 0)
            if len(rows) < ukuran or (total and halaman * ukuran >= total) or halaman >= 20:
                break
            halaman += 1

    def iter_vouchers(self, voucher_type: str, status: str | None = None) -> AsyncGenerator[dict, None]:
        return self._iter_halaman("/promotion/vouchers/get", {"voucher_type": voucher_type, "status": status})

    def iter_flexicombo(self) -> AsyncGenerator[dict, None]:
        return self._iter_halaman("/promotion/flexicombo/list", {})
