def fee_cost(total_fees: float) -> float:
    """total_fees disimpan NEGATIF; biaya yang tampil selalu positif."""
    return max(0.0, -float(total_fees or 0))


def hitung_laba_bisnis(
    *,
    total_laba_bersih: float,
    total_gmv_ads: float,
    total_kerugian_retur: float,
    total_expense: float,
    fake_order_fee_cost: float,
    include_fake: bool,
) -> float:
    """Fake order tidak masuk omzet/HPP/laba SKU; hanya fee-nya yang mengurangi laba, dan hanya bila include_fake."""
    biaya_fake = fake_order_fee_cost if include_fake else 0.0
    return (
        total_laba_bersih
        - total_gmv_ads
        - total_kerugian_retur
        - total_expense
        - biaya_fake
    )


def margin_pct(laba: float, net_sales: float) -> float:
    return round(laba / net_sales * 100, 2) if net_sales > 0 else 0
