from datetime import datetime, timedelta, timezone

from services.agenda_harian import baru_dinilai, pilih, tahan, teks
from services.aksi_komisi_kreator import (batas_margin, dikecualikan, jual_per_produk, komisi_baru, naik_tingkat,
                                          rencana_kreator, susun_ringkasan)
from services.hasil_aksi import bobot_jenis


def _sku(u, pid, q, harga, komisi, jenis="LIVE", retur=False):
    return {"creator_username": u, "product_id": pid, "quantity": q, "price": {"amount": str(harga)},
            "estimated_paid_commission": {"amount": str(komisi)}, "content_type": jenis, "fully_return": retur}


def test_tingkat_dan_batas_margin():
    assert not naik_tingkat(49) and naik_tingkat(50)
    # harga 100rb, fee 20%, HPP 50rb -> margin 30% before commission, 10% kept -> room 20%
    assert round(batas_margin(100_000, 50_000, 0.20), 6) == 20.0
    assert batas_margin(None, 50_000, 0.2) is None
    assert komisi_baru(10.0, 20.0) == 15.0
    assert komisi_baru(10.0, 12.5) == 12.0
    assert komisi_baru(10.0, 10.8) is None
    assert komisi_baru(15.0, 40.0) is None
    assert dikecualikan("Kreator_satu") and not dikecualikan("ka_ve123")


def test_jual_per_produk_buang_linkshare_retur_dan_lama():
    t = int(datetime.now(timezone.utc).timestamp())
    orders = [
        {"create_time": t, "skus": [_sku("Noni", "p1", 2, 100_000, 24_000)]},
        {"create_time": t, "skus": [_sku("noni", "p1", 1, 100_000, 12_000, jenis="VIDEO")]},
        {"create_time": t, "skus": [_sku("shopbackid", "p1", 5, 100_000, 5_000, jenis="LINKSHARE")]},
        {"create_time": t, "skus": [_sku("noni", "p2", 4, 50_000, 0, retur=True)]},
        {"create_time": t - 40 * 86400, "skus": [_sku("noni", "p1", 9, 100_000, 0)]},
    ]
    per = jual_per_produk(orders, t - 30 * 86400)
    assert set(per) == {"noni"}
    k = per["noni"]
    assert k["pcs"] == 3 and k["live"] == 2
    assert k["produk"]["p1"]["omzet"] == 300_000 and k["produk"]["p1"]["komisi"] == 36_000


def test_rencana_kreator_stok_dan_margin():
    k = {"username": "noni", "pcs": 60, "live": 60, "produk": {
        "p1": {"pcs": 30, "omzet": 3_000_000, "komisi": 300_000},
        "p2": {"pcs": 6, "omzet": 600_000, "komisi": 60_000},
        "p3": {"pcs": 4, "omzet": 400_000, "komisi": 40_000}}}
    ekonomi = {"p1": {"stok": 50, "harga": 100_000, "hpp": 50_000, "nama": "Aster"},
               "p2": {"stok": 3, "harga": 100_000, "hpp": 50_000, "nama": "Freesia"},
               "p3": {"stok": 50, "harga": 100_000, "hpp": 69_000, "nama": "Jasmin"}}
    produk, lewat = rencana_kreator(k, ekonomi, 0.20, 10)
    assert [p["product_id"] for p in produk] == ["p1"]
    assert produk[0]["komisi_sekarang_pct"] == 10.0 and produk[0]["komisi_pct"] == 15.0
    assert produk[0]["biaya_tambahan_bulan"] == 150_000
    assert any("stok 3" in x for x in lewat) and any("margin" in x for x in lewat)
    teks_usulan = susun_ringkasan({"username": "noni", "pcs_30": 60, "live_pct": 100, "produk": produk,
                                   "biaya_tambahan_bulan": 150_000})
    assert "10%→15%" in teks_usulan and "Rp150.000" in teks_usulan


def test_bobot_jenis_arah_harga():
    aksi = [{"jenis": "harga", "arah": "naik", "verdict": "datar"},
            {"jenis": "harga", "arah": "naik", "verdict": "turun"},
            {"jenis": "harga", "arah": "turun", "verdict": "naik"},
            {"jenis": "komisi", "verdict": "datar"},
            {"jenis": "harga", "arah": "naik", "verdict": "tidak_laku"}]
    b = bobot_jenis(aksi)
    assert b["harga_shopee"] == {"berhasil": 1, "gagal": 1, "skor": 0.5}
    assert b["harga_tiktok"]["berhasil"] == 1 and b["harga_tiktok"]["skor"] == 0.67
    assert b["komisi_kreator_tiktok"]["gagal"] == 1


def test_pilih_tahan_jenis_yang_sering_gagal():
    kandidat = {"harga_shopee": [{"jenis": "harga_shopee", "target": "A", "ringkasan": "a"}],
                "harga_tiktok": [{"jenis": "harga_tiktok", "target": "B", "ringkasan": "b"}],
                "komisi_kreator_tiktok": [{"jenis": "komisi_kreator_tiktok", "target": "c", "ringkasan": "c"}]}
    bobot = {"harga_shopee": {"berhasil": 0, "gagal": 4, "skor": 0.17},
             "harga_tiktok": {"berhasil": 0, "gagal": 0, "skor": 0.5},
             "komisi_kreator_tiktok": {"berhasil": 3, "gagal": 0, "skor": 0.8}}
    dipilih, ditahan = pilih(kandidat, bobot)
    assert [p["jenis"] for p in dipilih] == ["komisi_kreator_tiktok", "harga_tiktok"]
    assert [d["jenis"] for d in ditahan] == ["harga_shopee"]
    assert not tahan({"berhasil": 0, "gagal": 2, "skor": 0.25})


def test_teks_kosong_dan_baru_dinilai():
    kosong = {"tanggal": "2026-11-27", "menunggu": [], "restock": [], "dipilih": [], "ditahan": [],
              "baru_dinilai": [], "undangan": {"total": 0, "menjual": []}, "dibuat": []}
    assert teks(kosong) is None
    isi = {**kosong, "restock": [{"produk": "Aster", "stok": 4, "hari_tersisa": 2.0, "pesan": 30}],
           "ditahan": [{"jenis": "harga_shopee", "berhasil": 0, "gagal": 3, "jumlah": 2}]}
    t = teks(isi)
    assert "Agenda hari ini 27/11" in t and "Aster: stok 4" in t and "3 dari 3 aksi serupa gagal" in t
    now = datetime.now(timezone.utc)
    assert baru_dinilai({"waktu": (now - timedelta(days=7, hours=3)).isoformat()}, now)
    assert not baru_dinilai({"waktu": (now - timedelta(days=9)).isoformat()}, now)


def test_harga_lazada_gerbang():
    from services.aksi_harga_lazada import bulatkan_turun, evaluasi
    assert bulatkan_turun(199_900) == 199_900 and bulatkan_turun(179_910) == 179_900
    ok, _ = evaluasi(179_900, 259_000, 199_900, 99_000, 5)
    assert ok
    assert "impas" in evaluasi(125_000, 259_000, 199_900, 110_000, 5)[1]
    assert "stok" in evaluasi(179_900, 259_000, 199_900, 99_000, 0)[1]
    assert "margin" in evaluasi(125_000, 259_000, 199_900, 100_000, 5)[1]
    assert "HPP" in evaluasi(179_900, 259_000, 199_900, None, 5)[1]
    assert "melebihi" in evaluasi(110_000, 259_000, 199_900, 50_000, 5)[1]
    assert "tidak lebih rendah" in evaluasi(199_900, 259_000, 199_900, 99_000, 5)[1]
    assert "basi" in evaluasi(179_900, 259_000, 199_900, 99_000, 5, harga_tampil_usul=229_900)[1]


def test_bobot_turun_harga_berlaku_untuk_lazada():
    b = bobot_jenis([{"jenis": "harga", "arah": "turun", "verdict": "naik", "marketplace": "lazada"}])
    assert b["harga_lazada"] == b["harga_tiktok"] == {"berhasil": 1, "gagal": 0, "skor": 0.67}


def test_ringkasan_lazada_satu_usulan_per_produk():
    from services.aksi_harga_lazada import produk_dari, susun_ringkasan
    it = lambda w, hpp: {"seller_sku": f"Aster-{w}", "harga_tampil_usul": 129_900, "harga_diskon": 109_900,  # noqa: E731
                         "harga_normal_usul": 300_000, "hpp_usul": hpp}
    t = susun_ringkasan("Aster", {"produk": "aster", "items": [it("Beige", 53_000), it("Mahogany", 55_000)]},
                        "Lebih mahal dari TikTok.")
    assert "(2 SKU: Beige, Mahogany)" in t and "Rp129.900 → Rp109.900" in t
    assert "HPP Rp53.000–Rp55.000, sisa terendah ±Rp36.217/pcs" in t
    assert produk_dari("Aster-Beige") == "aster"


def test_judul_berubah_hanya_perubahan_nyata():
    from services.tiktok_inventory import judul_berubah
    lama = {"p1": "TOKO CONTOH Flamboyan | Rok Panjang", "p2": "TOKO CONTOH Nigella", "p3": ""}
    baru = [{"tiktok_product_id": "p1", "product_name": "Rok Panjang Wanita Muslim - TOKO CONTOH Flamboyan"},
            {"tiktok_product_id": "p1", "product_name": "Rok Panjang Wanita Muslim - TOKO CONTOH Flamboyan"},
            {"tiktok_product_id": "p2", "product_name": "TOKO CONTOH Nigella"},
            {"tiktok_product_id": "p3", "product_name": "Baru"},
            {"tiktok_product_id": "p4", "product_name": ""}]
    assert judul_berubah(lama, baru) == [("p1", "TOKO CONTOH Flamboyan | Rok Panjang",
                                          "Rok Panjang Wanita Muslim - TOKO CONTOH Flamboyan")]


def test_kemajuan_listing_dan_nama_pendek():
    from services.agenda_harian import kemajuan_listing, nama_pendek
    assert nama_pendek('TOKO CONTOH "Lavender" Pants Linen Angel') == "Lavender"
    assert nama_pendek("TOKO CONTOH Nerine | Dress Panjang") == "Nerine"
    assert nama_pendek("TOKO CONTOH LOLA x JOOL | Rok Panjang") == "LOLA x JOOL"
    lama = {"p1": ["MAIN_IMG_NUMBER_LESS_THAN_FIVE", "SEO_DIAGNOSTIC_ITEM"], "p2": ["SEO_DIAGNOSTIC_ITEM"]}
    sekarang = {"p1": ["MAIN_IMG_NUMBER_LESS_THAN_FIVE"]}
    assert kemajuan_listing(lama, sekarang, {"p1": "Flamboyan"}) == [{"produk": "Flamboyan", "masalah": "judul kurang kata kunci"}]


def test_teks_ringkasan_listing_hanya_senin():
    base = {"menunggu": [], "restock": [], "dipilih": [], "ditahan": [], "baru_dinilai": [],
            "undangan": {"total": 0, "menjual": []}, "dibuat": [],
            "listing": {"perlu": 34, "per_kode": {"judul kurang kata kunci": 20, "foto < 5": 15}, "selesai": []}}
    assert teks({**base, "tanggal": "2026-11-27"}) is None
    t = teks({**base, "tanggal": "2026-11-30"})
    assert "perlu perbaikan: 34 produk (judul kurang kata kunci 20, foto < 5 15)" in t
    t2 = teks({**base, "tanggal": "2026-11-27", "listing": {**base["listing"],
               "selesai": [{"produk": "Flamboyan", "masalah": "judul kurang kata kunci"}]}})
    assert "Listing yang baru beres: Flamboyan (judul kurang kata kunci)" in t2
