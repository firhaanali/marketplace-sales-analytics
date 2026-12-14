import pandas as pd

from services.calculator import aggregate_profit, sku_berwarna


def test_sku_polos_diperluas_dengan_warna_dan_ukuran():
    assert sku_berwarna("Ixora", "Black, All Size") == "Ixora-Black-All Size"
    assert sku_berwarna("Freesia", "Olive") == "Freesia-Olive"


def test_sku_yang_tidak_boleh_diubah():
    assert sku_berwarna("Ixora-Black-All Size", "Black, All Size") == "Ixora-Black-All Size"
    assert sku_berwarna("1000000000000000001", "Black") == "1000000000000000001"
    assert sku_berwarna("Gardenia", "Set - Pink,LD 110") == "Gardenia"
    assert sku_berwarna("Ixora", None) == "Ixora"
    assert sku_berwarna("Ixora", "") == "Ixora"
    assert sku_berwarna("Ixora", "a, b, c") == "Ixora"


def _baris(sku, var, net, laba):
    return {"bulan": "2026-10", "seller_sku": sku, "variation": var, "marketplace": "tiktok",
            "product_name": "Ixora", "quantity": 1, "net_sales": net, "total_fees": -10.0,
            "platform_discounts": 0.0, "handling_fee": 0.0, "hpp_per_unit": 50.0, "hpp_total": 50.0,
            "laba_kotor": laba + 50.0, "laba_bersih": laba, "order_id": f"{sku}{var}{net}",
            "order_status": "Selesai"}


def test_total_laba_tidak_berubah_hanya_terpecah():
    df = pd.DataFrame([
        _baris("Ixora", "Black, All Size", 150.0, 70.0),
        _baris("Ixora", "Black, All Size", 160.0, 80.0),
        _baris("Ixora", "Beige, All Size", 140.0, 60.0),
    ])
    sebelum = aggregate_profit(df.assign(variation=None))
    sesudah = aggregate_profit(df)
    assert len(sebelum) == 1 and len(sesudah) == 2
    for kolom in ["qty", "net_sales", "hpp_total", "laba_bersih", "total_fees"]:
        assert round(sebelum[kolom].sum(), 2) == round(sesudah[kolom].sum(), 2)
    assert set(sesudah["seller_sku"]) == {"Ixora-Black-All Size", "Ixora-Beige-All Size"}


def test_sku_nama_model_berspasi_dipecah():
    assert sku_berwarna("Kirana Blouse", "Grey, Ld 120") == "Kirana Blouse-Grey-Ld 120"
    assert sku_berwarna("Rami x Jool Rok", "Hitam, All Size") == "Rami x Jool Rok-Hitam-All Size"


def test_sku_berspasi_yang_sudah_memuat_varian_diseragamkan():
    assert sku_berwarna("alena dress coksu l", "Coksu, L") == "alena dress-Coksu-L"
    assert sku_berwarna("Kemeja Cewek Putih All Size", "Putih, All Size") == "Kemeja Cewek-Putih-All Size"


def test_gardenia_dipetakan_ke_sku_berjalan():
    assert sku_berwarna("Gardenia", "Set - Cream,LD 110") == "GARDENIA-CRE-11"
    assert sku_berwarna("Gardenia", "Set - Broken White, LD 120") == "GARDENIA-BRW-12"
    assert sku_berwarna("Gardenia", "Set - Sky Blue,LD 110") == "GARDENIA-SKB-11"
    assert sku_berwarna("Gardenia", "Set - Blue, LD 120") == "GARDENIA-BLU-12"
    assert sku_berwarna("Gardenia", "Set - Pink, LD 110") == "Gardenia"
    assert sku_berwarna("Gardenia", None) == "Gardenia"


def test_sku_bernama_varian_tapi_menyatukan_banyak_variasi_tetap_dipecah():
    kata = {"putih", "hitam", "all size"}
    assert sku_berwarna("Kemeja Putih All Size", "Hitam, All Size", paksa=True, kata_varian=kata) == "Kemeja-Hitam-All Size"
    assert sku_berwarna("Kemeja Putih All Size", "Putih, All Size", paksa=True, kata_varian=kata) == "Kemeja-Putih-All Size"
    assert sku_berwarna("Kemeja Putih All Size", "Putih, All Size") == "Kemeja-Putih-All Size"


def test_variasi_warna_strip_jenis():
    kata = {"army", "terakota", "one set"}
    assert sku_berwarna("Mahima One Set", "Army - One Set", paksa=True, kata_varian=kata) == "Mahima-Army-One Set"
    assert sku_berwarna("Mahima One Set", "Terakota - One Set", paksa=True, kata_varian=kata) == "Mahima-Terakota-One Set"


def test_variasi_bertanda_hubung():
    assert sku_berwarna("Nemesia Blouse", "Terakota-Nemesia Blouse", paksa=True) == "Nemesia Blouse-Terakota"
    assert sku_berwarna("Hima Pants", "Army - Hima Pants", paksa=True) == "Hima Pants-Army"
    assert sku_berwarna("3 in 1 Highwaist", "Abu-Abu, XL", paksa=True) == "3 in 1 Highwaist-Abu-Abu-XL"
    assert sku_berwarna("Nerine", "Ice Blue,XL-XXL/LD 110", paksa=True) == "Nerine-Ice Blue-XL-XXL/LD 110"
    assert sku_berwarna("Kamboja", "Set - Cream,LD 110") == "Kamboja"
