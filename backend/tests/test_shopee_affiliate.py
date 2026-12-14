import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.shopee_affiliate import rapikan_kinerja, rapikan_kreator, rapikan_produk  # noqa: E402


def test_kinerja_dari_balasan_nyata():
    k = rapikan_kinerja({"sales": "927727", "gross_item_sold": 4, "orders": 4, "clicks": 363,
                         "est_commission": "46386.35", "roi": "20.0", "total_buyers": 4, "new_buyers": 4,
                         "fetched_date_range": "20261023-20261121"})
    assert k["penjualan"] == 927727.0 and k["komisi"] == 46386.35 and k["roi"] == 20.0 and k["klik"] == 363


def test_kreator_dan_produk():
    a = rapikan_kreator({"affiliate_id": 1, "affiliate_name": "Diudara", "user_name": "diudara.collective",
                         "popular_social_media": {"platform": "facebook", "follower_count": 118},
                         "social_medias": [{"platform": "shopee_video", "follower_count": 50}]})
    assert a["pengikut"] == 118 and a["medsos"][0]["platform"] == "shopee_video"
    p = rapikan_produk({"item_id": 5, "item_name": "Bakung", "commission_rate": 10, "campaign_status": "Ongoing"})
    assert p["komisi_pct"] == 10 and p["status"] == "Ongoing"


def test_rapikan_kreator_foto_dan_rentang():
    a = rapikan_kreator({"affiliate_id": 1, "affiliate_name": "Dwintana", "portrait_url": "id-111-abc",
                         "total_click": "81000", "order_range": [1000, 2000], "gmv_range": [50000000, 200000000],
                         "top_popular_contents": [{"cover_url": "https://x/c.jpg", "view_count": 806}]})
    assert a["foto"] == "https://down-id.img.susercontent.com/file/id-111-abc"
    assert a["klik"] == 81000 and a["pesanan"] == [1000, 2000] and a["gmv"] == [50000000, 200000000]
    assert a["konten"][0]["tayang"] == 806
