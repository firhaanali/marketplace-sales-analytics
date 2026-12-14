from services.key_helpers import kunci_lama_ke_baru


def _row(order, sku, sku_id):
    return {"order_id": order, "seller_sku": sku, "tiktok_sku_id": sku_id,
            "order_item_key": f"{order}_{sku_id}"}


def test_peta_kunci_manual_ke_api():
    rows = [_row("1", "A", "11"), _row("1", "B", "12")]
    assert kunci_lama_ke_baru(rows) == {"1__A": "1_11", "1__B": "1_12"}


def test_ambigu_dilewati():
    rows = [_row("1", "A", "11"), _row("1", "A", "12")]
    assert kunci_lama_ke_baru(rows) == {}


def test_tanpa_sku_id_dilewati():
    assert kunci_lama_ke_baru([_row("1", "A", None)]) == {}
