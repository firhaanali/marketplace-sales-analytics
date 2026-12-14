import httpx
from sqlalchemy.exc import IntegrityError

from services.galat import pesan_galat


def test_marketplace_message_passes_through():
    e = RuntimeError("Shopee API error [/api/v2/x]: error_param — harga terlalu rendah")
    assert pesan_galat(e) == str(e)


def test_database_error_hides_sql_and_values():
    e = IntegrityError("INSERT INTO clean_sales (buyer_username) VALUES (%s)", {"buyer_username": "budi"}, Exception("dup"))
    teks = pesan_galat(e)
    assert "budi" not in teks and "INSERT" not in teks
    assert teks.startswith("Kesalahan database (ref ")


def test_http_status_error_drops_query_string():
    req = httpx.Request("GET", "https://partner.shopeemobile.com/api/v2/x?access_token=RAHASIA&sign=abc")
    e = httpx.HTTPStatusError("boom", request=req, response=httpx.Response(403, request=req))
    teks = pesan_galat(e)
    assert "RAHASIA" not in teks and teks == "HTTP 403 GET /api/v2/x"
