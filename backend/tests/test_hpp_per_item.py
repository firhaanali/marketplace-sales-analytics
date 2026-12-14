import asyncio
from datetime import date, datetime, timezone
from types import SimpleNamespace

from services import hpp_lookup


def test_hpp_per_item_uses_sale_date_per_marketplace(monkeypatch):
    calls = []

    async def palsu(db, pasangan, marketplace=None):
        calls.append(marketplace)
        # 55,000 from 10 Dec, 53,000 before — what get_hpp_bulk resolves from master_hpp_history.
        return {(s, t): (55000 if t >= date(2026, 12, 10) else 53000) for s, t in pasangan}

    monkeypatch.setattr(hpp_lookup, "get_hpp_bulk", palsu)
    lama = SimpleNamespace(marketplace="tiktok", seller_sku="Aster-Beige ",
                           paid_time=datetime(2026, 11, 27, 5, tzinfo=timezone.utc))
    baru = SimpleNamespace(marketplace="shopee", seller_sku="Aster-Beige",
                           paid_time=datetime(2026, 12, 11, 5, tzinfo=timezone.utc))
    tanpa_sku = SimpleNamespace(marketplace="tiktok", seller_sku=None, paid_time=None)

    hasil = asyncio.run(hpp_lookup.hpp_per_item(None, [lama, baru, tanpa_sku]))

    assert hasil[("tiktok", "Aster-Beige", date(2026, 11, 27))] == 53000
    assert hasil[("shopee", "Aster-Beige", date(2026, 12, 11))] == 55000
    assert len(hasil) == 2
    assert sorted(calls) == ["shopee", "tiktok"]


def test_tanggal_hpp_unpaid_uses_today_wib():
    from datetime import timedelta
    assert hpp_lookup.tanggal_hpp(None) == datetime.now(timezone(timedelta(hours=7))).date()
    # 23:00 UTC on 9 Dec is 06:00 WIB on 10 Dec.
    assert hpp_lookup.tanggal_hpp(datetime(2026, 12, 9, 23, tzinfo=timezone.utc)) == date(2026, 12, 10)
