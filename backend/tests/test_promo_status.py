import time

from services.tiktok_client import TikTokPromotion
from services.tiktok_promotion_sync import _promo_to_dict


def _promo(status: str) -> TikTokPromotion:
    now = int(time.time())
    return TikTokPromotion(
        external_id="1", title="SmartAuto_FixPrice_x", promotion_type="FIXED_PRICE",
        status=status, begin_time=now - 3600, end_time=now + 86400,
        discount_pct=None, discount_amount=None, min_spend=None, quota=None,
    )


def test_deactivated_promo_dimatikan():
    assert _promo_to_dict(_promo("DEACTIVATED"))["is_active"] is False


def test_ongoing_dan_upcoming_tetap_aktif():
    assert _promo_to_dict(_promo("ONGOING"))["is_active"] is True
    assert _promo_to_dict(_promo("UPCOMING"))["is_active"] is True
