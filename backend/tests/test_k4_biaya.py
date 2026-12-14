"""K4: biaya Shopee dari kunci nyata (U4) & settlement TikTok tidak ditimpa refund (U9)."""
from types import SimpleNamespace as N

from services.rincian_biaya import komisi_shopee
from services.tiktok_sync import pilih_settlement


def test_komisi_shopee_dari_kunci_nyata():
    oi = {"commission_fee": 18000, "service_fee": 24000, "seller_transaction_fee": 6000,
          "seller_order_processing_fee": 1250, "order_ams_commission_fee": 22000,
          "voucher_from_seller": 5000}
    platform, afiliasi = komisi_shopee(oi)
    assert platform == -(18000 + 24000 + 6000 + 1250)      # voucher seller bukan biaya marketplace
    assert afiliasi == -22000


def test_komisi_shopee_cadangan_kunci_lama():
    assert komisi_shopee({"ams_commission_fee": 5000}) == (0.0, -5000.0)


def test_refund_tidak_menimpa_settlement_asli():
    asli, refund = N(order_id="A", settlement_amount=84000), N(order_id="A", settlement_amount=-30000)
    assert pilih_settlement([asli, refund])["A"] is asli
    assert pilih_settlement([refund, asli])["A"] is asli


def test_refund_satu_satunya_tetap_dipakai():
    refund = N(order_id="B", settlement_amount=-30000)
    assert pilih_settlement([refund])["B"] is refund
