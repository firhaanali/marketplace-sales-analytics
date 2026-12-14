"""Sebaran potongan marketplace yang BENAR-BENAR terjadi (dari pesanan yang sudah cair).

Dasar "harga aman" untuk campaign: potongan marketplace (komisi, kampanye, live kreator) datang tak
terduga, jadi harga aman dihitung dari persentil tinggi (p90/p95) potongan nyata, bukan satu angka tetap.
Hanya agregat — tidak ada data pembeli.
"""
from __future__ import annotations


def persentil(nilai: list[float], p: float) -> float | None:
    if not nilai:
        return None
    s = sorted(nilai)
    i = min(len(s) - 1, max(0, int(round(p / 100.0 * (len(s) - 1)))))
    return s[i]


def ringkas_fee(baris: list[dict]) -> dict:
    sah = [b for b in baris if b["net_sales"] and b["net_sales"] > 0]
    if not sah:
        return {"n": 0}
    pct = [b["total_fee"] / b["net_sales"] * 100 for b in sah]
    plat = [b["platform"] / b["net_sales"] * 100 for b in sah]
    afil = [b["affiliate"] / b["net_sales"] * 100 for b in sah]
    ns = sum(b["net_sales"] for b in sah)
    return {
        "n": len(sah),
        "tertimbang_pct": round(sum(b["total_fee"] for b in sah) / ns * 100, 1),
        "total_pct": {k: round(persentil(pct, p), 1) for k, p in (("p50", 50), ("p75", 75), ("p90", 90), ("p95", 95), ("maks", 100))},
        "platform_pct": {k: round(persentil(plat, p), 1) for k, p in (("p50", 50), ("p90", 90), ("p95", 95), ("maks", 100))},
        "afiliasi_pct": {k: round(persentil(afil, p), 1) for k, p in (("p50", 50), ("p90", 90), ("p95", 95), ("maks", 100))},
        "porsi_ada_afiliasi": round(sum(1 for b in sah if b["affiliate"] > 0) / len(sah) * 100, 1),
    }


def harga_aman(hpp: float, fee_pct: float, margin_min_pct: float = 10.0) -> int:
    """Harga jual terendah agar laba bersih ≥ margin_min_pct dari harga, bila potongan `fee_pct` terjadi:
    harga × (1 − fee − margin) ≥ HPP."""
    sisa = 1 - fee_pct / 100.0 - margin_min_pct / 100.0
    if sisa <= 0:
        return 0
    return int(-(-hpp // sisa // 1))
