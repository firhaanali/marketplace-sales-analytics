import io

from PIL import Image

from services.size_chart import gambar_png


def test_gambar_png_renders_size_chart():
    image = Image.open(io.BytesIO(gambar_png("Produk", [("Lingkar Dada", "120 cm")])))
    assert image.format == "PNG"
    assert image.size == (900, 800)
    image.load()


def test_label_dengan_singkatan_dalam_kurung():
    from services.size_chart import baca_ukuran
    d = ("Ukuran: • Lingkar Dada (LD): 110 cm • Panjang Baju (PB): 70 cm "
         "Pilihan Warna: • Cream")
    assert baca_ukuran(d) == [("Lingkar Dada", "110 cm"), ("Panjang Baju", "70 cm")]
    k = "Detail Ukuran: Lingkar Dada (LD): 120 cm Panjang Baju (PB): 60 cm — Material: Shakila"
    assert baca_ukuran(k) == [("Lingkar Dada", "120 cm"), ("Panjang Baju", "60 cm")]


def test_ukuran_manual_hanya_label_dan_angka():
    from api.panduan_ukuran import ukuran_manual
    assert ukuran_manual("Lingkar Dada=110;Panjang Baju=50") == [("Lingkar Dada", "110 cm"), ("Panjang Baju", "50 cm")]
    assert ukuran_manual("<script>=1;Lingkar Dada=abc;Panjang=50") == [("Panjang", "50 cm")]
    assert ukuran_manual(None) == []
