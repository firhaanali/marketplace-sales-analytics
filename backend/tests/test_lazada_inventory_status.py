from services.lazada_inventory import status_sku


def test_inactive_or_suspended_product_overrides_active_sku_status():
    assert status_sku({"status": "InActive"}, {"Status": "active"}) == "InActive"
    assert status_sku({"status": "Suspended"}, {"Status": "active"}) == "Suspended"


def test_active_product_keeps_sku_status():
    assert status_sku({"status": "Active"}, {"Status": "active"}) == "active"
    assert status_sku({"status": "Active"}, {"Status": "inactive"}) == "inactive"
    assert status_sku({}, {"Status": "active"}) == "active"
