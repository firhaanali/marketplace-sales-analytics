from datetime import date, datetime, timezone

import pandas as pd

from services.hpp_lookup import tanggal_hpp
from services.joiner import join_with_hpp


def test_paid_early_morning_wib_uses_that_wib_day():
    # 10 Dec 01:30 WIB = 9 Dec 18:30 UTC: the HPP that starts on 10 Dec must apply.
    assert tanggal_hpp(datetime(2026, 12, 9, 18, 30, tzinfo=timezone.utc)) == date(2026, 12, 10)
    assert tanggal_hpp(pd.Timestamp("2026-12-09 18:30", tz="UTC")) == date(2026, 12, 10)


def test_naive_time_is_already_wib():
    assert tanggal_hpp(datetime(2026, 12, 10, 1, 30)) == date(2026, 12, 10)


def test_joiner_uses_the_same_key_as_the_lookup():
    df = pd.DataFrame([{"seller_sku": "aster-nude", "paid_time": pd.Timestamp("2026-12-09 18:30", tz="UTC")}])
    hpp = {("aster-nude", date(2026, 12, 10)): 55000.0, ("aster-nude", date(2026, 12, 9)): 53000.0}
    assert join_with_hpp(df, hpp)["hpp_per_unit"].iloc[0] == 55000.0


def test_sync_month_is_the_wib_month():
    from services import shopee_sync, tiktok_sync
    # 1 Dec 2026 03:00 WIB = 30 Nov 20:00 UTC: Seller Center counts it in December.
    ts = int(datetime(2026, 11, 30, 20, 0, tzinfo=timezone.utc).timestamp())
    assert tiktok_sync._bulan(ts) == "2026-12"
    assert shopee_sync._bulan(ts) == "2026-12"
