"""Status pesanan diseragamkan ke satu set ember — dipakai halaman Pesanan
dan perhitungan stok gudang.

Status tersimpan dalam beberapa dialek: API TikTok/Shopee ("selesai",
"dikirim"), Lazada ("Dibatalkan"), upload manual memakai teks asli
marketplace ("Perlu Dikirim", "Sedang Dikirim", "Belum Bayar"). Urutan
cabang penting: "perlu dikirim" harus jatuh ke diproses sebelum pola
"%dikirim%" menangkapnya sebagai dikirim.
"""
from __future__ import annotations

from sqlalchemy import case, func, or_

from models.models import CleanSales

_s = func.lower(func.coalesce(CleanSales.order_status, ""))
STATUS_BUCKET = case(
    (or_(_s.like("%batal%"), _s.like("%cancel%")), "dibatalkan"),
    (or_(_s.like("%retur%"), _s.like("%pengembalian%"), _s.like("%return%")), "retur"),
    (or_(_s.like("%belum bayar%"), _s.like("%belum dibayar%"),
         _s == "pending", _s == "unpaid"), "belum_bayar"),
    (or_(_s.like("%perlu dikirim%"), _s.like("%akan dikirim%"),
         _s.like("%siap dikirim%"), _s.like("%proses%"),
         _s.like("awaiting%"), _s.like("ready%")), "diproses"),
    (or_(_s.like("%dikirim%"), _s.like("%transit%"), _s.like("%shipped%"),
         _s.like("%pengiriman%")), "dikirim"),
    (or_(_s.like("%selesai%"), _s.like("%diterima%"), _s.like("%completed%"),
         _s.like("%delivered%")), "selesai"),
    else_="lainnya",
)
BUCKETS = ("belum_bayar", "diproses", "dikirim", "selesai", "retur", "dibatalkan", "lainnya")
