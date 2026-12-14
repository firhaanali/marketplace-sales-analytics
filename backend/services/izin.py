"""Feature groups and per-user read/write switches.

Two layers already guard the API: the role (require_role on routers and endpoints) and the area (area_akses,
bisnis/operasional). This adds a third, finer one the owner can switch per user: for each feature group,
'tidak' (no access), 'baca' (GET only) or 'ubah' (also POST/PUT/PATCH/DELETE). A switch only narrows what the role
allows; superadmin is never narrowed so nobody locks themselves out of the settings.

`matriks(app)` reads what each role can do straight from the mounted routes (their require_role dependencies), so
the table the owner sees is the rule actually enforced, not a hand-written copy of it.
"""
from __future__ import annotations

PERAN = ("superadmin", "staff", "viewer")
TIDAK, BACA, UBAH = 0, 1, 2
NAMA_LEVEL = {TIDAK: "tidak", BACA: "baca", UBAH: "ubah"}
LEVEL = {v: k for k, v in NAMA_LEVEL.items()}
_BACA_SAJA = {"GET", "HEAD", "OPTIONS"}

# First match wins, so specific prefixes come before broad ones.
GRUP: list[tuple[str, str, tuple[str, ...]]] = [
    ("pesanan", "Pesanan, resi & retur", (
        "/report/pesanan", "/report/penjualan-hari-ini", "/report/retur-bukti", "/report/retur-setelah-sampai",
        "/report/retur-aksi", "/report/fake-orders", "/master/fake-accounts", "/cod-risk/", "/api/resi/",
        "/api/tiktok/resi", "/api/tiktok/retur", "/api/lazada/retur")),
    ("stok", "Stok & gudang", (
        "/report/stok-gudang", "/report/sinkron-stok", "/report/inventory-status", "/report/restock",
        "/report/stok-mati", "/report/sku-tanpa-varian", "/master/sku-alias", "/api/tiktok/inventory",
        "/api/shopee/inventory", "/api/lazada/inventory")),
    ("keuangan", "Keuangan & pengeluaran", (
        "/report/financial", "/report/arus-kas", "/report/belum-settle", "/report/rincian-uang", "/expenses/")),
    ("laba", "Laba & penjualan", (
        "/report/profit", "/report/profit-forecast", "/report/pending", "/report/returns", "/report/distribusi-fee", "/report/rasio-settlement",
        "/report/anomalies", "/report/pembeli-berulang", "/report/kanal-asal", "/report/waktu-ramai",
        "/report/shop-health", "/analysis/", "/pipeline-runs")),
    ("harga_promo", "Harga & promosi", (
        "/report/harga-berlaku", "/report/listed-prices", "/report/price-uplift", "/report/promo-",
        "/report/campaign-", "/report/voucher-rekomendasi", "/report/hasil-promo", "/report/broadcast-",
        "/report/marketplace-recommendations", "/promotions")),
    ("iklan", "Iklan", ("/report/ads-calendar", "/report/ads-cost")),
    ("insight", "Insight, agenda & asisten", (
        "/report/action-items", "/report/action-proposals", "/report/agenda-harian", "/report/aksi-usulan",
        "/report/hasil-aksi", "/report/opportunities", "/report/opportunity-briefing-test", "/report/optimasi-listing", "/report/listing-bermasalah",
        "/asisten/", "/api/tiktok/analytics")),
    ("affiliate", "Affiliate & kreator", ("/api/tiktok/affiliate",)),
    ("master", "SKU, HPP & unggah data", ("/master/", "/upload/", "/pipeline/")),
    ("sistem", "Koneksi, pengguna & sistem", (
        "/api/tiktok/oauth", "/api/shopee/oauth", "/api/shopee-ams/oauth", "/api/lazada/oauth", "/sistem/", "/users", "/audit-logs",
        "/report/audit-mingguan", "/report/kemampuan-api", "/report/cakupan-marketplace", "/report/telegram-test")),
    ("marketplace", "Sinkron & tulis ke marketplace", (
        "/api/tiktok/write", "/api/shopee/write", "/api/lazada/write", "/api/tiktok/sync", "/api/shopee/sync",
        "/api/voucher-perpanjang",
        "/api/lazada/", "/api/kapabilitas/")),
]
LABEL = {k: label for k, label, _ in GRUP}

# What the owner sees per group on the permissions page: pages it opens, and what 'ubah' adds (None = reports only).
KETERANGAN: dict[str, tuple[str, str | None]] = {
    "pesanan": ("Pesanan & Resi, Scan Resi, Penjualan Harian, Bukti Retur, Risiko COD, Fake Order",
                "atur pengiriman, cetak resi, proses retur, kelola akun fake order"),
    "stok": ("Stok, Restock, Stok Gudang, Sinkron Kanal, Alias SKU, Stok Mati",
             "opname dan mutasi gudang, terima retur, kirim stok ke toko, simpan alias SKU"),
    "keuangan": ("Laporan Keuangan, Arus Kas, Pengeluaran",
                 "catat dan hapus pengeluaran serta biaya rutin"),
    "laba": ("Dashboard laba, Analisis Bisnis, Biaya Marketplace, dana menunggu cair, kerugian retur", None),
    "harga_promo": ("Harga Jual & Laba, Analisis Harga, Kalkulator, Rekomendasi Voucher, Promo & Campaign, "
                    "Campaign Builder, Rencana Broadcast",
                    "buat dan ubah rencana promo, tarik data promo dari TikTok"),
    "iklan": ("Iklan dan Kalender Iklan", None),
    "insight": ("Peluang Penjualan, Optimasi Listing, Agenda, Usulan Aksi, Asisten",
                "setujui atau tolak usulan aksi, bertanya ke asisten"),
    "affiliate": ("Affiliate dan kreator TikTok", "kirim undangan ke kreator"),
    "master": ("Master Data (SKU dan HPP), Upload Data",
               "ubah SKU dan HPP, unggah file pesanan dan income, hitung ulang laba"),
    "sistem": ("Koneksi API, Kemampuan API, Manajemen Akun, Audit Trail",
               "sambung atau putus toko, kelola akun dan izin"),
    "marketplace": ("Alat TikTok, Shopee, dan Lazada: listing, flash sale, voucher, diskon toko",
                    "semua yang menulis ke toko: harga, flash sale, voucher, diskon, stok, listing, sinkron manual"),
}

# Open to anyone logged in, whatever the switches say: layout, own account, notifications.
_SELALU = ("/auth/", "/push/", "/report/sync-overview", "/promotions/expiring", "/health")
# POST only because they take a file; nothing is stored. Treated as reading.
_POST_BACA = ("/report/campaign-isi-template",)


def _cocok(path: str, awalan: str) -> bool:
    if awalan.endswith(("/", "-")):
        return path.startswith(awalan)
    return path == awalan or path.startswith(awalan + "/")


def grup_path(path: str) -> str | None:
    if any(_cocok(path, a) for a in _SELALU):
        return None
    for kode, _, awalan in GRUP:
        if any(_cocok(path, a) for a in awalan):
            return kode
    return None


def level_perlu(method: str, path: str = "") -> int:
    return BACA if method.upper() in _BACA_SAJA or path in _POST_BACA else UBAH


def boleh(user, path: str, method: str) -> bool:
    if getattr(user, "role", None) == "superadmin":
        return True
    grup = grup_path(path)
    if grup is None:
        return True
    setel = (getattr(user, "izin", None) or {}).get(grup)
    return setel is None or LEVEL.get(setel, UBAH) >= level_perlu(method, path)


def rapikan(izin: dict | None) -> dict[str, str]:
    """Keep known groups and levels only; 'ubah' is the same as no switch, so it is dropped."""
    return {g: v for g, v in (izin or {}).items() if g in LABEL and v in ("tidak", "baca")}


# --- reading the enforced rules from the mounted routes -------------------------------------------------------

def _panggilan(dependant):
    for d in dependant.dependencies:
        yield d.call
        yield from _panggilan(d)


def _rute(routes, prefix: str = "", deps: tuple = ()):
    from fastapi.routing import APIRoute
    for r in routes:
        if hasattr(r, "include_context") and hasattr(r, "original_router"):   # FastAPI >= 0.16x keeps routers nested
            ctx = r.include_context
            tambahan = tuple(d.dependency for d in (ctx.dependencies or []))
            yield from _rute(r.original_router.routes, prefix + (ctx.prefix or ""), deps + tambahan)
        elif isinstance(r, APIRoute):
            yield prefix + r.path, r.methods or set(), list(deps) + list(_panggilan(r.dependant))


def matriks(app) -> dict:
    """{grup: {peran: 'tidak'|'baca'|'ubah'}} plus the endpoints counted, from the role guards in force."""
    from deps.auth import get_current_user
    hasil = {k: {p: TIDAK for p in PERAN} for k in LABEL}
    jumlah = {k: 0 for k in LABEL}
    for path, methods, calls in _rute(app.routes):
        grup = grup_path(path)
        if grup is None:
            continue
        peran = set(PERAN)
        dijaga = False
        for c in calls:
            if hasattr(c, "peran"):
                peran &= set(c.peran)
                dijaga = True
            elif c is get_current_user:
                dijaga = True
        if not dijaga:
            continue
        jumlah[grup] += 1
        for m in methods:
            for p in peran:
                hasil[grup][p] = max(hasil[grup][p], level_perlu(m, path))
    return {"grup": [{"kode": k, "label": LABEL[k], "endpoint": jumlah[k],
                      "lihat": KETERANGAN[k][0],
                      # 'ubah' text only where some role can actually write; otherwise the group is reports only
                      "ubah": KETERANGAN[k][1] if max(hasil[k].values()) == UBAH else None,
                      "peran": {p: NAMA_LEVEL[hasil[k][p]] for p in PERAN}} for k in LABEL]}
