"""Ringkasan Affiliate Shopee (app AMS) untuk halaman Affiliate. Hanya membaca.

Parameter terbukti 23 Nov 2026 (lihat katalog kemampuan): tanggal YYYYMMDD, order_type wajib,
data diperbarui Shopee dengan jeda ±1-2 hari (get_performance_data_update_time).
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession


def _angka(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def rapikan_kinerja(r: dict) -> dict:
    return {"penjualan": _angka(r.get("sales")), "pesanan": r.get("orders"), "terjual": r.get("gross_item_sold"),
            "klik": r.get("clicks"), "komisi": _angka(r.get("est_commission")), "roi": _angka(r.get("roi")),
            "pembeli": r.get("total_buyers"), "pembeli_baru": r.get("new_buyers"),
            "rentang": r.get("fetched_date_range")}


FOTO_URL = "https://down-id.img.susercontent.com/file/"


def _rentang(v) -> list[float] | None:
    """[bawah, atas]; an open-ended range comes as an upper bound of -1 or 0 ("50 rb+"), kept as [bawah]."""
    if not isinstance(v, list) or not v:
        return None
    bawah, atas = float(v[0]), (float(v[1]) if len(v) > 1 else None)
    return [bawah, atas] if atas is not None and atas > bawah else [bawah]


def rapikan_kreator(a: dict) -> dict:
    """Bentuk get_recommended_affiliate_list (diperiksa 25 Nov 2026 lewat /ams/probe-kreator):
    portrait_url = id gambar, order_range/gmv_range = [bawah, atas] (Rupiah), total_click string."""
    medsos = a.get("social_medias") or []
    utama = a.get("popular_social_media") or {}
    foto = a.get("portrait_url")
    return {"id": a.get("affiliate_id"), "nama": a.get("affiliate_name"), "username": a.get("user_name"),
            "foto": (foto if str(foto).startswith("http") else FOTO_URL + str(foto)) if foto else None,
            "platform": utama.get("platform"), "pengikut": utama.get("follower_count"),
            "klik": _angka(a.get("total_click")), "pesanan": _rentang(a.get("order_range")),
            "gmv": _rentang(a.get("gmv_range")), "centang_oranye": bool(a.get("is_orange_tick_kol")),
            "pengiriman_baik": bool(a.get("is_good_fulfillment")),
            "konten": [{"cover": c.get("cover_url"), "tayang": c.get("view_count"), "platform": c.get("platform")}
                       for c in (a.get("top_popular_contents") or [])[:3] if c.get("cover_url")],
            "medsos": [{"platform": m.get("platform"), "pengikut": m.get("follower_count")}
                       for m in medsos if m.get("platform")][:4]}


def rapikan_produk(p: dict) -> dict:
    return {"item_id": p.get("item_id"), "nama": p.get("item_name"), "komisi_pct": p.get("commission_rate"),
            "status": p.get("campaign_status"), "campaign_id": p.get("campaign_id")}


async def ringkasan(db: AsyncSession) -> dict:
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids
    ids = await get_connected_shop_ids(db)
    if not ids:
        return {"terhubung": False, "pesan": "Shopee belum terhubung."}
    try:
        client = await ShopeeClient.from_db(db, ids[0], app="ams")
    except Exception as e:  # noqa: BLE001
        return {"terhubung": False, "pesan": str(e)[:200]}
    hasil: dict = {"terhubung": True, "galat": {}}
    async with client:
        try:
            d = await client._get("/api/v2/ams/get_performance_data_update_time", {"marker_type": "AmsMarker"})
            terakhir = ((d or {}).get("response") or {}).get("last_report_date")
        except Exception as e:  # noqa: BLE001
            terakhir, hasil["galat"]["waktu"] = None, str(e)[:200]
        hasil["data_sampai"] = terakhir
        akhir = datetime.strptime(terakhir, "%Y-%m-%d") if terakhir else datetime.now() - timedelta(days=2)
        mulai = akhir - timedelta(days=29)
        try:
            d = await client._get("/api/v2/ams/get_shop_performance", {
                "period_type": "Last30d", "order_type": "ConfirmedOrder",
                "start_date": mulai.strftime("%Y%m%d"), "end_date": akhir.strftime("%Y%m%d")})
            hasil["kinerja"] = rapikan_kinerja((d or {}).get("response") or {})
        except Exception as e:  # noqa: BLE001
            hasil["galat"]["kinerja"] = str(e)[:200]
        try:
            d = await client._get("/api/v2/ams/get_recommended_affiliate_list", {"page_no": 1, "page_size": 20})
            hasil["kreator"] = [rapikan_kreator(a) for a in ((d or {}).get("response") or {}).get("affiliate_list") or []]
        except Exception as e:  # noqa: BLE001
            hasil["galat"]["kreator"] = str(e)[:200]
        try:
            d = await client._get("/api/v2/ams/get_open_campaign_added_product", {"page_no": 1, "page_size": 50})
            hasil["produk"] = [rapikan_produk(p) for p in ((d or {}).get("response") or {}).get("item_list") or []]
        except Exception as e:  # noqa: BLE001
            hasil["galat"]["produk"] = str(e)[:200]
    return hasil
