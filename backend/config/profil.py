"""Everything that makes this app one particular shop's, in one place. This public version ships a sample shop.

The rest of the code reads these values; running the app for a real shop means replacing this file. Values that also exist as settings
(config/settings.py) only set the default there, so Railway env still overrides them.

Static frontend files carry the name too and change with it: frontend/index.html, frontend/public/manifest.webmanifest
and frontend/public/sw.js. The frontend's own copy of these values is frontend/src/config/merek.ts.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

WIB = timezone(timedelta(hours=7))

# Name as buyers, creators and the owner see it; the short description goes into creator invitations.
NAMA_TOKO = "Toko Contoh"
DESKRIPSI_TOKO = "toko pakaian"
JENIS_TOKO = "toko fashion"

# Brand word at the start of marketplace titles, stripped to get the model name:
# "TOKO CONTOH Azalea | Setelan ..." -> "Azalea".
AWALAN_JUDUL = ("TOKO CONTOH",)

# Deployment addresses (settings defaults; env overrides).
URL_APLIKASI = "http://localhost:5173"
URL_API_PUBLIK = "http://localhost:8000"
EMAIL_PENGIRIM = f"{NAMA_TOKO} <onboarding@resend.dev>"

# Products with a deliberate rule (settings defaults; env overrides). Keys are the product prefix of seller_sku.
ALARM_RUGI_ABAIKAN = "jasmin,camelia,dahlia"        # sold below break-even on purpose (old stock clearance)
HARGA_RUGI_DISENGAJA = "jasmin,camelia,dahlia"
PANTAU_HARGA_ABAIKAN = "jasmin,kenanga,lavender"
TANPA_NAIK_CAMPAIGN = "Aster,Begonia"           # Campaign Builder: keep the normal price, no small raise

# Buyer age bands from TikTok's audience data, used to pick creators whose followers match our buyers.
USIA_PEMBELI = ("25", "35")

# Old orders that carried a product-level SKU plus a free-text variation, mapped to the SKU the listing uses
# now, so one item's profit is not split: "Gardenia" + "Set - Cream,LD 110" -> GARDENIA-CRE-11.
SKU_DARI_VARIASI: dict[str, dict] = {
    "gardenia": {"awalan": "GARDENIA",
             "warna": {"cream": "CRE", "black": "BLA", "salem": "SAL", "broken white": "BRW",
                       "sky blue": "SKB", "blue": "BLU"},
             "ukuran": {"ld 110": "11", "ld 120": "12"}},
}

# One-off reminders to the owner (services/pengingat.py): (time WIB, key, text). Empty in the public version.
PENGINGAT: list[tuple[datetime, str, str]] = []
