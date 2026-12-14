"""Alarm Telegram saat pesanan BARU terjual di bawah modal.

Kasus nyata 22 Nov 2026: campaign TikTok "Voucher Boost" memotong Melati dari Rp700.000 ke Rp193.011
(HPP Rp198.000) sejak Oktober tanpa ada yang tahu. Harga listing terlihat normal; yang rugi hanya
terlihat di `net_sales` pesanan (harga setelah potongan penjual). Dua tingkat:
- di bawah HPP: pasti rugi sebelum fee, selalu dikabari;
- di bawah titik impas (HPP + fee): rugi setelah fee, kecuali produk cuci gudang yang disengaja.
Daftar "sudah dikabari" disimpan di memori (pitfall #12); putaran pertama setelah server menyala hanya
menanam daftar supaya pesanan lama tidak dikabari ulang.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.settings import settings
from models.models import CleanSales
from services.hpp_lookup import get_hpp_bulk
from services.shopee_promo import titik_impas
from services.hpp_lookup import tanggal_hpp

JENDELA_JAM = 6
_DIKABARI: set[str] = set()
_SUDAH_TANAM = [False]


def nilai(unit: float, hpp: float | None, impas: float | None, abaikan_impas: bool) -> str | None:
    if not hpp or unit <= 0:
        return None
    if unit < hpp:
        return "bawah_hpp"
    if impas and unit < impas and not abaikan_impas:
        return "bawah_impas"
    return None


def _abaikan(sku: str) -> bool:
    daftar = [x.strip().lower() for x in (settings.ALARM_RUGI_ABAIKAN or "").split(",") if x.strip()]
    s = (sku or "").lower()
    return any(s.startswith(x) for x in daftar)


async def periksa(db: AsyncSession) -> list[dict]:
    sejak = datetime.now(timezone.utc) - timedelta(hours=JENDELA_JAM)
    rows = (await db.execute(
        select(CleanSales.order_item_key, CleanSales.order_id, CleanSales.marketplace, CleanSales.seller_sku,
               CleanSales.quantity, CleanSales.net_sales, CleanSales.paid_time)
        .where(CleanSales.paid_time >= sejak, CleanSales.is_fake_order.is_not(True),
               CleanSales.settlement_status != "dibatalkan", CleanSales.net_sales > 0)
    )).all()
    baru = [r for r in rows if r.order_item_key not in _DIKABARI]
    if not _SUDAH_TANAM[0]:
        _DIKABARI.update(r.order_item_key for r in rows)
        _SUDAH_TANAM[0] = True
        return []
    per_mp = defaultdict(list)
    for r in baru:
        per_mp[r.marketplace].append(r)
    temuan = []
    for mp, daftar in per_mp.items():
        hpp = await get_hpp_bulk(db, [(str(r.seller_sku).strip(), tanggal_hpp(r.paid_time)) for r in daftar], mp)
        for r in daftar:
            _DIKABARI.add(r.order_item_key)
            h = hpp.get((str(r.seller_sku).strip(), tanggal_hpp(r.paid_time)))
            unit = float(r.net_sales) / max(int(r.quantity or 1), 1)
            impas = titik_impas(h, mp)
            tingkat = nilai(unit, h, impas, _abaikan(r.seller_sku))
            if tingkat:
                temuan.append({"tingkat": tingkat, "marketplace": mp, "sku": r.seller_sku, "order_id": r.order_id,
                               "unit": round(unit), "hpp": round(h), "impas": round(impas or 0)})
    if len(_DIKABARI) > 5000:
        _DIKABARI.clear()
        _DIKABARI.update(r.order_item_key for r in rows)
    return temuan


def pesan(temuan: list[dict]) -> str:
    rp = lambda x: f"Rp{x:,.0f}".replace(",", ".")  # noqa: E731
    from services.teks_id import mp
    baris = []
    for t in temuan[:10]:
        sebab = "di bawah modal" if t["tingkat"] == "bawah_hpp" else "rugi setelah potongan marketplace"
        baris.append(f"• {t['sku']} ({mp(t['marketplace'])}) terjual {rp(t['unit'])}, {sebab} "
                     f"(HPP {rp(t['hpp'])}, titik impas {rp(t['impas'])})")
    lagi = f"\nDan {len(temuan) - 10} pesanan lainnya." if len(temuan) > 10 else ""
    return ("Ada pesanan baru yang terjual rugi:\n" + "\n".join(baris) + lagi
            + "\n\nCek campaign, voucher, atau diskon yang sedang menempel di produk itu.")
