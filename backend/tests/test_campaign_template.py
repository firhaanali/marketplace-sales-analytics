import asyncio
import os
import sys
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from openpyxl import Workbook, load_workbook  # noqa: E402

from services import campaign_template as ct  # noqa: E402


def test_batas_atas_dari_teks_range():
    assert ct.batas_atas(">=100 and <193012") == 193011
    assert ct.batas_atas(">=100 and <=250000") == 250000
    assert ct.batas_atas(None) is None


def test_seragamkan_harga_normal_naik_sedikit():
    # Edelweis: Diskon Tetap 174.900, HPP 93.000; satu SKU berbatas TikTok 159.993.
    skus = [{"hpp": 93000, "maks": 320000, "kini": 174900, "laku": 4},
            {"hpp": 93000, "maks": 320000, "kini": 174900, "laku": 2},
            {"hpp": 93000, "maks": 159993, "kini": 174900, "laku": 1}]
    ct.seragamkan(skus, 41.3, 10000)
    # Laku 7 pcs/30 hari -> naik 5% (8.745) -> 183.645 -> 183.900.
    # SKU berbatas 159.993 diisi tepat di batasnya (TikTok menolak produk bila satu SKU kosong).
    assert [s["harga_semua"] for s in skus] == [183900, 183900, 159993]
    assert skus[0]["laba_semua"] == round(183900 * 0.587 - 93000)
    assert [s["harga"] for s in skus] == [174900, 174900, 159993]
    assert skus[0]["laba"] == round(174900 * 0.587 - 93000)


def test_satu_sku_rugi_produk_tidak_ikut():
    # File 2: SKU berbatas ketat jadi rugi -> seluruh produk dikosongkan, bukan sebagian.
    skus = [{"hpp": 93000, "maks": 320000, "kini": 174900, "laku": 4},
            {"hpp": 93000, "maks": 120000, "kini": 174900, "laku": 1}]
    ct.seragamkan(skus, 41.3, 10000)
    assert [s["harga"] for s in skus] == [None, None]
    assert skus[0]["status"] == "produk tidak ikut (ada SKU yang tidak bisa)"
    assert skus[1]["status"] == "rugi, tidak ikut"


def test_seragamkan_rugi_di_harga_normal_naik_bila_muat():
    skus = [{"hpp": 96000, "maks": 300000, "kini": 150000, "laku": 10}]
    ct.seragamkan(skus, 41.3, 10000)
    assert skus[0]["harga"] == skus[0]["harga_semua"] == 178900 and skus[0]["status"] == "untung"


def test_kenaikan_dipotong_ke_batas_tiktok():
    # Ixora: normal 169.900, laku 5, batas 169.900 -> tidak bisa naik, tetap ikut di 169.900.
    skus = [{"hpp": 93000, "maks": 169900, "kini": 169900, "laku": 5}]
    ct.seragamkan(skus, 41.3, 10000)
    assert skus[0]["harga_semua"] == 169900


def test_kenaikan_disesuaikan():
    assert ct.kenaikan(109900, 98, True, 10000) == (0, "tetap (permintaan affiliator)")
    assert ct.kenaikan(300000, 0, False, 10000) == (0, "tetap (jarang laku)")
    assert ct.kenaikan(300000, None, False, 10000) == (0, "tetap (jarang laku)")
    # 5% dari 169.900 = 8.495 -> 178.395 -> 178.900; 5% dari 389.000 dibatasi 10.000 -> 399.900? 399.000 -> 399.900
    assert ct.kenaikan(169900, 5, False, 10000) == (9000, "naik")
    assert ct.kenaikan(389000, 5, False, 10000) == (10900, "naik")
    assert ct._harga_900(184616) == 184900 and ct._harga_900(109900) == 109900


def test_isi_template_hanya_mengubah_kolom_harga(monkeypatch):
    async def pool(db):
        return [{"sku_id": "S1", "product_id": "P1", "hpp": 53000, "seller_sku": "Aster-Beige"},
                {"sku_id": "S2", "product_id": "P2", "hpp": 198000, "seller_sku": "Melati-White-120"}]
    monkeypatch.setattr(ct, "fetch_sku_pool", pool)

    async def kini(db):
        return {"S1": (174900.0, 109900.0), "S2": (399900.0, 389000.0)}
    monkeypatch.setattr(ct, "_harga_sekarang", kini)

    async def fee(db):
        return {"baru": 22.0, "lama": 21.0, "dipakai": 22.0}
    monkeypatch.setattr(ct, "fee_tiktok", fee)
    wb = Workbook(); ws = wb.active
    ws.append(["Product ID", "Product Name", "SKU ID", "SKU Name", "Campaign Price Range", "Campaign price", "L30D sales"])
    ws.append(["P1", "TOKO CONTOH Aster | One Set", "S1", "Beige", ">=100 and <=174900", 174900, "98"])
    ws.append(["P2", "TOKO CONTOH Melati", "S2", "White", ">=100 and <193012", 700000, "1"])
    buf = BytesIO(); wb.save(buf)
    hasil, hasil_semua, baris, fee_info = asyncio.run(ct.isi(None, buf.getvalue(), tanpa_naik=["Aster", "Begonia"]))
    assert fee_info["potongan"] == 34.5
    ws2 = load_workbook(BytesIO(hasil)).active
    assert ws2.cell(row=2, column=6).value == 109900
    assert ws2.cell(row=3, column=6).value is None   # 193.011 < HPP 198.000: rugi
    assert ws2.cell(row=2, column=5).value == ">=100 and <=174900"
    ws3 = load_workbook(BytesIO(hasil_semua)).active
    assert ws3.cell(row=2, column=6).value == 109900
    assert baris[0]["alasan"] == "tetap (permintaan affiliator)"
    assert baris[0]["potongan_pct"] == 34.5 and baris[0]["laba"] == round(109900 * 0.655 - 53000)
    assert ws3.cell(row=3, column=6).value is None


def test_bukan_xlsx_ditolak():
    import pytest
    with pytest.raises(ValueError):
        asyncio.run(ct.isi(None, b"bukan zip"))


def test_harga_flash_terendah_dan_titik_impas():
    sku = lambda **k: {"hpp": 53000, "maks": None, "kini": 174900, "terendah_kini": 109900,  # noqa: E731
                       "terendah_30h": None, "laku": 1, **k}
    g = [sku(terendah_30h=101277.0), sku()]
    ct.harga_flash(g, 35.0, None, ketat=True)
    assert [s["harga"] for s in g] == [101200, 101200] and g[0]["alasan"] == "terendah dibayar 30 hari"
    assert g[0]["laba"] == round(101200 * 0.65 - 53000)
    longgar = [sku(terendah_30h=101277.0), sku(maks=169900)]
    ct.harga_flash(longgar, 35.0, None)
    assert longgar[0]["harga"] == 169900 and longgar[0]["alasan"].startswith("batas TikTok · bisa ditolak")
    rugi = [sku(hpp=90000, terendah_30h=51426.0)]
    ct.harga_flash(rugi, 35.0, None, ketat=True)
    assert rugi[0]["harga"] is None and rugi[0]["status"] == "rugi, tidak ikut"
    po = [sku()]
    ct.harga_flash(po, 35.0, "pre-order, tidak boleh ikut")
    assert po[0]["harga"] is None and po[0]["alasan"] == "pre-order, tidak boleh ikut"
    tipis = [sku(hpp=110000, kini=169900, terendah_kini=169900)]
    ct.harga_flash(tipis, 35.0, None)
    assert tipis[0]["harga"] is None and tipis[0]["status"] == "laba < 5%, tidak ikut"
    normal = [sku()]
    ct.harga_flash(normal, 35.0, None)
    assert normal[0]["harga"] == 174900 and normal[0]["alasan"] == "harga normal"


def test_isi_template_flash_pre_order_dan_kecualikan(monkeypatch):
    async def pool(db):
        return [{"sku_id": "S1", "product_id": "P1", "hpp": 53000, "seller_sku": "Aster-Beige"},
                {"sku_id": "S2", "product_id": "P2", "hpp": 53000, "seller_sku": "Begonia-Black"},
                {"sku_id": "S3", "product_id": "P3", "hpp": 74500, "seller_sku": "Verbena-Coklat"}]
    monkeypatch.setattr(ct, "fetch_sku_pool", pool)

    async def kini(db):
        return {"S1": (174900.0, 109900.0), "S2": (174900.0, 109900.0), "S3": (159900.0, 159900.0)}
    monkeypatch.setattr(ct, "_harga_sekarang", kini)

    async def fee(db):
        return {"baru": 22.0, "lama": 21.0, "dipakai": 22.0}
    monkeypatch.setattr(ct, "fee_tiktok", fee)

    async def riwayat(db):
        return {"begonia-black": 102207.0}, {"aster-beige"}
    monkeypatch.setattr(ct, "riwayat_30h", riwayat)
    wb = Workbook(); ws = wb.active
    ws.append(["Product ID", "Product Name", "SKU ID", "SKU Name", "Campaign Price Range", "Campaign price"])
    ws.append(["P1", "TOKO CONTOH Aster", "S1", "Beige", ">=100 and <=300000", 300000])
    ws.append(["P2", "TOKO CONTOH Begonia", "S2", "Black", ">=100 and <=300000", 300000])
    ws.append(["P3", "TOKO CONTOH Verbena", "S3", "Coklat", ">=100 and <=300000", 300000])
    buf = BytesIO(); wb.save(buf)
    hasil, _, baris, _ = asyncio.run(ct.isi(None, buf.getvalue(), jenis="flash", kecualikan=["verbena"],
                                       ketat=True))
    ws2 = load_workbook(BytesIO(hasil)).active
    assert ws2.cell(row=2, column=6).value is None
    assert ws2.cell(row=3, column=6).value == 102200
    assert ws2.cell(row=4, column=6).value is None
    assert [b["alasan"] for b in baris] == ["pre-order, tidak boleh ikut", "terendah dibayar 30 hari", "dikecualikan"]


def test_rugi_tapi_tidak_laku_tetap_ikut_untuk_cuci_stok():
    # Tansy: 0 sold in 30 days, -3.643/pcs at the campaign price -> joins (dead stock, cash back matters)
    mati = [{"hpp": 110000, "maks": 169899, "kini": 169900, "laku": 0}]
    ct.seragamkan(mati, 37.4, 10000)
    assert mati[0]["harga_semua"] == 169899 and mati[0]["status_semua"] == ct.CUCI_STOK
    assert mati[0]["harga"] == 169899
    # Melati: still selling (1 in 30 days) and below HPP -> left out
    laku = [{"hpp": 198000, "maks": 193011, "kini": 399900, "laku": 1}]
    ct.seragamkan(laku, 37.4, 10000)
    assert laku[0]["harga_semua"] is None and laku[0]["status_semua"] == "rugi, tidak ikut"
    flash = [{"hpp": 110000, "maks": None, "kini": 169900, "terendah_kini": 169900, "terendah_30h": None, "laku": 0}]
    ct.harga_flash(flash, 37.4, None)
    assert flash[0]["harga"] == 169900 and flash[0]["status"] == ct.CUCI_STOK


def test_rugi_masih_laku_naik_ke_harga_aman_bila_batas_mengizinkan():
    # HPP 110.000, normal 169.900 (rugi), laku 4, batas TikTok 300.000 -> naik ke harga aman
    g = [{"hpp": 110000, "maks": 300000, "kini": 169900, "laku": 4}]
    ct.seragamkan(g, 37.4, 10000)
    aman = ct.harga_aman(110000, 37.4)
    assert aman % 1000 == 900 and ct.laba_pcs(aman, 110000, 37.4) >= aman * 0.05
    assert g[0]["harga_semua"] == aman and g[0]["status_semua"] == "untung"
    assert g[0]["alasan"].startswith("naik ke harga aman")
    # batas TikTok below the safe price -> cannot raise, left out
    b = [{"hpp": 110000, "maks": 169899, "kini": 169900, "laku": 4}]
    ct.seragamkan(b, 37.4, 10000)
    assert b[0]["harga_semua"] is None and b[0]["status_semua"] == "rugi, tidak ikut"
