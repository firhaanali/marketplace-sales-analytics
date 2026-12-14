import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.return_sync import _dari_lazada  # noqa: E402


def test_dari_lazada_bentuk_probe_nyata():
    # Bentuk persis dari probe 24 Nov 2026 (satu retur Freesia, sudah refund).
    d = {"reverse_order_id": 1000000000000009, "trade_order_id": 2000000000000010, "shipping_type": "DROP_OFF",
         "reverse_order_lines": [{"return_order_line_gmt_create": 1780743906, "return_order_line_gmt_modified": 1781536270,
                                  "reason_text": "Produk tidak berfungsi/tidak bisa digunakan", "reason_code": 120000002,
                                  "seller_sku_id": "Freesia-Frappuccino-One Size", "reverse_status": "REFUND_SUCCESS",
                                  "refund_amount": 17857100, "is_dispute": False}]}
    b = _dari_lazada(d)
    assert b["return_sn"] == "1000000000000009" and b["order_id"] == "2000000000000010"
    assert b["refund_amount"] == 178571.0 and b["status"] == "REFUND_SUCCESS"
    assert b["product_name"] == "Freesia-Frappuccino-One Size" and b["create_time"].year == 2026
