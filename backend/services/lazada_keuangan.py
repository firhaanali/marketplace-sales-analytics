"""Transaksi keuangan Lazada (/finance/transaction/details/get) → angka settlement per item pesanan.

Dipetakan dari data nyata (probe-keuangan 2026-11-08, 2 pesanan / 20 baris):
- `Item Price Credit`  : harga barang yang dikreditkan (+).
- Fee platform         : Commission, Payment Fee, Order Processing Fee, Free Shipping Max Fee,
                         LazCoins Discount Promotion Fee — termasuk pembalikan & koreksinya
                         ("Reversal Commission", "Commission fee refund - correction ...").
- Lainnya              : Promotional Charges Vouchers (voucher tanggungan seller),
                         Customer Return Delivery Fee, dsb.
- Retur                : "Reversal Item Price" (−) + pembalikan sebagian fee; yang tidak dibalik
                         (Payment Fee, Free Shipping Max Fee) + ongkir retur = kerugian.

Seperti Shopee, `settlement` = jumlah semua transaksi item (uang yang benar-benar masuk) dan
`total_fees` dihitung mundur dari settlement, sehingga rakitan laba = settlement persis.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from services.rincian_biaya import dari_lazada

_FEE_PLATFORM = ("commission", "payment fee", "order processing fee", "free shipping max fee", "lazcoins")


def angka(nilai) -> float:
    try:
        return float(str(nilai or 0).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def _tanggal(teks: str | None) -> datetime | None:
    try:
        return datetime.strptime(str(teks).strip(), "%d %b %Y").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def ringkas(transaksi: list[dict]) -> dict[str, dict]:
    per: dict[str, list[dict]] = defaultdict(list)
    for t in transaksi:
        if t.get("order_no") and t.get("orderItem_no"):
            per[f"{t['order_no']}_{t['orderItem_no']}"].append(t)

    hasil = {}
    for kunci, baris in per.items():
        nama = [str(b.get("fee_name") or "").lower() for b in baris]
        jumlah = [angka(b.get("amount")) for b in baris]
        harga = sum(j for n, j in zip(nama, jumlah) if n == "item price credit")
        balik_harga = sum(j for n, j in zip(nama, jumlah) if n == "reversal item price")
        platform = sum(j for n, j in zip(nama, jumlah) if any(k in n for k in _FEE_PLATFORM))
        afiliasi = sum(j for n, j in zip(nama, jumlah) if "affiliate" in n)
        total = sum(jumlah)
        tanggal = [d for d in (_tanggal(b.get("transaction_date")) for b in baris) if d]
        hasil[kunci] = {
            "order_id": str(baris[0]["order_no"]),
            "settlement": round(total, 2),
            "harga": round(harga, 2),
            "balik_harga": round(balik_harga, 2),
            "platform": round(platform, 2),
            "afiliasi": round(afiliasi, 2),
            "lain": round(total - harga - balik_harga - platform - afiliasi, 2),
            "retur": balik_harga < 0,
            "dibayar": all(str(b.get("paid_status") or "").lower() == "paid" for b in baris),
            "tanggal": max(tanggal) if tanggal else None,
            "rincian": dari_lazada(baris),
        }
    return hasil


def terapkan(baris_pesanan: list[dict], keuangan: dict[str, dict]) -> tuple[int, list[dict]]:
    """Isi settlement untuk item SELESAI yang dananya sudah dibayar Lazada (ubah `baris_pesanan`
    di tempat). Kembalikan (jumlah item lunas, daftar retur untuk return_losses)."""
    lunas, retur = 0, []
    for r in baris_pesanan:
        k = keuangan.get(r["order_item_key"])
        if not k or not k["dibayar"] or k["harga"] <= 0:
            continue
        if k["retur"]:
            biaya = k["settlement"] - k["harga"] - k["balik_harga"]
            retur.append({
                "order_id": k["order_id"], "tipe_retur": "full_return",
                "refund_subtotal": -k["harga"], "fees_tetap": round(biaya, 2),
                "settlement_retur": k["settlement"],
                "kerugian_komisi": round(max(0.0, -(k["platform"] + k["afiliasi"])), 2),
                "kerugian_total": round(max(0.0, -k["settlement"]), 2),
            })
            continue
        if r.get("settlement_status") != "belum_turun":
            continue
        r["settlement_status"] = "lunas"
        r["settlement_amount"] = k["settlement"]
        r["platform_commission"] = k["platform"]
        r["affiliate_commission"] = k["afiliasi"]
        r["total_fees"] = round(k["settlement"] - float(r.get("net_sales") or 0)
                                - float(r.get("platform_discounts") or 0), 2)
        r["settled_time"] = k["tanggal"]
        r["rincian_biaya"] = k["rincian"]
        lunas += 1
    return lunas, retur
