from services.voucher_rekomendasi import jenis_voucher, pct_produk, peran, susun, tier_harga, v_maks

PEL = {"porsi_baru": 0.8, "porsi_berulang": 0.2, "porsi_umum": 0.4}


def _p(nama, harga, hpp, rasio=0.78, kec=10, stok=50, unit=30):
    return {"produk": nama, "unit": unit, "harga": harga, "hpp": hpp, "rasio": rasio, "kecepatan": kec, "stok": stok}


def test_v_maks_menjaga_margin_10_persen():
    vm = v_maks(160_000, 93_000, 0.778)
    net = 160_000 * (1 - vm)
    assert abs((net * 0.778 - 93_000) / net - 0.10) < 1e-6


def test_tier_dan_peran():
    assert [tier_harga(x) for x in (250_000, 150_000, 99_000)] == ["premium", "menengah", "hemat"]
    assert peran(20, 1000, 5) == "laris" and peran(2, 1000, 5) == "lambat"
    assert peran(20, -1, 5) == "rugi" and peran(20, 1000, 0) == "habis"


def test_produk_rugi_dan_habis_tidak_diikutkan():
    assert pct_produk(0.3, "menengah", "baru", "rugi") == 0
    assert pct_produk(0.3, "menengah", "baru", "habis") == 0


def test_plafon_dan_pembulatan_turun():
    assert pct_produk(0.35, "premium", "baru", "lambat") == 5.0
    assert pct_produk(0.10, "menengah", "umum", "lambat") == 3.5


def test_skema_mengeluarkan_produk_mepet_dan_rugi():
    hasil = susun([_p("Aman", 150_000, 70_000), _p("Mepet", 210_000, 136_000, 0.763), _p("Rugi", 80_000, 85_000, 0.69)], PEL, [])
    ikut = {(x["tier"], x["segmen"]): x for x in hasil["skema"]}
    assert "Aman" in ikut[("menengah", "baru")]["diikutkan"]
    assert any(d["produk"] == "Rugi" for d in ikut[("hemat", "baru")]["dikeluarkan"])
    assert ikut[("hemat", "baru")]["diikutkan"] == []


def test_anggaran_voucher_tidak_melebihi_batas_laba():
    hasil = susun([_p("Aman", 150_000, 70_000, kec=40)], PEL, [])
    for x in hasil["skema"]:
        if x.get("porsi_laba_dipakai_pct") is not None and x["kuota_30hari"] > 10:
            assert x["porsi_laba_dipakai_pct"] <= 15.5


def test_voucher_10_persen_ditandai_terlalu_besar_dan_segmen_kosong_dilaporkan():
    v = [{"id": 1, "nama": "Voucher 17/05 _smart", "diskon_pct": 10.0, "produk": ["Aster"], "kuota_penggunaan": 1000}]
    hasil = susun([_p("Aster", 101_675, 53_000, 0.643, kec=50)], PEL, v)
    assert hasil["voucher_aktif"][0]["status"] == "terlalu_besar"
    assert set(hasil["belum_ada"]) == {"baru", "berulang", "umum"} - {"umum"}


def test_jenis_voucher():
    assert jenis_voucher("Voucher pembeli baru dari penjual") == "baru"
    assert jenis_voucher("Voucher pembeli berulang") == "berulang"
    assert jenis_voucher("Voucher ulasan") == "pemicu"


def test_alat_voucher_dari_nama():
    from services.voucher_rekomendasi import alat_voucher
    assert alat_voucher("tiktok", "Voucher pembeli berulang 22/08/2026 _smar") == "pembeli_berulang"
    assert alat_voucher("tiktok", "Voucher ulasan 01/12/2025") == "ulasan"
    assert alat_voucher("tiktok", "Voucher Chat 01/12/2025") == "chat"
    assert alat_voucher("tiktok", "Voucher 17/05/2026 _smart") == "voucher"
    assert alat_voucher("shopee", "HEMAT ikuti toko") == "ikuti"
    assert alat_voucher("shopee", "Voucher Toko Nov") == "toko"
    assert alat_voucher("lazada", "Flexi Combo 2 pcs") == "flexi"


def test_per_alat_pemicu_pakai_voucher_umum_terkecil():
    from services.voucher_rekomendasi import per_alat
    skema = [
        {"segmen": "umum", "pct": 2.5, "nominal": 3500, "kuota_30hari": 20, "tier_label": "A",
         "diikutkan": ["Ixora"], "dikeluarkan": [{"produk": "Aster", "alasan": "x"}]},
        {"segmen": "umum", "pct": 3.0, "nominal": 6000, "kuota_30hari": 40, "tier_label": "B",
         "diikutkan": ["Yarrow"], "dikeluarkan": [{"produk": "Oleander", "alasan": "y"}]},
        {"segmen": "baru", "pct": 5.0, "nominal": 7500, "kuota_30hari": 30, "tier_label": "A",
         "diikutkan": ["Ixora"], "dikeluarkan": []},
    ]
    aktif = [{"nama": "Voucher pembeli berulang _smar", "alat": "pembeli_berulang", "smart": True}]
    hasil = {a["kode"]: a for a in per_alat("tiktok", skema, aktif)}
    assert hasil["ulasan"]["saran"][0]["nominal"] == 3500
    assert hasil["ulasan"]["saran"][0]["biaya_maks"] == 20 * 3500
    assert hasil["ulasan"]["saran"][0]["diikutkan"] == ["Ixora", "Yarrow"]
    assert [d["produk"] for d in hasil["ulasan"]["saran"][0]["dikeluarkan"]] == ["Aster", "Oleander"]
    assert [x["tier_label"] for x in hasil["pelanggan_baru"]["saran"]] == ["A"]
    assert len(hasil["pembeli_berulang"]["aktif"]) == 1 and len(hasil["super_growth"]["aktif"]) == 1


def test_tindakan_berurutan_dan_lengkap():
    from services.voucher_rekomendasi import tindakan
    v_smart = {"id": 1, "nama": "V berulang _smar", "status": "terlalu_besar", "smart": True, "tanpa_batas": True,
               "pct_efektif": 7, "batas_aman_pct": 4}
    v_tanpa = {"id": 2, "nama": "V ulasan", "status": "ok", "smart": False, "tanpa_batas": True,
               "pct_efektif": 1, "batas_aman_pct": 3}
    saran = [{"tier_label": "Seluruh toko", "pct": 2.5, "nominal": 3500, "min_belanja": 200000,
              "batas_per_pembeli": 1, "kuota_30hari": 20, "biaya_maks": 70000, "diikutkan": ["Ixora"]}]
    alat = [
        {"kode": "pembeli_berulang", "nama": "Voucher pembeli berulang", "sasaran": "berulang", "untuk": "",
         "saran": saran, "aktif": [v_smart]},
        {"kode": "ulasan", "nama": "Voucher ulasan", "sasaran": "pemicu", "untuk": "", "saran": saran, "aktif": [v_tanpa]},
        {"kode": "kode_promo", "nama": "Kode promo", "sasaran": "pemicu", "untuk": "", "saran": saran, "aktif": []},
        {"kode": "super_growth", "nama": "Program Super Growth Xtra", "sasaran": "platform", "untuk": "", "saran": [],
         "aktif": [v_smart]},
    ]
    t = tindakan(alat)
    assert [x["jenis"] for x in t] == ["matikan_smart", "kuota", "buat", "buat"]
    assert t[0]["voucher"][0]["nama"] == "V berulang _smar" and len(t[0]["voucher"]) == 1
    assert t[1]["kuota"] == 20
    buat = {x["alat"]: x for x in t if x["jenis"] == "buat"}
    assert buat["Voucher pembeli berulang"]["ganti"] is True and buat["Kode promo"]["ganti"] is False


_SARAN = [{"tier_label": "Menengah", "pct": 3.0, "nominal": 4500, "min_belanja": 200_000,
           "kuota_30hari": 20, "diikutkan": ["Ixora", "Yarrow"],
           "dikeluarkan": [{"produk": "Aster", "alasan": "sudah rugi/impas di harga laku"}]}]


def _v(**k):
    return {"id": 1, "nama": "Voucher Toko", "status": "ok", "pct_efektif": 2.5, "batas_aman_pct": 4.0,
            "tanpa_batas": False, "min_belanja": 200_000, "produk": ["Ixora", "Yarrow"], "smart": False, **k}


def test_voucher_sesuai_tanpa_catatan():
    from services.voucher_rekomendasi import nilai_voucher
    assert nilai_voucher(_v(), _SARAN) == {"penilaian": "sesuai", "catatan": []}


def test_voucher_tanpa_daftar_produk_hanya_disarankan_mengecualikan():
    from services.voucher_rekomendasi import nilai_voucher
    n = nilai_voucher(_v(produk=[]), _SARAN)
    assert n["penilaian"] == "bisa_ditingkatkan"
    c = {x["kode"]: x for x in n["catatan"]}
    assert [p["produk"] for p in c["produk_berisiko"]["produk"]] == ["Aster"]
    assert "belum_diikutkan" not in c


def test_voucher_memuat_produk_rugi_perlu_diperbaiki():
    from services.voucher_rekomendasi import nilai_voucher
    n = nilai_voucher(_v(produk=["Ixora", "Yarrow", "Aster"]), _SARAN)
    assert n["penilaian"] == "perlu_diperbaiki"
    assert n["catatan"][0]["kode"] == "produk_berisiko" and n["catatan"][0]["tingkat"] == "perbaiki"


def test_voucher_aman_tapi_belum_optimal():
    from datetime import datetime, timedelta, timezone
    from services.voucher_rekomendasi import nilai_voucher
    kini = datetime(2026, 11, 15, tzinfo=timezone.utc)
    n = nilai_voucher(_v(produk=["Ixora"], min_belanja=100_000,
                         berakhir_at=(kini + timedelta(days=3)).isoformat()), _SARAN, kini)
    assert n["penilaian"] == "bisa_ditingkatkan"
    assert {x["kode"] for x in n["catatan"]} == {"belum_diikutkan", "min_belanja_rendah", "segera_berakhir"}
    assert next(x for x in n["catatan"] if x["kode"] == "belum_diikutkan")["produk"] == ["Yarrow"]


def test_voucher_terlalu_besar_dan_tanpa_kuota():
    from services.voucher_rekomendasi import nilai_voucher
    n = nilai_voucher(_v(status="terlalu_besar", pct_efektif=10.0, tanpa_batas=True), _SARAN)
    assert n["penilaian"] == "perlu_diperbaiki"
    assert {"terlalu_besar", "tanpa_kuota"} <= {x["kode"] for x in n["catatan"]}


def test_voucher_smart_hanya_dinilai_besar_potongannya():
    from services.voucher_rekomendasi import nilai_voucher
    assert nilai_voucher(_v(smart=True, tanpa_batas=True, produk=[], min_belanja=0), _SARAN)["penilaian"] == "sesuai"


def test_status_alat_menyaring_yang_perlu_dibuat():
    from services.voucher_rekomendasi import per_alat, ringkas
    skema = [{"segmen": "umum", **_SARAN[0]}, {"segmen": "baru", **_SARAN[0]},
             {"segmen": "berulang", "pct": 0, "tier_label": "Menengah", "diikutkan": [], "dikeluarkan": []}]
    aktif = [_v(id=1, nama="Voucher 01/11", alat="voucher"),
             _v(id=2, nama="Voucher ulasan", alat="ulasan", status="terlalu_besar", pct_efektif=9.0)]
    alat = {a["kode"]: a for a in per_alat("tiktok", skema, aktif)}
    assert alat["voucher"]["status"] == "sesuai"
    assert alat["ulasan"]["status"] == "perlu_diganti"
    assert alat["pelanggan_baru"]["status"] == "belum_ada"
    assert alat["pembeli_berulang"]["status"] == "tidak_disarankan"
    assert alat["super_growth"]["status"] == "platform"
    r = ringkas(list(alat.values()), aktif)
    assert r["voucher"] == {"sesuai": 1, "bisa_ditingkatkan": 0, "perlu_diperbaiki": 1}
    assert r["alat"]["belum_ada"] >= 1 and r["alat"]["perlu_diganti"] == 1


def test_kuota_minimum_ditandai_bila_melebihi_anggaran():
    hasil = susun([_p("Tipis", 150_000, 70_000, kec=0.3)], PEL, [])
    x = next(s for s in hasil["skema"] if s["pct"] > 0)
    assert x["kuota_30hari"] == 10 and x["melebihi_anggaran"] is True
    lancar = susun([_p("Aman", 150_000, 70_000, kec=40)], PEL, [])
    assert all(not s["melebihi_anggaran"] for s in lancar["skema"] if s["pct"] > 0)


def test_voucher_dinilai_dengan_segmen_alatnya_bukan_tebakan_nama():
    from services.voucher_rekomendasi import sasaran_alat
    assert sasaran_alat("lazada", "pengikut") == "baru"
    v = {"id": 1, "nama": "Voucher Pengikut Nov 2026", "diskon_pct": None, "diskon_nominal": 6000,
         "min_belanja": 150000, "kuota_penggunaan": 10, "batas_klaim_per_user": 1,
         "berakhir_at": "2026-12-16T00:00:00+00:00", "produk": [], "alat": "pengikut", "sasaran": "baru"}
    hasil = susun([_p("Aman", 150_000, 70_000, kec=40)], PEL, [v])
    assert hasil["voucher_aktif"][0]["jenis"] == "baru"
    tanpa = susun([_p("Aman", 150_000, 70_000, kec=40)], PEL, [{**v, "sasaran": None}])
    assert tanpa["voucher_aktif"][0]["jenis"] == "umum"


def test_flexi_combo_has_no_minimum_spend_note():
    # Flexi Combo triggers on item count (beli 2 / beli 3); 14 Dec 2026 it was flagged "Min. belanja Rp0"
    from services.voucher_rekomendasi import nilai_voucher
    saran = [{"pct": 3, "min_belanja": 110000, "diikutkan": [], "dikeluarkan": []}]
    flexi = nilai_voucher({"alat": "flexi", "min_belanja": None, "status": "ok"}, saran)
    toko = nilai_voucher({"alat": "toko", "min_belanja": None, "status": "ok"}, saran)
    assert not [c for c in flexi["catatan"] if c["kode"] == "min_belanja_rendah"]
    assert [c for c in toko["catatan"] if c["kode"] == "min_belanja_rendah"]
