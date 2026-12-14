import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.alarm_rugi import nilai, pesan  # noqa: E402


def test_melati_campaign_di_bawah_hpp():
    assert nilai(173710, 198000, 295000, abaikan_impas=False) == "bawah_hpp"


def test_bawah_hpp_tetap_dikabari_walau_produk_cuci_gudang():
    assert nilai(70000, 80000, 120000, abaikan_impas=True) == "bawah_hpp"


def test_rugi_setelah_fee_dikecualikan_untuk_cuci_gudang():
    assert nilai(87900, 80000, 120000, abaikan_impas=True) is None
    assert nilai(87900, 80000, 120000, abaikan_impas=False) == "bawah_impas"


def test_untung_atau_tanpa_hpp_tidak_dikabari():
    assert nilai(400000, 198000, 295000, abaikan_impas=False) is None
    assert nilai(100000, None, None, abaikan_impas=False) is None


def test_pesan_memuat_angka_dan_tanpa_tanda_pisah():
    t = pesan([{"tingkat": "bawah_hpp", "marketplace": "tiktok", "sku": "Melati-White-120", "order_id": "1",
                "unit": 173710, "hpp": 198000, "impas": 295522}])
    assert "Rp173.710" in t and "di bawah modal" in t and "TikTok" in t and "—" not in t
