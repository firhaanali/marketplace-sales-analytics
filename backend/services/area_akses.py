"""Area kerja per user: BISNIS (analitik, keuangan, harga, promosi, HPP) dan
OPERASIONAL (omnichannel: pesanan, stok, resi, retur, COD, fake order).

Role (superadmin/staff/viewer) mengatur SEBERAPA BANYAK boleh mengubah;
area mengatur BAGIAN MANA yang boleh dibuka. Staff gudang/CS cukup area
operasional — tanpa melihat laba, HPP, dan laporan keuangan.

Dijaga di backend (deps.auth.get_current_user), bukan hanya disembunyikan
di menu: menu yang hilang tidak mencegah API laba dipanggil langsung.
Endpoint yang tidak terdaftar di bawah dianggap BISNIS (deny by default
untuk user operasional) — endpoint baru yang lupa didaftarkan tertutup,
bukan terbuka.
"""
from __future__ import annotations

BISNIS = "bisnis"
OPERASIONAL = "operasional"
AREA = (BISNIS, OPERASIONAL)

# Boleh untuk siapa pun yang login (layout, akun sendiri).
_SELALU = (
    "/auth/",
    "/report/sync-overview",
    "/promotions/expiring",
    "/push/",
)

# Dipakai halaman di kedua area.
_BERSAMA = (
    "/report/kemampuan-api",
    "/report/cakupan-marketplace",
)

# Halaman Operasional (lihat frontend src/config/area.ts) dan API-nya.
_OPERASIONAL = (
    "/report/pesanan",
    "/report/penjualan-hari-ini",   # omzet & jumlah pesanan hari ini — tanpa HPP/laba
    "/report/sinkron-stok/",
    "/report/stok-gudang/",
    "/report/inventory-status",
    "/report/restock",
    "/report/retur-bukti",
    "/report/retur-setelah-sampai",
    "/report/fake-orders",
    "/cod-risk/",
    "/master/fake-accounts",
    "/master/sku-alias",   # pemetaan SKU lintas kanal; tidak mengembalikan nilai HPP
    "/api/tiktok/resi/",
    "/api/resi/",
    "/api/tiktok/write/atur-kirim/",   # pratinjau boleh staff; execute dikunci superadmin di endpoint
    "/api/tiktok/retur/sync",
    "/api/shopee/write/retur/sync",
    "/api/tiktok/inventory/sync",
    "/api/shopee/inventory/sync",
    "/api/lazada/inventory/sync",
)


def _cocok(path: str, awalan: tuple[str, ...]) -> bool:
    for a in awalan:
        if a.endswith("/"):
            if path.startswith(a):
                return True
        elif path == a or path.startswith(a + "/"):
            return True
    return False


def area_path(path: str) -> str | None:
    if _cocok(path, _SELALU) or _cocok(path, _BERSAMA):
        return None
    if _cocok(path, _OPERASIONAL):
        return OPERASIONAL
    return BISNIS


def akses_user(user) -> set[str]:
    """Superadmin selalu kedua area — mencegah terkunci dari pengaturan."""
    if user.role == "superadmin":
        return set(AREA)
    return set(getattr(user, "akses", None) or AREA)


def boleh(user, path: str) -> bool:
    area = area_path(path)
    return area is None or area in akses_user(user)


# Field yang mengungkap MODAL, bukan sekadar omzet. Harga beli adalah angka
# paling sensitif bagi penjual: ia membuka harga pemasok sekaligus margin
# sebenarnya. Staf gudang perlu tahu BERAPA BANYAK harus restock, bukan
# berapa harga belinya.
_FIELD_MODAL = ("hpp", "reorder_value", "reorder_value_total", "modal_nganggur", "laba", "laba_dasar")


def punya_bisnis(user) -> bool:
    return BISNIS in set(getattr(user, "akses", None) or ())


def saring_modal(data, user):
    """Buang field harga modal untuk user tanpa area bisnis.

    Disaring di BALASAN, bukan hanya disembunyikan di tampilan: menu yang
    hilang tidak mencegah siapa pun memanggil API-nya langsung. Lihat juga
    catatan di kepala modul ini.
    """
    if punya_bisnis(user):
        return data
    if isinstance(data, dict):
        return {k: saring_modal(v, user) for k, v in data.items()
                if k not in _FIELD_MODAL}
    if isinstance(data, list):
        return [saring_modal(x, user) for x in data]
    return data
