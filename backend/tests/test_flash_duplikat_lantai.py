"""R6: duplikat flash sale TikTok tidak menyalin harga di bawah lantai / tanpa HPP."""
from services.tiktok_flash import saring_lantai


def test_saring_lantai():
    products = [{"id": "P1", "skus": [{"id": "S1", "activity_price_amount": "120000"},
                                      {"id": "S2", "activity_price_amount": "90000"}]},
                {"id": "P2", "skus": [{"id": "S3", "activity_price_amount": "150000"}]}]
    info = {"S1": ("Ixora-Black", 70_000, "normal"), "S2": ("Ixora-Navy", 70_000, "normal"),
            "S3": ("Yarrow-Hitam", None, "mati")}
    keluar, dibuang = saring_lantai(products, info, lambda hpp, tier: hpp / 0.57)
    assert keluar == []
    assert {d["sku_id"]: d["alasan"] for d in dibuang} == {
        "S1": "di bawah lantai harga", "S2": "di bawah lantai harga", "S3": "HPP belum diisi"}


def test_saring_lantai_mempertahankan_yang_aman():
    products = [{"id": "P1", "skus": [{"id": "S1", "activity_price_amount": "150000"},
                                      {"id": "S2", "activity_price_amount": "90000"}]}]
    info = {"S1": ("A", 70_000, "normal"), "S2": ("B", 70_000, "normal")}
    keluar, dibuang = saring_lantai(products, info, lambda hpp, tier: hpp / 0.57)
    assert [s["id"] for s in keluar[0]["skus"]] == ["S1"] and dibuang[0]["sku_id"] == "S2"
