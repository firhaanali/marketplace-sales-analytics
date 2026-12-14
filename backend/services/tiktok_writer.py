from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import CleanSales, MasterHPPHistory, User, Promotion, TikTokStockSnapshot
from services.tiktok_client import TikTokClient
from services.write_token import sign_action_token, verify_action_token
from services.write_rate_limit import check_and_consume_rate_limit
from services.audit_service import log_action
from services.telegram_notify import notify_write_execute

logger = get_logger(__name__)

MAX_BATCH_SIZE = 10

PRICE_GUARD_MIN_VS_HPP_PCT = 50      # new_price >= HPP * 50% (cegah jual rugi parah)
PRICE_GUARD_MAX_VS_CURRENT_PCT = 500  # new_price <= current * 5x (cegah typo)


ACTION_PRICE_UPDATE       = "tiktok.product.price_update"
ACTION_PROMO_CREATE       = "tiktok.promotion.create"
ACTION_PROMO_UPDATE_PRICE = "tiktok.promotion.update_price"

MAX_PROMO_PRICE_BATCH = 50

PROMO_MIN_DISCOUNT_PCT = 5    # < 5% not worth creating activity
PROMO_MAX_DISCOUNT_PCT = 80   # > 80% almost always typo
PROMO_MAX_SKUS_PER_ACTIVITY = 50
PROMO_MIN_DURATION_HOURS = 1
PROMO_MAX_DURATION_DAYS = 90


@dataclass
class SKUPriceChange:
    seller_sku:        str
    new_price:         float
    tiktok_product_id: str | None = None
    tiktok_sku_id:     str | None = None
    current_price:     float | None = None
    hpp:               float | None = None
    issues:            list[str] | None = None


@dataclass
class PreviewResult:
    action:              str
    items:               list[dict]
    confirmation_token:  str
    valid_until_seconds: int
    warnings:            list[str]
    errors:              list[str]
    meta:                dict | None = None


async def expand_skus_to_products(db: AsyncSession, seller_skus: list[str]) -> list[str]:
    if not seller_skus:
        return seller_skus
    pid_rows = (await db.execute(
        select(TikTokStockSnapshot.tiktok_product_id).where(
            TikTokStockSnapshot.seller_sku.in_(seller_skus),
            TikTokStockSnapshot.tiktok_product_id.isnot(None),
        )
    )).all()
    pids = {r.tiktok_product_id for r in pid_rows if r.tiktok_product_id}
    if not pids:
        return seller_skus
    var_rows = (await db.execute(
        select(TikTokStockSnapshot.seller_sku).where(
            TikTokStockSnapshot.tiktok_product_id.in_(pids),
            TikTokStockSnapshot.tiktok_sku_id.isnot(None),
            TikTokStockSnapshot.status == "ACTIVATE",
        )
    )).all()
    expanded = {r.seller_sku for r in var_rows if r.seller_sku}
    expanded.update(seller_skus)
    return sorted(expanded)


class TikTokWriter:
    def __init__(
        self,
        db: AsyncSession,
        user: User,
        client: TikTokClient,
        shop_id: str,
    ):
        self.db = db
        self.user = user
        self.client = client
        self.shop_id = shop_id

    async def _enrich_sku_changes(
        self,
        sku_changes: list[SKUPriceChange],
    ) -> list[SKUPriceChange]:
        seller_skus = [c.seller_sku for c in sku_changes]

        rows = (await self.db.execute(
            select(
                CleanSales.seller_sku,
                CleanSales.tiktok_sku_id,
                CleanSales.tiktok_product_id,
                CleanSales.net_sales,
                CleanSales.quantity,
            )
            .where(
                CleanSales.seller_sku.in_(seller_skus),
                CleanSales.marketplace == "tiktok",
                CleanSales.tiktok_sku_id.isnot(None),
            )
            .order_by(CleanSales.paid_time.desc().nullslast())
        )).all()

        by_sku: dict[str, dict] = {}
        for r in rows:
            if r.seller_sku in by_sku:
                continue
            unit_price = float(r.net_sales or 0) / max(1, r.quantity or 1)
            by_sku[r.seller_sku] = {
                "tiktok_sku_id":     r.tiktok_sku_id,
                "tiktok_product_id": r.tiktok_product_id,
                "current_price":     round(unit_price, 2),
            }

        hpp_rows = (await self.db.execute(
            select(
                MasterHPPHistory.seller_sku,
                MasterHPPHistory.hpp,
            )
            .where(MasterHPPHistory.seller_sku.in_(seller_skus))
            .order_by(
                MasterHPPHistory.seller_sku,
                MasterHPPHistory.berlaku_dari.desc(),
            )
        )).all()
        hpp_by_sku: dict[str, float] = {}
        for r in hpp_rows:
            if r.seller_sku not in hpp_by_sku:
                hpp_by_sku[r.seller_sku] = float(r.hpp or 0)

        for c in sku_changes:
            info = by_sku.get(c.seller_sku)
            issues: list[str] = []
            if not info:
                issues.append("SKU tidak ada di clean_sales dengan tiktok_sku_id, perlu sync TikTok dulu")
            else:
                c.tiktok_sku_id     = info["tiktok_sku_id"]
                c.tiktok_product_id = info["tiktok_product_id"]
                c.current_price     = info["current_price"]
            c.hpp = hpp_by_sku.get(c.seller_sku)
            if c.hpp is None:
                issues.append("HPP belum di-set di Master Data")
            c.issues = issues

        return sku_changes

    def _validate_price_guards(
        self,
        sku_changes: list[SKUPriceChange],
    ) -> tuple[list[str], list[str]]:
        warnings: list[str] = []
        errors:   list[str] = []

        for c in sku_changes:
            label = f"{c.seller_sku}"

            if c.new_price <= 0:
                errors.append(f"{label}: new_price harus > 0")
                continue

            if c.tiktok_sku_id is None:
                errors.append(f"{label}: tiktok_sku_id tidak ditemukan")
                continue

            if c.hpp is not None and c.hpp > 0:
                min_allowed = c.hpp * PRICE_GUARD_MIN_VS_HPP_PCT / 100
                if c.new_price < min_allowed:
                    errors.append(
                        f"{label}: harga baru Rp {c.new_price:,.0f} < {PRICE_GUARD_MIN_VS_HPP_PCT}% HPP "
                        f"(min Rp {min_allowed:,.0f}), kemungkinan typo, refuse"
                    )
                    continue

            from services.shopee_promo import peringatan_harga
            w = peringatan_harga(label, c.new_price, c.hpp, "tiktok")
            if w:
                warnings.append(w)

            if c.current_price and c.current_price > 0:
                max_allowed = c.current_price * PRICE_GUARD_MAX_VS_CURRENT_PCT / 100
                if c.new_price > max_allowed:
                    errors.append(
                        f"{label}: harga baru Rp {c.new_price:,.0f} > 5x harga saat ini "
                        f"(Rp {c.current_price:,.0f}), kemungkinan typo, refuse"
                    )
                    continue

                delta_pct = abs(c.new_price - c.current_price) / c.current_price * 100
                if delta_pct > 30:
                    warnings.append(
                        f"{label}: perubahan harga {delta_pct:.0f}% (Rp {c.current_price:,.0f} → Rp {c.new_price:,.0f}), pastikan benar"
                    )

        return warnings, errors

    async def preview_price_update(
        self,
        sku_changes: list[SKUPriceChange],
    ) -> PreviewResult:
        if not sku_changes:
            return PreviewResult(
                action=ACTION_PRICE_UPDATE,
                items=[],
                confirmation_token="",
                valid_until_seconds=0,
                warnings=[],
                errors=["sku_changes kosong"],
            )

        if len(sku_changes) > MAX_BATCH_SIZE:
            return PreviewResult(
                action=ACTION_PRICE_UPDATE,
                items=[],
                confirmation_token="",
                valid_until_seconds=0,
                warnings=[],
                errors=[f"Batch size {len(sku_changes)} > max {MAX_BATCH_SIZE}. Split jadi batch kecil."],
            )

        sku_changes = await self._enrich_sku_changes(sku_changes)
        warnings, errors = self._validate_price_guards(sku_changes)

        items = []
        for c in sku_changes:
            items.append({
                "seller_sku":        c.seller_sku,
                "tiktok_sku_id":     c.tiktok_sku_id,
                "tiktok_product_id": c.tiktok_product_id,
                "current_price":     c.current_price,
                "new_price":         c.new_price,
                "delta_pct":         (round((c.new_price - c.current_price) / c.current_price * 100, 2)
                                      if c.current_price and c.current_price > 0 else None),
                "hpp":               c.hpp,
                "issues":            c.issues or [],
            })

        token = ""
        if not errors:
            token_params = {
                "changes": [
                    {
                        "seller_sku":        c.seller_sku,
                        "tiktok_product_id": c.tiktok_product_id,
                        "tiktok_sku_id":     c.tiktok_sku_id,
                        "new_price":         c.new_price,
                        "current_price":     c.current_price,
                    }
                    for c in sku_changes
                ],
            }
            token = sign_action_token(
                action=ACTION_PRICE_UPDATE,
                params=token_params,
                user_id=self.user.id,
                shop_id=self.shop_id,
            )

        return PreviewResult(
            action=ACTION_PRICE_UPDATE,
            items=items,
            confirmation_token=token,
            valid_until_seconds=5 * 60,
            warnings=warnings,
            errors=errors,
        )

    async def execute_price_update(
        self,
        confirmation_token: str,
        *,
        ip_address: str | None = None,
    ) -> dict:
        payload = verify_action_token(
            confirmation_token,
            expected_action=ACTION_PRICE_UPDATE,
            user_id=self.user.id,
            shop_id=self.shop_id,
        )
        changes = payload["params"]["changes"]

        check_and_consume_rate_limit(self.shop_id, "write_price")

        # Group by tiktok_product_id (TikTok API: update prices for SKUs within ONE product per call)
        by_product: dict[str, list[dict]] = {}
        for ch in changes:
            pid = ch["tiktok_product_id"]
            by_product.setdefault(pid, []).append(ch)

        results = []
        for product_id, sku_list in by_product.items():
            tiktok_payload = {
                "skus": [
                    {
                        "id":    s["tiktok_sku_id"],
                        "price": {"amount": str(int(round(s["new_price"]))), "currency": "IDR"},
                    }
                    for s in sku_list
                ],
            }
            path = f"/product/202309/products/{product_id}/prices/update"

            try:
                tiktok_resp = await self.client._post(path, payload=tiktok_payload)
                status = "ok"
                error_msg = None
            except Exception as e:
                tiktok_resp = {}
                status = "error"
                error_msg = str(e)[:500]
                logger.exception("TikTok price update gagal product=%s", product_id)

            results.append({
                "tiktok_product_id": product_id,
                "skus":               sku_list,
                "status":             status,
                "tiktok_response":    tiktok_resp,
                "error":              error_msg,
            })

            await log_action(
                self.db,
                user=self.user,
                action="TIKTOK_PRICE_UPDATE",
                resource_type="tiktok_product",
                resource_id=product_id,
                detail={
                    "shop_id":         self.shop_id,
                    "skus":            sku_list,
                    "tiktok_response": tiktok_resp,
                    "status":          status,
                    "error":           error_msg,
                },
                ip_address=ip_address,
            )

        await self.db.commit()

        ok_count = sum(1 for r in results if r["status"] == "ok")
        err_count = sum(1 for r in results if r["status"] == "error")
        total_skus = sum(len(r["skus"]) for r in results)
        summary = (
            f"{total_skus} SKU di {len(results)} product di-update\n"
            f"Sukses: {ok_count} · Error: {err_count}"
        )
        import asyncio as _asyncio
        _asyncio.create_task(notify_write_execute(
            action="TikTok Price Update",
            user=self.user.username,
            summary=summary,
            status="ok" if err_count == 0 else ("error" if ok_count == 0 else "partial"),
        ))

        return {
            "action":      ACTION_PRICE_UPDATE,
            "executed_at": datetime.now(timezone.utc).isoformat(),
            "results":     results,
        }

    async def _expand_to_products(self, seller_skus: list[str]) -> list[str]:
        return await expand_skus_to_products(self.db, seller_skus)

    async def preview_promo_create(
        self,
        *,
        nama: str,
        seller_skus: list[str],
        discount_pct: float,
        begin_time: int,
        end_time: int,
        whole_product: bool = True,
    ) -> PreviewResult:
        errors: list[str] = []
        warnings: list[str] = []

        if whole_product and seller_skus:
            seller_skus = await self._expand_to_products(seller_skus)

        if not nama or len(nama.strip()) < 3:
            errors.append("nama promo minimal 3 karakter")
        if not seller_skus:
            errors.append("seller_skus kosong")
        if len(seller_skus) > PROMO_MAX_SKUS_PER_ACTIVITY:
            errors.append(f"max {PROMO_MAX_SKUS_PER_ACTIVITY} SKU per activity (input: {len(seller_skus)})")

        if discount_pct < PROMO_MIN_DISCOUNT_PCT:
            errors.append(f"discount min {PROMO_MIN_DISCOUNT_PCT}% (input: {discount_pct}%)")
        if discount_pct > PROMO_MAX_DISCOUNT_PCT:
            errors.append(f"discount max {PROMO_MAX_DISCOUNT_PCT}% (input: {discount_pct}%), kemungkinan typo")

        now_ts = int(datetime.now(timezone.utc).timestamp())
        duration_hours = (end_time - begin_time) / 3600
        if begin_time < now_ts - 600:    # toleransi 10 menit clock drift
            errors.append("begin_time di masa lalu")
        if end_time <= begin_time:
            errors.append("end_time harus setelah begin_time")
        if duration_hours < PROMO_MIN_DURATION_HOURS:
            errors.append(f"durasi min {PROMO_MIN_DURATION_HOURS} jam (input: {duration_hours:.1f}h)")
        if duration_hours / 24 > PROMO_MAX_DURATION_DAYS:
            errors.append(f"durasi max {PROMO_MAX_DURATION_DAYS} hari (input: {duration_hours/24:.0f} hari)")

        rows = (await self.db.execute(
            select(
                CleanSales.seller_sku,
                CleanSales.tiktok_sku_id,
                CleanSales.tiktok_product_id,
                CleanSales.product_name,
                CleanSales.net_sales,
                CleanSales.quantity,
            )
            .where(
                CleanSales.seller_sku.in_(seller_skus),
                CleanSales.marketplace == "tiktok",
                CleanSales.tiktok_sku_id.isnot(None),
            )
            .order_by(CleanSales.paid_time.desc().nullslast())
        )).all()

        by_sku: dict[str, dict] = {}
        for r in rows:
            if r.seller_sku in by_sku:
                continue
            unit_price = float(r.net_sales or 0) / max(1, r.quantity or 1)
            by_sku[r.seller_sku] = {
                "tiktok_sku_id":     r.tiktok_sku_id,
                "tiktok_product_id": r.tiktok_product_id,
                "product_name":      r.product_name,
                "current_price":     round(unit_price, 2),
            }

        # Varian yg belum pernah terjual tak ada di clean_sales → ambil ID + harga
        # listing dari snapshot (supaya varian se-produk tetap bisa masuk promo).
        missing_skus = [s for s in seller_skus if s not in by_sku]
        if missing_skus:
            snap_rows = (await self.db.execute(
                select(
                    TikTokStockSnapshot.seller_sku,
                    TikTokStockSnapshot.tiktok_sku_id,
                    TikTokStockSnapshot.tiktok_product_id,
                    TikTokStockSnapshot.product_name,
                    TikTokStockSnapshot.price,
                ).where(
                    TikTokStockSnapshot.seller_sku.in_(missing_skus),
                    TikTokStockSnapshot.tiktok_sku_id.isnot(None),
                )
            )).all()
            for r in snap_rows:
                if r.seller_sku in by_sku:
                    continue
                by_sku[r.seller_sku] = {
                    "tiktok_sku_id":     r.tiktok_sku_id,
                    "tiktok_product_id": r.tiktok_product_id,
                    "product_name":      r.product_name,
                    "current_price":     round(float(r.price), 2) if r.price is not None else None,
                }

        items = []
        for sku in seller_skus:
            info = by_sku.get(sku)
            if not info:
                items.append({
                    "seller_sku":         sku,
                    "tiktok_sku_id":      None,
                    "tiktok_product_id": None,
                    "product_name":      None,
                    "current_price":     None,
                    "discounted_price":  None,
                    "issues":            ["SKU tidak ditemukan di clean_sales, sync TikTok dulu"],
                })
            else:
                price = info["current_price"]
                sku_issues: list[str] = []
                if not price or price <= 0:
                    sku_issues.append("harga belum diketahui (0), lengkapi harga dulu")
                discounted = round(price * (1 - discount_pct / 100), 2) if price else None
                items.append({
                    "seller_sku":        sku,
                    "tiktok_sku_id":     info["tiktok_sku_id"],
                    "tiktok_product_id": info["tiktok_product_id"],
                    "product_name":      info["product_name"],
                    "current_price":     price,
                    "discounted_price":  discounted,
                    "issues":            sku_issues,
                })

        missing = sum(1 for it in items if it["issues"])
        valid_count = len(items) - missing
        if valid_count == 0:
            errors.append("Tidak ada varian valid untuk promo, cek harga / sync TikTok dulu")
        elif missing:
            # Varian bermasalah (harga 0 / tanpa tiktok_sku_id) dilewati, sisanya jalan.
            warnings.append(f"{missing} varian dilewati (harga belum ada / belum di TikTok); "
                            f"{valid_count} varian tetap diikutkan promo")

        token = ""
        if not errors:
            token_params = {
                "nama":         nama.strip(),
                "discount_pct": discount_pct,
                "begin_time":   begin_time,
                "end_time":     end_time,
                "products": [
                    {
                        "tiktok_product_id": it["tiktok_product_id"],
                        "tiktok_sku_id":     it["tiktok_sku_id"],
                        "seller_sku":        it["seller_sku"],
                    }
                    for it in items if not it["issues"]
                ],
            }
            token = sign_action_token(
                action=ACTION_PROMO_CREATE,
                params=token_params,
                user_id=self.user.id,
                shop_id=self.shop_id,
            )

        return PreviewResult(
            action=ACTION_PROMO_CREATE,
            items=items,
            confirmation_token=token,
            valid_until_seconds=5 * 60,
            warnings=warnings,
            errors=errors,
            meta={
                "nama":            nama.strip(),
                "discount_pct":    discount_pct,
                "begin_time":      begin_time,
                "end_time":        end_time,
                "duration_hours":  round(duration_hours, 1),
                "total_skus":      len(items),
                "valid_skus":      len(items) - missing,
            },
        )

    async def execute_promo_create(
        self,
        confirmation_token: str,
        *,
        ip_address: str | None = None,
    ) -> dict:
        payload = verify_action_token(
            confirmation_token,
            expected_action=ACTION_PROMO_CREATE,
            user_id=self.user.id,
            shop_id=self.shop_id,
        )
        params  = payload["params"]
        nama    = params["nama"]
        pct     = params["discount_pct"]
        begin   = params["begin_time"]
        end     = params["end_time"]
        products = params["products"]

        check_and_consume_rate_limit(self.shop_id, "write_promo")

        product_groups: dict[str, list[str]] = {}
        for p in products:
            product_groups.setdefault(p["tiktok_product_id"], []).append(p["tiktok_sku_id"])

        tiktok_payload = {
            "activity_name":     nama[:50],
            "product_level":     "VARIATION",
            "activity_type":     "DIRECT_DISCOUNT",
            "begin_time":        begin,
            "end_time":          end,
            "discount":          {
                "value": str(int(pct)),
                "unit":  "PERCENTAGE",
            },
            "products": [
                {
                    "id":   pid,
                    "skus": [{"id": sid} for sid in sku_ids],
                }
                for pid, sku_ids in product_groups.items()
            ],
        }
        path = "/promotion/202309/activities"

        try:
            tiktok_resp = await self.client._post(path, payload=tiktok_payload)
            status = "ok"
            error_msg = None
            activity_id = tiktok_resp.get("activity_id") or tiktok_resp.get("id")
        except Exception as e:
            tiktok_resp = {}
            status = "error"
            error_msg = str(e)[:500]
            activity_id = None
            logger.exception("TikTok promo create gagal")

        await log_action(
            self.db,
            user=self.user,
            action="TIKTOK_PROMO_CREATE",
            resource_type="tiktok_activity",
            resource_id=activity_id or "creation_failed",
            detail={
                "shop_id":          self.shop_id,
                "request_payload":  tiktok_payload,
                "tiktok_response":  tiktok_resp,
                "status":           status,
                "error":            error_msg,
            },
            ip_address=ip_address,
        )
        await self.db.commit()

        n_products = len(products)
        summary = (
            f"Nama: *{nama}*\n"
            f"Diskon: {pct}% · Durasi: {(end - begin) // 3600}h\n"
            f"Total: {n_products} SKU"
        )
        import asyncio as _asyncio
        _asyncio.create_task(notify_write_execute(
            action="TikTok Promo Create",
            user=self.user.username,
            summary=summary,
            status=status,
            activity_id=activity_id,
        ))

        return {
            "action":         ACTION_PROMO_CREATE,
            "executed_at":    datetime.now(timezone.utc).isoformat(),
            "status":         status,
            "activity_id":    activity_id,
            "tiktok_response": tiktok_resp,
            "error":           error_msg,
        }

    @staticmethod
    def _activity_amount(ap) -> float | None:
        if not isinstance(ap, dict):
            return None
        try:
            v = float(ap.get("amount"))
            return v if v > 0 else None
        except (TypeError, ValueError):
            return None

    async def preview_promo_price_update(
        self,
        *,
        activity_id: str,
        changes: list[dict],
    ) -> PreviewResult:
        errors: list[str] = []
        warnings: list[str] = []

        if not activity_id:
            errors.append("activity_id kosong")
        if not changes:
            errors.append("changes kosong")
        if len(changes) > MAX_PROMO_PRICE_BATCH:
            errors.append(f"max {MAX_PROMO_PRICE_BATCH} SKU per update (input: {len(changes)})")
        if errors:
            return PreviewResult(ACTION_PROMO_UPDATE_PRICE, [], "", 0, warnings, errors)

        promo = (await self.db.execute(
            select(Promotion).where(Promotion.external_id == activity_id)
        )).scalar_one_or_none()

        cur_sku_price: dict[str, float] = {}
        prod_level_price: dict[str, float] = {}
        members_sku: set[str] = set()
        members_prod: set[str] = set()
        for prod in (promo.synced_products if promo else []) or []:
            if not isinstance(prod, dict):
                continue
            pid = str(prod.get("tiktok_product_id") or "")
            if pid:
                members_prod.add(pid)
            skus = prod.get("skus") or []
            if skus:
                for s in skus:
                    sid = str(s.get("tiktok_sku_id") or "")
                    if sid:
                        members_sku.add(sid)
                        amt = self._activity_amount(s.get("activity_price"))
                        if amt:
                            cur_sku_price[sid] = amt
            else:
                amt = self._activity_amount(prod.get("activity_price"))
                if pid and amt:
                    prod_level_price[pid] = amt

        seller_skus = [str(c.get("seller_sku") or "").strip() for c in changes]
        snap_rows = (await self.db.execute(
            select(
                TikTokStockSnapshot.seller_sku,
                TikTokStockSnapshot.tiktok_sku_id,
                TikTokStockSnapshot.tiktok_product_id,
            ).where(TikTokStockSnapshot.seller_sku.in_(seller_skus))
        )).all()
        snap: dict[str, dict] = {}
        for r in snap_rows:
            if r.seller_sku and r.seller_sku not in snap:
                snap[r.seller_sku] = {"sku_id": r.tiktok_sku_id, "product_id": r.tiktok_product_id}

        from datetime import date as _date
        from services.hpp_lookup import get_hpp_bulk
        today = _date.today()
        hpp_map = await get_hpp_bulk(self.db, [(s, today) for s in seller_skus if s])

        items: list[dict] = []
        valid: list[dict] = []
        for c in changes:
            sku = str(c.get("seller_sku") or "").strip()
            new_price = float(c.get("new_price") or 0)
            issues: list[str] = []
            info = snap.get(sku)
            sku_id = info["sku_id"] if info else None
            pid = info["product_id"] if info else None
            current = cur_sku_price.get(sku_id) if sku_id else None
            if current is None and pid:
                current = prod_level_price.get(pid)
            hpp = hpp_map.get((sku, today))

            if not info or not sku_id:
                issues.append("SKU tak ada di snapshot TikTok, sync stok dulu")
            elif promo and sku_id not in members_sku and pid not in members_prod:
                issues.append("SKU tidak termasuk dalam promo ini")
            if new_price <= 0:
                issues.append("harga baru harus > 0")
            if hpp and hpp > 0 and new_price < hpp * PRICE_GUARD_MIN_VS_HPP_PCT / 100:
                issues.append(f"harga < {PRICE_GUARD_MIN_VS_HPP_PCT}% HPP (min Rp {hpp*0.5:,.0f}), refuse")
            if current and current > 0:
                delta = abs(new_price - current) / current * 100
                if delta > 50:
                    warnings.append(f"{sku}: ubah {delta:.0f}% (Rp {current:,.0f}→Rp {new_price:,.0f}), pastikan benar")

            items.append({
                "seller_sku": sku, "tiktok_sku_id": sku_id, "tiktok_product_id": pid,
                "current_price": current, "new_price": new_price, "hpp": hpp, "issues": issues,
            })
            if not issues:
                valid.append({"tiktok_product_id": pid, "tiktok_sku_id": sku_id, "new_price": new_price})

        if not valid:
            errors.append("Tak ada SKU valid untuk di-update")

        token = ""
        if not errors:
            token = sign_action_token(
                action=ACTION_PROMO_UPDATE_PRICE,
                params={"activity_id": activity_id, "products": valid},
                user_id=self.user.id, shop_id=self.shop_id,
            )

        return PreviewResult(
            ACTION_PROMO_UPDATE_PRICE, items, token, 5 * 60, warnings, errors,
            meta={"activity_id": activity_id, "promo_nama": promo.nama if promo else None,
                  "total": len(items), "valid": len(valid)},
        )

    async def execute_promo_price_update(
        self,
        confirmation_token: str,
        *,
        ip_address: str | None = None,
    ) -> dict:
        payload = verify_action_token(
            confirmation_token,
            expected_action=ACTION_PROMO_UPDATE_PRICE,
            user_id=self.user.id, shop_id=self.shop_id,
        )
        activity_id = payload["params"]["activity_id"]
        products = payload["params"]["products"]

        check_and_consume_rate_limit(self.shop_id, "write_promo")

        by_product: dict[str, list[dict]] = {}
        for p in products:
            by_product.setdefault(p["tiktok_product_id"], []).append(p)

        # Kirim SELURUH isi activity dengan harga yang diubah, bukan hanya produk yang
        # diubah: belum terbukti apakah PUT .../products MENAMBAH atau MENGGANTI daftar.
        # Bila mengganti, mengirim sebagian akan mengeluarkan produk lain dari promo.
        # Isi tak terbaca = batal (lebih baik gagal daripada mengosongkan promo).
        try:
            det = await self.client._get(f"/promotion/202309/activities/{activity_id}")
        except Exception as e:
            raise ValueError(f"Isi promo {activity_id} tidak terbaca, dibatalkan agar produk lain aman: {e}")
        a = det.get("activity") if isinstance(det.get("activity"), dict) else det
        level = str(a.get("product_level") or "VARIATION").upper()
        lama = [p for p in (a.get("products") or []) if isinstance(p, dict)]
        if not lama:
            raise ValueError(f"Promo {activity_id} terbaca kosong, dibatalkan.")

        def _amt(x) -> str:
            v = (x.get("activity_price") or {}).get("amount") if isinstance(x.get("activity_price"), dict) else None
            return str(v if v not in (None, "") else x.get("activity_price_amount") or 0)

        baru_produk = {pid: str(int(round(sl[0]["new_price"]))) for pid, sl in by_product.items()}
        baru_sku = {str(p["tiktok_sku_id"]): str(int(round(p["new_price"]))) for p in products if p.get("tiktok_sku_id")}
        id_lama = {str(p.get("id")) for p in lama}
        sku_lama = {str(s.get("id")) for p in lama for s in (p.get("skus") or [])}
        if level == "PRODUCT":
            hilang = [pid for pid in baru_produk if pid not in id_lama]
            daftar = [{"id": str(p.get("id")),
                       "activity_price_amount": baru_produk.get(str(p.get("id")), _amt(p)),
                       "quantity_limit": p.get("quantity_limit", -1),
                       "quantity_per_user": p.get("quantity_per_user", -1), "skus": []} for p in lama]
        else:
            hilang = [sid for sid in baru_sku if sid not in sku_lama]
            daftar = [{"id": str(p.get("id")),
                       "quantity_limit": p.get("quantity_limit", -1),
                       "quantity_per_user": p.get("quantity_per_user", -1),
                       "skus": [{"id": str(sk.get("id")),
                                 "activity_price_amount": baru_sku.get(str(sk.get("id")), _amt(sk)),
                                 "quantity_limit": sk.get("quantity_limit", -1),
                                 "quantity_per_user": sk.get("quantity_per_user", -1)}
                                for sk in (p.get("skus") or [])]} for p in lama]
        if hilang:
            raise ValueError(f"Tidak ada di promo {activity_id}: {', '.join(hilang)[:200]}")
        tiktok_payload = {"activity_id": str(activity_id), "products": daftar}
        path = f"/promotion/202309/activities/{activity_id}/products"

        try:
            tiktok_resp = await self.client._put(path, payload=tiktok_payload)
            status, error_msg = "ok", None
            # Baca ulang: produk lama harus utuh.
            ulang = await self.client._get(f"/promotion/202309/activities/{activity_id}")
            a2 = ulang.get("activity") if isinstance(ulang.get("activity"), dict) else ulang
            sesudah = {str(p.get("id")) for p in (a2.get("products") or []) if isinstance(p, dict)}
            if id_lama - sesudah:
                status = "peringatan"
                error_msg = f"{len(id_lama - sesudah)} produk hilang dari promo setelah update"
        except Exception as e:
            tiktok_resp, status, error_msg = {}, "error", str(e)[:500]
            logger.exception("TikTok promo price update gagal activity=%s", activity_id)

        await log_action(
            self.db, user=self.user, action="TIKTOK_PROMO_UPDATE_PRICE",
            resource_type="tiktok_activity", resource_id=activity_id,
            detail={"shop_id": self.shop_id, "request_payload": tiktok_payload,
                    "tiktok_response": tiktok_resp, "status": status, "error": error_msg},
            ip_address=ip_address,
        )
        await self.db.commit()

        import asyncio as _asyncio
        _asyncio.create_task(notify_write_execute(
            action="TikTok Promo Update Price", user=self.user.username,
            summary=f"Activity {activity_id}: {len(products)} SKU di-update",
            status=status, activity_id=activity_id,
        ))

        return {
            "action": ACTION_PROMO_UPDATE_PRICE,
            "executed_at": datetime.now(timezone.utc).isoformat(),
            "status": status, "activity_id": activity_id,
            "tiktok_response": tiktok_resp, "error": error_msg,
        }
