import os

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from api.master import _bagian_pertama, _bagian_sku, _sku_normal_ketat  # noqa: E402


def test_urutan_dan_ukuran_tunggal_diabaikan():
    assert _bagian_sku("Verbena-One Size-Hitam") == _bagian_sku("Verbena-Hitam")
    assert _bagian_sku("Edelweis-Grey-Int: Standar") == _bagian_sku("Edelweis-Grey-Standar")


def test_varian_tidak_disamakan_dengan_produk_induk():
    assert _bagian_sku("Zinnia-Pink-All Size") != _bagian_sku("Zinnia")
    assert _bagian_sku("Yasmin-Hitam-L") != _bagian_sku("Yasmin-Hitam-XL")


def test_awalan_jenis_tidak_dibuang_di_mode_ketat():
    assert _sku_normal_ketat("Erica-Soft Green") == _sku_normal_ketat("Erica-softgreen")
    assert _sku_normal_ketat("Set Edelweis-Grey") != _sku_normal_ketat("Edelweis-Grey")
    assert _bagian_pertama("Rok Hebe-Putih") == "hebe"
