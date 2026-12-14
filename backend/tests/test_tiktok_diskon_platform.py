from services.tiktok_client import TikTokOrder, TikTokSettlement
from services.tiktok_sync import _gabung_per_sku, _order_to_rows


def _order(line_items):
    return TikTokOrder(
        order_id="1", order_status="AWAITING_SHIPMENT", create_time=1762700000, update_time=1762700000,
        buyer_username="u", total_amount=0, payment_method="COD", fulfillment_type="", shipping_provider="",
        tracking_number="", cancel_reason="", cancel_by="", recipient_name="", recipient_phone="",
        province="", city="", district="", zipcode="", detail_address="", sku_list=line_items, raw={},
    )


LI = {"sku_id": "A", "seller_sku": "Seruni-Hitam", "sale_price": "40000", "platform_discount": "66000"}


def test_dua_unit_sku_sama_digabung():
    g = _gabung_per_sku([LI, dict(LI), {"sku_id": "B", "sale_price": "10000"}])
    a = next(x for x in g if x["sku_id"] == "A")
    assert len(g) == 2 and a["quantity"] == 2 and a["_net"] == 80000 and a["_pd"] == 132000


def test_belum_cair_simpan_diskon_platform_item():
    rows = _order_to_rows(_order([LI]), None)
    assert rows[0]["settlement_status"] == "belum_turun"
    assert rows[0]["net_sales"] == 40000
    assert rows[0]["platform_discounts"] == 66000


def test_sudah_cair_pakai_diskon_statement():
    s = TikTokSettlement(settlement_id="s", order_id="1", settlement_time=1762800000, settlement_amount=50000,
                         total_fees=-56000, platform_commission=-40000, affiliate_commission=-16000,
                         platform_discount=65000)
    rows = _order_to_rows(_order([LI]), s)
    assert rows[0]["settlement_status"] == "lunas" and rows[0]["platform_discounts"] == 65000
