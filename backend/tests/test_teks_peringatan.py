"""Owner-facing alert text: plain Indonesian, no '--' signature, no dashes, no English months."""
import re
from datetime import date, datetime, timezone
from types import SimpleNamespace

from services import alarm_rugi, iklan_otomatis, shopee_undangan, sku_baru, supabase_usage, token_refresh
from services.teks_id import tanggal

_POLA_BURUK = re.compile(r"--|—|–|\b(Dec|Oct|May|Aug)\b")


def _semua_teks():
    t = datetime(2026, 12, 19, 11, 30, tzinfo=timezone.utc)
    baris = [SimpleNamespace(marketplace="lazada", shop_id="4006", shop_name="ID67", expires_at=t, refresh_expires_at=t)]
    yield token_refresh.teks_koneksi_putus(baris)
    yield token_refresh.teks_segera_putus(baris)
    yield token_refresh.teks_refresh_gagal([{"marketplace": "lazada", "shop": "ID67", "expires_at": t}])
    yield alarm_rugi.pesan([{"tingkat": "bawah_impas", "marketplace": "shopee", "sku": "freesia-ivory", "order_id": "1",
                             "unit": 99000, "hpp": 96000, "impas": 120000}])
    yield "\n".join(supabase_usage.peringatan({"db_mb": 450, "disk_persen": 85, "galat": "HTTP 401",
                                               "egress": {"gb": 3, "proyeksi_gb": 6}}))
    yield iklan_otomatis.teks_saldo_habis([{"nama": "TOKO CONTOH Magnolia | Kemeja Brokat", "berjalan": True, "biaya": 0},
                                           {"nama": "TOKO CONTOH Oleander | Mukena", "berjalan": True, "biaya": 0}])
    galat = "Shopee API error [/api/v2/ams/create_new_targeted_campaign]: error_business — The minimum commission rate limit was not passed."
    yield shopee_undangan.teks_gagal({"galat": galat, "dikirim": {"item_list": [{"rate": 10}]}})
    yield shopee_undangan.teks_gagal({"galat": "Shopee API error [/x]: error_param — something else"})
    yield sku_baru.pesan([{"nama": "Azalea", "pcs": 14, "pertama": t, "sku": {"Azalea-Maho-110"}, "mp": {"tiktok"}}])


def test_alert_text_reads_like_a_person_wrote_it():
    for teks in _semua_teks():
        assert not _POLA_BURUK.search(teks), teks


def test_tanggal_indonesia():
    assert tanggal(date(2026, 12, 6)) == "6 Des 2026"
    assert tanggal(datetime(2026, 12, 6, 16, 5, tzinfo=timezone.utc), jam=True) == "6 Des 2026 pukul 23.05 WIB"
    assert tanggal("2026-12-14", tahun=False) == "14 Des"


def test_weekly_audit_email_only_when_something_needs_a_look():
    from services.audit_mingguan import teks_polos
    assert teks_polos({"cek": [{"status": "ok", "judul": "Sinkron"}]}) is None
    teks = teks_polos({"cek": [{"status": "ok", "judul": "Sinkron"},
                               {"status": "peringatan", "judul": "*Settlement* telat", "nilai": "12", "catatan": "cek — TikTok"}]})
    assert "1 hal yang perlu dicek dari 2 pemeriksaan" in teks
    assert not _POLA_BURUK.search(teks) and "*" not in teks


def test_ads_balance_alert_only_when_ads_are_meant_to_run():
    from services.iklan_otomatis import teks_saldo_habis
    assert teks_saldo_habis([{"nama": "TOKO CONTOH Freesia | Dress", "berjalan": False, "biaya": 0}]) is None
    teks = teks_saldo_habis([{"nama": "TOKO CONTOH Magnolia | Kemeja", "berjalan": True, "biaya": 12500},
                             {"nama": "TOKO CONTOH Oleander | Mukena", "berjalan": True, "biaya": 0}])
    assert "tidak tayang: Magnolia, Oleander." in teks and "Rp12.500" in teks
