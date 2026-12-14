"""K1: sales_profit_fact selalu dibangun dari SELURUH clean_sales bulan itu (audit U1/U2/P1/U12)."""
import asyncio
from datetime import datetime, timezone


from services import profit_fact


def _baris(oid, sku, ns, settle, bulan="2026-11", status="selesai", variation=None, qty=1):
    return {"order_item_key": f"{oid}_{sku}", "order_id": oid, "seller_sku": sku, "variation": variation,
            "product_name": sku, "quantity": qty, "marketplace": "shopee", "net_sales": ns,
            "handling_fee": 0, "total_fees": -(ns - settle), "platform_discounts": 0,
            "settlement_amount": settle, "order_status": status,
            "settlement_status": "lunas" if settle else "belum_turun",
            "paid_time": datetime(2026, 11, 5, tzinfo=timezone.utc), "bulan": bulan}


def test_hitung_agregat_laba_dari_settlement_dan_hpp():
    baris = [_baris("A", "Ixora", 200_000, 150_000), _baris("B", "Ixora", 200_000, 140_000),
             _baris("C", "Ixora", 200_000, 0)]
    hpp = {("Ixora", datetime(2026, 11, 5).date()): 90_000}
    agg = profit_fact.hitung_agregat(baris, hpp)
    r = agg.iloc[0]
    assert r["jumlah_order"] == 2 and r["jumlah_pending"] == 1
    assert r["laba_kotor"] == 290_000 and r["laba_bersih"] == 290_000 - 180_000


def test_hitung_agregat_memecah_sku_polos_per_variasi():
    baris = [_baris("A", "Ixora", 200_000, 150_000, variation="Black, All Size"),
             _baris("B", "Ixora", 200_000, 150_000, variation="Navy, All Size")]
    agg = profit_fact.hitung_agregat(baris, {})
    assert set(agg["seller_sku"]) == {"Ixora-Black-All Size", "Ixora-Navy-All Size"}


def test_hitung_agregat_kosong():
    assert profit_fact.hitung_agregat([], {}).empty


def test_bangun_ulang_memakai_semua_baris_db_bukan_batch(monkeypatch):
    """Skenario U1: sinkron 'bulan lalu' hanya membawa 1 pesanan tumpahan ke bulan ini.
    Hasil untuk bulan ini harus tetap memuat semua pesanan bulan ini yang ada di DB."""
    db_rows = [_baris(f"N{i}", "Yarrow", 250_000, 190_000) for i in range(10)]
    dimuat, ditulis = {}, {}

    async def muat(db, mp, bulans):
        dimuat.update(mp=mp, bulans=bulans)
        return [r for r in db_rows if r["bulan"] in bulans]

    async def hpp(db, pasangan, marketplace=None):
        return {}

    async def ganti(db, marketplace, bulans, agg):
        ditulis.update(mp=marketplace, bulans=bulans, agg=agg)

    monkeypatch.setattr(profit_fact, "_muat_baris", muat)
    monkeypatch.setattr(profit_fact, "get_hpp_bulk", hpp)
    monkeypatch.setattr(profit_fact, "replace_profit_fact", ganti)
    n = asyncio.run(profit_fact.bangun_ulang(None, "shopee", ["2026-11", "NaT", None]))
    assert dimuat == {"mp": "shopee", "bulans": ["2026-11"]}
    assert ditulis["bulans"] == ["2026-11"] and n == 1
    assert int(ditulis["agg"].iloc[0]["jumlah_order"]) == 10


def test_bangun_ulang_pasangan_dikelompokkan_per_marketplace(monkeypatch):
    panggil = []

    async def bu(db, mp, bulans):
        panggil.append((mp, sorted(bulans)))
        return 1

    monkeypatch.setattr(profit_fact, "bangun_ulang", bu)
    asyncio.run(profit_fact.bangun_ulang_pasangan(None, {("2026-10", "tiktok"), ("2026-11", "tiktok"),
                                                         ("2026-11", "shopee"), (None, "lazada")}))
    assert sorted(panggil) == [("shopee", ["2026-11"]), ("tiktok", ["2026-10", "2026-11"])]
