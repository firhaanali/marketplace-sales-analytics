from collections import defaultdict, Counter
from typing import Any

from sqlalchemy.orm import load_only
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import CleanSales


def _safe_str(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _safe_float(value) -> float:
    try:
        if value is None:
            return 0.0
        return float(value)
    except Exception:
        return 0.0


def _safe_int(value) -> int:
    try:
        if value is None:
            return 0
        return int(value)
    except Exception:
        return 0


def _iso(value):
    if value is None:
        return None
    try:
        return value.isoformat()
    except Exception:
        return None


def _contains(text: str | None, keywords: list[str]) -> bool:
    text = _safe_str(text).casefold()
    if not text:
        return False
    return any(k.casefold() in text for k in keywords)


def _is_cod(order: dict[str, Any]) -> bool:
    payment = _safe_str(order.get("payment_method")).casefold()

    return any(keyword in payment for keyword in [
        "cod",
        "cash on delivery",
        "bayar di tempat",
        "bayar ditempat",
    ])


def _is_cancelled(order: dict[str, Any]) -> bool:
    status = _safe_str(order.get("order_status")).casefold()
    cancel_reason = _safe_str(order.get("cancel_reason"))
    cancelled_time = order.get("cancelled_time")

    if "cancel" in status or "batal" in status:
        return True

    if cancel_reason:
        return True

    if cancelled_time is not None:
        return True

    return False


def _is_package_failed(order: dict[str, Any]) -> bool:
    cancel_reason = order.get("cancel_reason")

    return _contains(cancel_reason, [
        "package delivery failed",
        "delivery failed",
        "failed delivery",
        "gagal dikirim",
        "pengiriman gagal",
        "gagal antar",
        "gagal kirim",
    ])


def _is_cancel_after_shipped(order: dict[str, Any]) -> bool:
    return (
        _is_cancelled(order)
        and order.get("shipped_time") is not None
    )


def _is_cancel_after_delivered(order: dict[str, Any]) -> bool:
    return (
        _is_cancelled(order)
        and order.get("delivered_time") is not None
    )


def _estimate_shipping_loss(order: dict[str, Any]) -> float:
    seller_discount = _safe_float(order.get("shipping_fee_seller_discount"))
    after_discount = _safe_float(order.get("shipping_fee_after_discount"))
    original_fee = _safe_float(order.get("original_shipping_fee"))

    if seller_discount > 0:
        return seller_discount

    if after_discount > 0:
        return after_discount

    if original_fee > 0:
        return original_fee

    return 0.0


def _risk_level(score: int) -> str:
    if score >= 80:
        return "high_risk"
    if score >= 60:
        return "mencurigakan"
    if score >= 30:
        return "waspada"
    return "aman"


def _area_label(order: dict[str, Any]) -> str:
    parts = [
        order.get("village"),
        order.get("district"),
        order.get("city"),
        order.get("province"),
    ]
    clean = [_safe_str(x) for x in parts if _safe_str(x)]
    return ", ".join(clean) if clean else "-"


_NAMA_KOLOM = (
    "order_id", "address_key", "bulan", "buyer_user_id", "buyer_username", "cancel_by", "cancel_reason",
    "cancelation_return_type", "cancelled_time", "city", "delivered_time", "delivery_option",
    "detail_address", "district", "is_fake_order", "marketplace", "net_sales", "order_amount",
    "order_status", "order_substatus", "original_shipping_fee", "paid_time", "payment_method",
    "phone_key", "province", "quantity", "recipient_key", "recipient_name", "recipient_phone",
    "rts_time", "shipped_time", "shipping_due_time", "shipping_fee_after_discount",
    "shipping_fee_platform_discount", "shipping_fee_seller_discount", "shipping_provider_name",
    "tracking_id", "village",
)
# Nama yang bukan kolom model dibaca lewat getattr(..., default) sehingga aman dilewati.
_KOLOM_DIPAKAI = [getattr(CleanSales, n) for n in _NAMA_KOLOM if n in CleanSales.__table__.columns]


async def _fetch_clean_sales(
    db: AsyncSession,
    bulan: str | None,
    marketplace: str | None,
    include_fake: bool,
) -> list[CleanSales]:
    # Hanya kolom yang dibaca _rows_to_order_level. Memuat seluruh baris (termasuk JSON rincian_biaya)
    # untuk semua riwayat membuat tiap halaman COD ±6 dtk dan menambah egress Neon.
    q = select(CleanSales).options(load_only(*_KOLOM_DIPAKAI))

    if bulan:
        q = q.where(CleanSales.bulan == bulan)

    if marketplace:
        q = q.where(CleanSales.marketplace == marketplace)

    if not include_fake:
        q = q.where(CleanSales.is_fake_order == False)

    rows = (await db.execute(q)).scalars().all()
    return rows


def _rows_to_order_level(rows: list[CleanSales]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}

    for r in rows:
        order_id = _safe_str(r.order_id)
        if not order_id:
            continue

        if order_id not in grouped:
            grouped[order_id] = {
                "order_id": order_id,
                "buyer_username": _safe_str(getattr(r, "buyer_username", "")),
                "buyer_user_id":  _safe_str(getattr(r, "buyer_user_id", "")),
                "marketplace": _safe_str(getattr(r, "marketplace", "")),
                "bulan": _safe_str(getattr(r, "bulan", "")),

                "order_status": _safe_str(getattr(r, "order_status", "")),
                "order_substatus": _safe_str(getattr(r, "order_substatus", "")),
                "cancelation_return_type": _safe_str(getattr(r, "cancelation_return_type", "")),
                "payment_method": _safe_str(getattr(r, "payment_method", "")),
                "cancel_by": _safe_str(getattr(r, "cancel_by", "")),
                "cancel_reason": _safe_str(getattr(r, "cancel_reason", "")),

                "tracking_id": _safe_str(getattr(r, "tracking_id", "")),
                "delivery_option": _safe_str(getattr(r, "delivery_option", "")),
                "shipping_provider_name": _safe_str(getattr(r, "shipping_provider_name", "")),

                "recipient_name": _safe_str(getattr(r, "recipient_name", "")),
                "recipient_phone": _safe_str(getattr(r, "recipient_phone", "")),
                "province": _safe_str(getattr(r, "province", "")),
                "city": _safe_str(getattr(r, "city", "")),
                "district": _safe_str(getattr(r, "district", "")),
                "village": _safe_str(getattr(r, "village", "")),
                # detail_address raw — di-mask untuk manual upload TikTok,
                # un-masked untuk data dari API sync. Untuk investigation drilldown.
                "detail_address": _safe_str(getattr(r, "detail_address", "")),

                "address_key": _safe_str(getattr(r, "address_key", "")),
                "phone_key": _safe_str(getattr(r, "phone_key", "")),
                "recipient_key": _safe_str(getattr(r, "recipient_key", "")),

                "paid_time": getattr(r, "paid_time", None),
                "rts_time": getattr(r, "rts_time", None),
                "shipped_time": getattr(r, "shipped_time", None),
                "shipping_due_time": getattr(r, "shipping_due_time", None),
                "delivered_time": getattr(r, "delivered_time", None),
                "cancelled_time": getattr(r, "cancelled_time", None),

                "quantity": 0,
                "item_count": 0,
                "net_sales": 0.0,

                # Biasanya angka order_amount/ongkir muncul berulang per item.
                # Maka ambil nilai maksimum, bukan dijumlahkan.
                "order_amount": 0.0,
                "original_shipping_fee": 0.0,
                "shipping_fee_after_discount": 0.0,
                "shipping_fee_seller_discount": 0.0,
                "shipping_fee_platform_discount": 0.0,

                "is_fake_order": bool(getattr(r, "is_fake_order", False)),
            }

        o = grouped[order_id]

        o["quantity"] += _safe_int(getattr(r, "quantity", 0))
        o["item_count"] += 1
        o["net_sales"] += _safe_float(getattr(r, "net_sales", 0))

        o["order_amount"] = max(
            o["order_amount"],
            _safe_float(getattr(r, "order_amount", 0)),
        )
        o["original_shipping_fee"] = max(
            o["original_shipping_fee"],
            _safe_float(getattr(r, "original_shipping_fee", 0)),
        )
        o["shipping_fee_after_discount"] = max(
            o["shipping_fee_after_discount"],
            _safe_float(getattr(r, "shipping_fee_after_discount", 0)),
        )
        o["shipping_fee_seller_discount"] = max(
            o["shipping_fee_seller_discount"],
            _safe_float(getattr(r, "shipping_fee_seller_discount", 0)),
        )
        o["shipping_fee_platform_discount"] = max(
            o["shipping_fee_platform_discount"],
            _safe_float(getattr(r, "shipping_fee_platform_discount", 0)),
        )

    orders = list(grouped.values())

    for o in orders:
        o["is_cod"] = _is_cod(o)
        o["is_cancelled"] = _is_cancelled(o)
        o["is_package_failed"] = _is_package_failed(o)
        o["is_cancel_after_shipped"] = _is_cancel_after_shipped(o)
        o["is_cancel_after_delivered"] = _is_cancel_after_delivered(o)

        if o["is_cod"] and (
            o["is_package_failed"]
            or o["is_cancel_after_shipped"]
            or o["is_cancel_after_delivered"]
        ):
            o["estimated_shipping_loss"] = _estimate_shipping_loss(o)
        else:
            o["estimated_shipping_loss"] = 0.0

    return orders


def _score_buyer(stats: dict[str, Any]) -> int:
    total_cod = stats["total_cod_orders"]
    cod_cancel = stats["cod_cancelled_orders"]
    package_failed = stats["package_failed_orders"]
    cancel_after_shipped = stats["cancel_after_shipped_orders"]
    cancel_after_delivered = stats["cancel_after_delivered_orders"]

    unique_addresses = len(stats["address_keys"])
    unique_phones = len(stats["phone_keys"])
    shipping_loss = stats["estimated_shipping_loss"]

    cancel_rate = cod_cancel / total_cod if total_cod > 0 else 0

    score = 0

    if total_cod >= 5 and cancel_rate >= 0.75:
        score += 40
    elif total_cod >= 3 and cancel_rate >= 0.60:
        score += 30
    elif total_cod >= 3 and cancel_rate >= 0.40:
        score += 20
    elif total_cod >= 2 and cancel_rate >= 0.50:
        score += 15

    if package_failed >= 3:
        score += 25
    elif package_failed >= 2:
        score += 18
    elif package_failed >= 1:
        score += 10

    if cancel_after_shipped >= 3:
        score += 25
    elif cancel_after_shipped >= 2:
        score += 18
    elif cancel_after_shipped >= 1:
        score += 12

    if cancel_after_delivered >= 1:
        score += 20

    if unique_addresses >= 5:
        score += 20
    elif unique_addresses >= 3:
        score += 12

    if unique_phones >= 5:
        score += 15
    elif unique_phones >= 3:
        score += 8

    if shipping_loss >= 100_000:
        score += 15
    elif shipping_loss >= 50_000:
        score += 10
    elif shipping_loss > 0:
        score += 5

    return min(score, 100)


def _build_buyer_stats(orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups = defaultdict(lambda: {
        "buyer_username": "",
        "buyer_user_id":  "",
        "recipient_name": "",
        "marketplaces":     Counter(),
        "cancel_reasons":   Counter(),
        "cancel_by_values": Counter(),
        "payment_methods":  Counter(),
        "delivery_options": Counter(),
        "total_orders": 0,
        "total_cod_orders": 0,
        "cod_cancelled_orders": 0,
        "package_failed_orders": 0,
        "cancel_after_shipped_orders": 0,
        "cancel_after_delivered_orders": 0,
        "total_order_amount": 0.0,
        "estimated_shipping_loss": 0.0,
        "address_keys": set(),
        "phone_keys": set(),
        "recipient_keys": set(),
        "areas": set(),
        "latest_order_time": None,
    })

    for o in orders:
        buyer = _safe_str(o.get("buyer_username")) or "(unknown)"
        g = groups[buyer]
        g["buyer_username"] = buyer
        if not g["buyer_user_id"]:
            g["buyer_user_id"] = _safe_str(o.get("buyer_user_id"))
        if not g["recipient_name"]:
            g["recipient_name"] = _safe_str(o.get("recipient_name"))

        g["total_orders"] += 1
        g["marketplaces"][_safe_str(o.get("marketplace"))] += 1

        if o["is_cod"]:
            g["total_cod_orders"] += 1
            g["total_order_amount"] += _safe_float(o.get("order_amount"))

            if o["is_cancelled"]:
                g["cod_cancelled_orders"] += 1

            if o["is_package_failed"]:
                g["package_failed_orders"] += 1

            if o["is_cancel_after_shipped"]:
                g["cancel_after_shipped_orders"] += 1

            if o["is_cancel_after_delivered"]:
                g["cancel_after_delivered_orders"] += 1

            g["estimated_shipping_loss"] += _safe_float(o.get("estimated_shipping_loss"))

        if o.get("address_key"):
            g["address_keys"].add(o["address_key"])

        if o.get("phone_key"):
            g["phone_keys"].add(o["phone_key"])

        if o.get("recipient_key"):
            g["recipient_keys"].add(o["recipient_key"])

        if o.get("is_cancelled"):
            if o.get("cancel_reason"):    g["cancel_reasons"][o["cancel_reason"]] += 1
            if o.get("cancel_by"):        g["cancel_by_values"][o["cancel_by"]]   += 1
        if o.get("payment_method"):   g["payment_methods"][o["payment_method"]]   += 1
        if o.get("delivery_option"):  g["delivery_options"][o["delivery_option"]] += 1

        area = _area_label(o)
        if area != "-":
            g["areas"].add(area)

        candidate_time = o.get("paid_time") or o.get("cancelled_time") or o.get("shipped_time")
        if candidate_time is not None:
            if g["latest_order_time"] is None or candidate_time > g["latest_order_time"]:
                g["latest_order_time"] = candidate_time

    results = []

    for _, g in groups.items():
        total_cod = g["total_cod_orders"]
        cod_cancel = g["cod_cancelled_orders"]
        cancel_rate = round((cod_cancel / total_cod * 100), 2) if total_cod > 0 else 0.0

        score = _score_buyer(g)

        def _top(c: Counter) -> str:
            top = c.most_common(1)
            return top[0][0] if top else ""

        results.append({
            "buyer_username": g["buyer_username"],
            "buyer_user_id":  g["buyer_user_id"],
            "recipient_name": g["recipient_name"],
            "marketplace":    _top(g["marketplaces"]),
            "top_cancel_reason":   _top(g["cancel_reasons"]),
            "top_cancel_by":       _top(g["cancel_by_values"]),
            "top_payment_method":  _top(g["payment_methods"]),
            "top_delivery_option": _top(g["delivery_options"]),
            "risk_score": score,
            "risk_level": _risk_level(score),

            "total_orders": g["total_orders"],
            "total_cod_orders": total_cod,
            "cod_cancelled_orders": cod_cancel,
            "cod_cancel_rate": cancel_rate,

            "package_failed_orders": g["package_failed_orders"],
            "cancel_after_shipped_orders": g["cancel_after_shipped_orders"],
            "cancel_after_delivered_orders": g["cancel_after_delivered_orders"],

            "unique_address_count": len(g["address_keys"]),
            "unique_phone_count": len(g["phone_keys"]),
            "unique_recipient_count": len(g["recipient_keys"]),

            "sample_areas": sorted(list(g["areas"]))[:3],

            "total_order_amount": round(g["total_order_amount"], 2),
            "estimated_shipping_loss": round(g["estimated_shipping_loss"], 2),

            "latest_order_time": _iso(g["latest_order_time"]),
        })

    results.sort(
        key=lambda x: (
            x["risk_score"],
            x["estimated_shipping_loss"],
            x["cod_cancelled_orders"],
        ),
        reverse=True,
    )

    return results


def _score_address(stats: dict[str, Any]) -> int:
    total_cod = stats["total_cod_orders"]
    cod_cancel = stats["cod_cancelled_orders"]
    package_failed = stats["package_failed_orders"]
    cancel_after_shipped = stats["cancel_after_shipped_orders"]
    unique_buyers = len(stats["buyer_usernames"])
    unique_phones = len(stats["phone_keys"])
    shipping_loss = stats["estimated_shipping_loss"]

    cancel_rate = cod_cancel / total_cod if total_cod > 0 else 0

    score = 0

    if unique_buyers >= 5:
        score += 35
    elif unique_buyers >= 3:
        score += 25
    elif unique_buyers >= 2:
        score += 10

    if total_cod >= 5 and cancel_rate >= 0.70:
        score += 30
    elif total_cod >= 3 and cancel_rate >= 0.50:
        score += 20
    elif total_cod >= 2 and cancel_rate >= 0.50:
        score += 10

    if package_failed >= 3:
        score += 25
    elif package_failed >= 2:
        score += 15
    elif package_failed >= 1:
        score += 8

    if cancel_after_shipped >= 2:
        score += 15
    elif cancel_after_shipped >= 1:
        score += 8

    if unique_phones >= 3:
        score += 10

    if shipping_loss >= 100_000:
        score += 15
    elif shipping_loss >= 50_000:
        score += 10
    elif shipping_loss > 0:
        score += 5

    return min(score, 100)


def _build_address_stats(orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups = defaultdict(lambda: {
        "address_key": "",
        "area_label": "",
        "total_orders": 0,
        "total_cod_orders": 0,
        "cod_cancelled_orders": 0,
        "package_failed_orders": 0,
        "cancel_after_shipped_orders": 0,
        "cancel_after_delivered_orders": 0,
        "estimated_shipping_loss": 0.0,
        "buyer_usernames": set(),
        "phone_keys": set(),
        "recipient_keys": set(),
        "latest_order_time": None,
    })

    for o in orders:
        address_key = _safe_str(o.get("address_key"))
        if not address_key:
            continue

        g = groups[address_key]
        g["address_key"] = address_key
        g["area_label"] = _area_label(o)

        g["total_orders"] += 1

        if o.get("buyer_username"):
            g["buyer_usernames"].add(o["buyer_username"])

        if o.get("phone_key"):
            g["phone_keys"].add(o["phone_key"])

        if o.get("recipient_key"):
            g["recipient_keys"].add(o["recipient_key"])

        if o["is_cod"]:
            g["total_cod_orders"] += 1

            if o["is_cancelled"]:
                g["cod_cancelled_orders"] += 1

            if o["is_package_failed"]:
                g["package_failed_orders"] += 1

            if o["is_cancel_after_shipped"]:
                g["cancel_after_shipped_orders"] += 1

            if o["is_cancel_after_delivered"]:
                g["cancel_after_delivered_orders"] += 1

            g["estimated_shipping_loss"] += _safe_float(o.get("estimated_shipping_loss"))

        candidate_time = o.get("paid_time") or o.get("cancelled_time") or o.get("shipped_time")
        if candidate_time is not None:
            if g["latest_order_time"] is None or candidate_time > g["latest_order_time"]:
                g["latest_order_time"] = candidate_time

    results = []

    for _, g in groups.items():
        total_cod = g["total_cod_orders"]
        cod_cancel = g["cod_cancelled_orders"]
        cancel_rate = round((cod_cancel / total_cod * 100), 2) if total_cod > 0 else 0.0

        score = _score_address(g)

        results.append({
            "address_key": g["address_key"],
            "area_label": g["area_label"],
            "risk_score": score,
            "risk_level": _risk_level(score),

            "total_orders": g["total_orders"],
            "total_cod_orders": total_cod,
            "cod_cancelled_orders": cod_cancel,
            "cod_cancel_rate": cancel_rate,

            "package_failed_orders": g["package_failed_orders"],
            "cancel_after_shipped_orders": g["cancel_after_shipped_orders"],
            "cancel_after_delivered_orders": g["cancel_after_delivered_orders"],

            "unique_buyer_count": len(g["buyer_usernames"]),
            "unique_phone_count": len(g["phone_keys"]),
            "unique_recipient_count": len(g["recipient_keys"]),

            "sample_buyers": sorted(list(g["buyer_usernames"]))[:5],
            "estimated_shipping_loss": round(g["estimated_shipping_loss"], 2),
            "latest_order_time": _iso(g["latest_order_time"]),
        })

    results.sort(
        key=lambda x: (
            x["risk_score"],
            x["unique_buyer_count"],
            x["estimated_shipping_loss"],
        ),
        reverse=True,
    )

    return results


async def get_cod_risk_summary(
    db: AsyncSession,
    bulan: str | None = None,
    marketplace: str | None = None,
    include_fake: bool = False,
) -> dict[str, Any]:
    rows = await _fetch_clean_sales(db, bulan, marketplace, include_fake)
    orders = _rows_to_order_level(rows)

    buyer_stats = _build_buyer_stats(orders)
    address_stats = _build_address_stats(orders)

    total_orders = len(orders)
    cod_orders = [o for o in orders if o["is_cod"]]
    cod_cancelled = [o for o in cod_orders if o["is_cancelled"]]
    package_failed = [o for o in cod_orders if o["is_package_failed"]]
    cancel_after_shipped = [o for o in cod_orders if o["is_cancel_after_shipped"]]
    cancel_after_delivered = [o for o in cod_orders if o["is_cancel_after_delivered"]]

    total_cod = len(cod_orders)
    total_cod_cancelled = len(cod_cancelled)

    estimated_shipping_loss = sum(_safe_float(o.get("estimated_shipping_loss")) for o in orders)

    suspect_buyers = [b for b in buyer_stats if b["risk_score"] >= 60]
    warning_buyers = [b for b in buyer_stats if 30 <= b["risk_score"] < 60]
    high_risk_buyers = [b for b in buyer_stats if b["risk_score"] >= 80]

    suspect_addresses = [a for a in address_stats if a["risk_score"] >= 60]
    warning_addresses = [a for a in address_stats if 30 <= a["risk_score"] < 60]
    high_risk_addresses = [a for a in address_stats if a["risk_score"] >= 80]

    return {
        "bulan": bulan,
        "marketplace": marketplace,
        "include_fake": include_fake,

        "total_orders": total_orders,
        "cod_orders": total_cod,
        "cod_cancelled_orders": total_cod_cancelled,
        "cod_cancel_rate": round(total_cod_cancelled / total_cod * 100, 2) if total_cod > 0 else 0,

        "package_failed_orders": len(package_failed),
        "cancel_after_shipped_orders": len(cancel_after_shipped),
        "cancel_after_delivered_orders": len(cancel_after_delivered),

        "estimated_shipping_loss": round(estimated_shipping_loss, 2),

        "high_risk_buyers": len(high_risk_buyers),
        "suspect_buyers": len(suspect_buyers),
        "warning_buyers": len(warning_buyers),

        "high_risk_addresses": len(high_risk_addresses),
        "suspect_addresses": len(suspect_addresses),
        "warning_addresses": len(warning_addresses),
    }


async def get_cod_risk_buyers(
    db: AsyncSession,
    bulan: str | None = None,
    marketplace: str | None = None,
    include_fake: bool = False,
    min_score: int = 0,
    limit: int = 50,
) -> list[dict[str, Any]]:
    rows = await _fetch_clean_sales(db, bulan, marketplace, include_fake)
    orders = _rows_to_order_level(rows)
    results = _build_buyer_stats(orders)

    results = [r for r in results if r["risk_score"] >= min_score]
    return results[:limit]


async def get_cod_risk_addresses(
    db: AsyncSession,
    bulan: str | None = None,
    marketplace: str | None = None,
    include_fake: bool = False,
    min_score: int = 0,
    limit: int = 50,
) -> list[dict[str, Any]]:
    rows = await _fetch_clean_sales(db, bulan, marketplace, include_fake)
    orders = _rows_to_order_level(rows)
    results = _build_address_stats(orders)

    results = [r for r in results if r["risk_score"] >= min_score]
    return results[:limit]


async def get_cod_risk_orders(
    db: AsyncSession,
    bulan: str | None = None,
    marketplace: str | None = None,
    include_fake: bool = False,
    limit: int = 100,
    buyer_username: str | None = None,
    address_key: str | None = None,
) -> list[dict[str, Any]]:
    rows = await _fetch_clean_sales(db, bulan, marketplace, include_fake)
    orders = _rows_to_order_level(rows)

    risky_orders = []

    for o in orders:
        if not o["is_cod"]:
            continue

        if not (
            o["is_cancelled"]
            or o["is_package_failed"]
            or o["is_cancel_after_shipped"]
            or o["is_cancel_after_delivered"]
        ):
            continue

        if buyer_username and (o["buyer_username"] or "").lower() != buyer_username.lower():
            continue
        if address_key and o["address_key"] != address_key:
            continue

        risky_orders.append({
            "order_id": o["order_id"],
            "buyer_username": o["buyer_username"],
            "bulan": o["bulan"],
            "marketplace": o["marketplace"],

            "payment_method": o["payment_method"],
            "order_status": o["order_status"],
            "order_substatus": o["order_substatus"],
            "cancel_by": o["cancel_by"],
            "cancel_reason": o["cancel_reason"],

            "tracking_id": o["tracking_id"],
            "shipping_provider_name": o["shipping_provider_name"],
            "delivery_option": o["delivery_option"],

            "area_label": _area_label(o),
            "address_key": o["address_key"],
            "phone_key": o["phone_key"],
            # detail_address raw — di-mask untuk data manual upload TikTok
            # (TikTok privacy), tapi un-masked untuk data dari API sync.
            # Membantu investigasi alamat spesifik vs hanya area.
            "detail_address": o.get("detail_address") or "",
            "recipient_name": o.get("recipient_name") or "",
            "recipient_phone": o.get("recipient_phone") or "",

            "quantity": o["quantity"],
            "item_count": o["item_count"],
            "order_amount": round(_safe_float(o["order_amount"]), 2),
            "estimated_shipping_loss": round(_safe_float(o["estimated_shipping_loss"]), 2),

            "paid_time": _iso(o["paid_time"]),
            "shipped_time": _iso(o["shipped_time"]),
            "delivered_time": _iso(o["delivered_time"]),
            "cancelled_time": _iso(o["cancelled_time"]),

            "is_package_failed": o["is_package_failed"],
            "is_cancel_after_shipped": o["is_cancel_after_shipped"],
            "is_cancel_after_delivered": o["is_cancel_after_delivered"],
            "is_fake_order": o["is_fake_order"],
        })

    risky_orders.sort(
        key=lambda x: (
            x["estimated_shipping_loss"],
            x["is_cancel_after_delivered"],
            x["is_cancel_after_shipped"],
            x["is_package_failed"],
        ),
        reverse=True,
    )

    return risky_orders[:limit]


async def get_cod_open_orders(
    db: AsyncSession,
    marketplace: str | None = None,
    min_score: int = 60,
    limit: int = 100,
) -> list[dict[str, Any]]:
    from services.status_pesanan import STATUS_BUCKET
    orders = _rows_to_order_level(await _fetch_clean_sales(db, None, marketplace, False))
    terbuka = set((await db.execute(
        select(CleanSales.order_id).where(STATUS_BUCKET == "diproses")
    )).scalars().all())

    buyer = {b["buyer_username"]: b for b in _build_buyer_stats(orders)}
    alamat = {a["address_key"]: a for a in _build_address_stats(orders)}

    hasil = []
    for o in orders:
        if not o["is_cod"] or o["order_id"] not in terbuka or o["is_cancelled"]:
            continue
        if o.get("shipped_time") is not None or o.get("delivered_time") is not None:
            continue
        b = buyer.get(_safe_str(o["buyer_username"]) or "(unknown)")
        a = alamat.get(o["address_key"]) if o.get("address_key") else None
        skor_b = b["risk_score"] if b and b["buyer_username"] != "(unknown)" else 0
        skor_a = a["risk_score"] if a else 0
        skor = max(skor_b, skor_a)
        if skor < min_score:
            continue
        hasil.append({
            "order_id": o["order_id"],
            "marketplace": o["marketplace"],
            "buyer_username": o["buyer_username"],
            "order_status": o["order_status"],
            "area_label": _area_label(o),
            "order_amount": round(_safe_float(o["order_amount"]) or _safe_float(o["net_sales"]), 2),
            "paid_time": _iso(o["paid_time"]),
            "shipping_due_time": _iso(o.get("shipping_due_time")),
            "risk_score": skor,
            "risk_level": _risk_level(skor),
            "skor_pembeli": skor_b,
            "skor_alamat": skor_a,
            "cod_dibatalkan_pembeli": b["cod_cancelled_orders"] if b else 0,
            "total_cod_pembeli": b["total_cod_orders"] if b else 0,
        })

    hasil.sort(key=lambda x: (x["risk_score"], x["order_amount"]), reverse=True)
    return hasil[:limit]
