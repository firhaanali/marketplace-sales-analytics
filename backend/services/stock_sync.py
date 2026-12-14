"""
Penyelarasan stok antar marketplace — inti pengganti BigSeller.

Satu barang fisik dijual di beberapa etalase. Kalau tiap etalase menyimpan
angkanya sendiri, penjualan di satu kanal tidak mengurangi kanal lain dan
akhirnya terjadi oversell. BigSeller menyelesaikan ini dengan mencerminkan
stok gudang ke semua kanal; modul ini melakukan hal yang sama, tapi dari data
yang sudah kita punya.

MODUL INI TIDAK MENULIS KE MARKETPLACE. Ia menghitung, menampilkan, dan
menyimpan RENCANA stok (tabel `stok_rencana`) beserta pratinjau apa yang
akan dikirim. Alasannya bukan kehati-hatian umum: selama BigSeller masih
aktif, dua sistem yang sama-sama mendorong stok akan saling menimpa, dan
yang rusak bukan salah satunya melainkan angka stok itu sendiri — tanpa
jejak siapa menulis terakhir. Dorongan sungguhan baru boleh menyala setelah
BigSeller dimatikan.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import (TikTokStockSnapshot, ShopeeStockSnapshot,
                           LazadaStockSnapshot, OAuthToken, SKUAlias, StokRencana)
from services.merek import buang_merek

logger = get_logger(__name__)

# Selisih di bawah ini diabaikan. Tanpa ambang, setiap pesanan yang baru masuk
# memicu dorongan ke semua kanal dan kuota API habis untuk perubahan yang
# akan terkoreksi sendiri pada sinkron berikutnya.
AMBANG_SELISIH = 1

LABEL_MP = {"tiktok": "TikTok Shop", "shopee": "Shopee", "lazada": "Lazada"}
_STATUS_AKTIF = {"ACTIVATE", "NORMAL", "ACTIVE", "LIVE"}
_URUTAN_MP = {"tiktok": 0, "shopee": 1, "lazada": 2}

_SNAPSHOT = (
    ("tiktok", TikTokStockSnapshot, "stock_committed", "tiktok_product_id", "tiktok_sku_id"),
    ("shopee", ShopeeStockSnapshot, "stock_reserved", "shopee_item_id", "shopee_model_id"),
    ("lazada", LazadaStockSnapshot, None, "lazada_item_id", "lazada_sku_id"),
)

# Lazada menerima maks 50 SKU per panggilan price_quantity/update.
_LAZADA_PER_PANGGILAN = 50


def _kunci(sku: str | None) -> str | None:
    s = (sku or "").strip()
    return s.lower() or None


# Kata jenis pakaian yang kerap jadi awalan seller_sku dan bukan nama produk.
_AWALAN_UMUM = {
    "tun", "tunik", "set", "oneset", "dress", "blouse", "outer", "kulot",
    "rok", "celana", "atasan", "inner", "kemeja", "cape", "jacket", "kaftan",
    "gamis", "baju", "setelan", "crop", "midi", "maxi",
}


def _nama_model(nama: str | None) -> str | None:
    if not nama:
        return None
    teks = buang_merek(str(nama))
    teks = teks.split("|")[0]
    kata = [k.strip(' "\'’.,-') for k in teks.split()]
    kata = [k for k in kata if k]
    if not kata:
        return None
    inti = kata[0].lower()
    return inti if len(inti) >= 3 else None


def kunci_produk(seller_sku: str | None, nama: str | None) -> str | None:
    """Kunci produk lintas marketplace.

    SKU penjual berbentuk `Nama-Warna-Ukuran` (mis. `Flamboyan-Ivory-XL`),
    sehingga bagian sebelum tanda hubung pertama adalah model produknya.
    Itu dipakai sebagai kunci karena `seller_sku` penuh berbeda per varian
    dan `product_name` berbeda penulisannya antar kanal.
    """
    dari_nama = _nama_model(nama)
    if seller_sku:
        sku = str(seller_sku).strip().lower()
        # SKU teks bebas tanpa tanda hubung ("alena dress coksu l",
        # "orange + coksu") tidak berpola Nama-Warna-Ukuran: seluruh teks
        # akan jadi kunci dan tiap varian terpisah jadi satu produk sendiri.
        if "-" not in sku and " " in sku:
            awal = sku.split()[0]
            if len(awal) >= 3 and awal not in _AWALAN_UMUM and nama and awal in nama.lower():
                return awal
            if nama:
                return " ".join(str(nama).lower().split())
        inti = str(seller_sku).split("-")[0].strip().lower()
        # Awalan berupa JENIS PAKAIAN tidak membedakan produk. Kamila memakai
        # `Tun-`, `Tunik-`, dan `Set-` pada varian berbeda, sehingga satu
        # produk terpecah jadi tiga kunci — dan saat dipakai menerbitkan
        # listing, satu produk terbit tiga kali di marketplace tujuan.
        # Nama model dari judul lebih dapat dipercaya dalam kasus itu.
        if inti in _AWALAN_UMUM and dari_nama:
            return dari_nama
        if len(inti) >= 3:
            return inti
    return dari_nama


async def _nama_toko(db: AsyncSession) -> dict[tuple[str, str], str]:
    rows = (await db.execute(
        select(OAuthToken.marketplace, OAuthToken.shop_id, OAuthToken.shop_name)
    )).all()
    return {(r.marketplace, r.shop_id): (r.shop_name or "") for r in rows}


async def _peta_alias(db: AsyncSession) -> dict[tuple[str, str], str]:
    """(marketplace, alias_sku) → SKU master, keduanya huruf kecil.

    Tanpa ini, produk yang SKU-nya ditulis beda di Shopee dan TikTok tidak
    pernah dipasangkan — masuk "cuma di satu kanal" dan selisih stoknya tak
    terlihat. Alias yang sama sudah dipakai lookup HPP.
    """
    try:
        rows = (await db.execute(
            select(SKUAlias.marketplace, SKUAlias.alias_sku, SKUAlias.canonical_sku)
        )).all()
    except Exception as e:
        await db.rollback()
        logger.warning("sku_alias tidak terbaca: %s", str(e)[:120])
        return {}
    peta = {}
    for r in rows:
        a, c = _kunci(r.alias_sku), _kunci(r.canonical_sku)
        if a and c:
            peta[(r.marketplace, a)] = c
    return peta


_TABEL_STOK = ("tiktok_stock_snapshot", "shopee_stock_snapshot", "lazada_stock_snapshot", "sku_alias", "oauth_tokens")


async def kumpulkan_stok(db: AsyncSession, segar: bool = False) -> tuple[dict[str, dict[str, dict]], dict[str, str]]:
    """Cached until a snapshot, alias, or shop row changes (services/cache_tabel.py). Paths that write stock to a
    store pass segar=True."""
    from services import cache_tabel
    return await cache_tabel.ambil(db, "kumpulkan_stok", _TABEL_STOK, lambda: _kumpulkan_stok(db), segar=segar)


async def _kumpulkan_stok(db: AsyncSession) -> tuple[dict[str, dict[str, dict]], dict[str, str]]:
    """Stok per kanal per SKU dari ketiga snapshot.

    Kanal = satu ETALASE TOKO, bukan satu marketplace. Dua toko TikTok yang
    menjual SKU sama masing-masing memajang stok gudang yang sama; kalau
    keduanya dijumlah (70 + 70 = 140), target ikut berlipat dan dorongan stok
    ke kanal lain menjanjikan barang yang tidak ada — oversell. Selama sebuah
    marketplace baru punya satu toko, kuncinya tetap nama marketplace.

    Stok kanal = jumlah listing AKTIF saja. Listing nonaktif/diblokir/sudah
    hilang yang ber-SKU sama (mis. Freesia lama yang dibekukan) dulu ikut
    dijumlah, sehingga kanal tampil punya stok yang tidak bisa dibeli siapa
    pun. Stok nonaktif hanya dipakai bila kanal itu tidak punya listing aktif
    sama sekali, dan dilaporkan terpisah (`tersedia_nonaktif`).

    `total` = jumlah stock_qty listing aktif, TERMASUK unit terkunci promo —
    angka yang ditulis mesin pengirim stok dan satu-satunya yang setara
    dengan `tersedia` gudang. `tersedia` (di luar promo) hanya untuk tampilan:
    membandingkannya dengan gudang membuat SKU yang sedang flash sale tampak
    selisih/habis padahal barangnya ada dan terjual lewat promo.

    Returns (kanal, label): kanal[kunci_kanal][sku] = {tersedia, terkunci,
    total, tersedia_nonaktif, aktif, nama, sku_asli, marketplace, shop_id,
    listing: [...]}.
    """
    kanal: dict[str, dict[str, dict]] = {}
    label: dict[str, str] = {}
    nama_toko = await _nama_toko(db)
    alias = await _peta_alias(db)

    for mp, model, kolom_kunci, kol_produk, kol_varian in _SNAPSHOT:
        kolom = [model.seller_sku, model.stock_available, model.stock_qty, model.status,
                 model.shop_id, model.product_name, model.fetched_at,
                 getattr(model, kol_produk).label("pid"),
                 getattr(model, kol_varian).label("vid")]
        if kolom_kunci:
            kolom.append(getattr(model, kolom_kunci).label("terkunci"))
        if hasattr(model, "gudang"):
            kolom.append(model.gudang.label("gudang"))
        try:
            rows = (await db.execute(select(*kolom))).all()
        except Exception as e:
            await db.rollback()
            logger.warning("snapshot %s tidak terbaca: %s", mp, str(e)[:120])
            continue
        banyak_toko = len({r.shop_id for r in rows}) > 1
        for r in rows:
            k0 = _kunci(r.seller_sku)
            if not k0:
                continue
            k = alias.get((mp, k0), k0)
            if banyak_toko:
                kk = f"{mp}:{r.shop_id or '?'}"
                toko = nama_toko.get((mp, r.shop_id)) or r.shop_id or "toko ?"
                label[kk] = f"{LABEL_MP[mp]} · {toko}"
            else:
                kk = mp
                label[kk] = LABEL_MP[mp]
            aktif = str(r.status or "").upper() in _STATUS_AKTIF
            stok = int(r.stock_available or 0)
            kunci_promo = int(getattr(r, "terkunci", 0) or 0) if kolom_kunci else 0
            total = int(r.stock_qty or 0)
            e = kanal.setdefault(kk, {}).setdefault(k, {
                "tersedia": 0, "terkunci": 0, "total": 0, "tersedia_nonaktif": 0,
                "_terkunci_nonaktif": 0, "_total_nonaktif": 0, "aktif": False,
                "nama": None, "sku_asli": None,
                "marketplace": mp, "shop_id": r.shop_id, "listing": [],
            })
            if e["sku_asli"] is None and k0 == k:
                e["sku_asli"] = str(r.seller_sku).strip()
            if aktif:
                e["tersedia"] += stok
                e["terkunci"] += kunci_promo
                e["total"] += total
                e["aktif"] = True
                e["nama"] = r.product_name or e["nama"]
            else:
                e["tersedia_nonaktif"] += stok
                e["_terkunci_nonaktif"] += kunci_promo
                e["_total_nonaktif"] += total
                e["nama"] = e["nama"] or r.product_name
            e["listing"].append({
                "produk_id": str(r.pid), "varian_id": str(r.vid), "stok": stok,
                # Angka yang DITULIS saat stok dikirim (stok terkunci promo
                # termasuk di dalamnya); "stok" = total − terkunci.
                "stok_total": total, "terkunci": kunci_promo,
                "aktif": aktif, "status": r.status,
                "dilihat": r.fetched_at.isoformat() if r.fetched_at else None,
                # Hanya TikTok: alamat tulis update_inventory (None = belum terbaca)
                "gudang": getattr(r, "gudang", None),
            })

    # Kanal tanpa listing aktif sama sekali: tampilkan stok nonaktifnya
    # (dicoret di halaman) supaya tetap terlihat, tapi tidak dianggap aktif.
    for per_sku in kanal.values():
        for e in per_sku.values():
            if not e["aktif"]:
                e["tersedia"] = e["tersedia_nonaktif"]
                e["terkunci"] = e["_terkunci_nonaktif"]
                e["total"] = e["_total_nonaktif"]
                e["tersedia_nonaktif"] = 0
            del e["_terkunci_nonaktif"], e["_total_nonaktif"]
    return kanal, label


def _urut_kanal(keys) -> list[str]:
    return sorted(keys, key=lambda k: (_URUTAN_MP.get(k.split(":")[0], 9), k))


def _nilai_sku(per: dict[str, dict], gudang: dict | None = None) -> dict:
    """Saran target & tanda masalah untuk satu SKU dari stok tiap kanalnya.

    SKU yang sudah dihitung di Stok Gudang: saran = TERSEDIA gudang (fisik −
    pesanan terbuka), dan kanal mana pun yang berbeda — termasuk satu-satunya
    kanal — dianggap tertinggal.

    SKU yang belum dihitung: saran = stok TERTINGGI di antara kanal aktif.
    Itu hanya benar untuk penyelarasan SEKALI selagi BigSeller mencerminkan
    stok gudangnya ke semua kanal. Untuk penyelarasan terus-menerus aturan
    ini membuat oversell: pesanan 2 di TikTok (10 → 8) "dikembalikan" ke 10
    oleh Shopee yang masih 10. Karena itu SKU perlu dihitung dulu sebelum
    pengiriman stok dinyalakan.

    Semua perbandingan memakai TOTAL kanal (termasuk unit terkunci promo) —
    satuan yang ditulis mesin pengirim. Angka di luar promo membuat SKU yang
    sedang flash sale tampak selisih/habis padahal barangnya ada.
    """
    aktif = {kk: e for kk, e in per.items() if e["aktif"]}
    dua_kanal = len(aktif) >= 2
    if gudang and gudang.get("dihitung"):
        saran = gudang["tersedia"]
        return {
            "saran": saran,
            "sumber_saran": "gudang",
            "selisih": any(abs(saran - e["total"]) >= AMBANG_SELISIH
                           for e in aktif.values()),
            "habis_palsu": saran > 0 and any(e["total"] == 0 for e in aktif.values()),
            "satu_kanal": not dua_kanal,
        }
    saran = max((e["total"] for e in aktif.values()), default=None)
    return {
        "saran": saran,
        "sumber_saran": "kanal",
        "selisih": dua_kanal and any(abs(saran - e["total"]) >= AMBANG_SELISIH
                                     for e in aktif.values()),
        "habis_palsu": dua_kanal and (saran or 0) > 0
                       and any(e["total"] == 0 for e in aktif.values()),
        "satu_kanal": not dua_kanal,
    }


async def hitung_rencana(db: AsyncSession) -> dict:
    kanal, label = await kumpulkan_stok(db)
    semua = set().union(*(set(v) for v in kanal.values())) if kanal else set()
    rencana, selaras, hanya_satu = [], 0, 0
    for k in sorted(semua):
        ada = {m: kanal[m][k] for m in kanal if k in kanal[m] and kanal[m][k]["aktif"]}
        if len(ada) < 2:
            hanya_satu += 1
            continue
        target = max(v["total"] for v in ada.values())
        beda = {m: target - v["total"] for m, v in ada.items()
                if abs(target - v["total"]) >= AMBANG_SELISIH}
        if not beda:
            selaras += 1
            continue
        # Stok yang sudah dikunci promo tidak boleh dilangkahi: menurunkan
        # angka di bawahnya ditolak marketplace dan menyisakan selisih diam.
        rencana.append({
            "seller_sku": k,
            "target": target,
            "sekarang": {m: v["total"] for m, v in ada.items()},
            "terkunci_promo": {m: v["terkunci"] for m, v in ada.items() if v["terkunci"]},
            "perubahan": beda,
            "selisih_terbesar": max(abs(x) for x in beda.values()),
        })

    rencana.sort(key=lambda x: -x["selisih_terbesar"])
    return {
        "sku_diperiksa": len(semua),
        "sudah_selaras": selaras,
        "hanya_satu_kanal": hanya_satu,
        "perlu_diselaraskan": len(rencana),
        "rencana": rencana[:100],
        "kanal_label": label,
        "catatan": ("Belum ada yang ditulis. Target diambil dari stok "
                    "TERTINGGI antar kanal aktif, dalam pola cermin, kanal "
                    "yang lebih rendah berarti tertinggal, bukan habis. "
                    "Jangan nyalakan dorongan selama BigSeller masih aktif: "
                    "dua sistem yang sama-sama menulis akan saling menimpa."),
    }


SARINGAN = ("semua", "selisih", "habis", "satu_kanal", "rencana")


async def _muat_gudang(db: AsyncSession) -> dict[str, dict]:
    """Angka Stok Gudang per SKU; {} bila tabelnya belum ada (migrasi 049) —
    halaman ini tetap jalan dengan saran dari kanal."""
    # Impor di sini: services.stok_gudang memakai kumpulkan_stok dari modul ini.
    from services.stok_gudang import hitung_gudang
    try:
        gudang, _ = await hitung_gudang(db)
    except Exception as e:
        await db.rollback()
        logger.warning("stok gudang tidak terbaca: %s", str(e)[:120])
        return {}
    return gudang


async def _muat_rencana(db: AsyncSession) -> dict[str, StokRencana]:
    try:
        rows = (await db.execute(select(StokRencana))).scalars().all()
    except Exception as e:
        await db.rollback()
        logger.warning("stok_rencana tidak terbaca: %s", str(e)[:120])
        return {}
    return {r.seller_sku: r for r in rows}


async def muat_produk(db: AsyncSession, q: str | None = None, saring: str = "semua",
                      page: int = 1, per_page: int = 50) -> dict:
    kanal, label = await kumpulkan_stok(db)
    rencana = await _muat_rencana(db)
    gudang = await _muat_gudang(db)
    semua_sku = set().union(*(set(v) for v in kanal.values())) if kanal else set()

    produk: dict[str, dict] = {}
    ringkas = {"produk": 0, "sku": len(semua_sku), "selisih": 0, "habis": 0,
               "satu_kanal": 0, "rencana": 0, "gudang": 0}
    # Urut: nama produk diambil dari SKU pertama yang punya nama — tanpa urutan
    # tetap, nama itu berganti tiap proses (urutan set acak per proses).
    for k in sorted(semua_sku):
        per = {kk: kanal[kk][k] for kk in kanal if k in kanal[kk]}
        g = gudang.get(k)
        nilai = _nilai_sku(per, g)
        nama = (next((e["nama"] for kk, e in per.items()
                      if kk.startswith("tiktok") and e["nama"]), None)
                or next((e["nama"] for e in per.values() if e["nama"]), None))
        r = rencana.get(k)
        baris = {
            "seller_sku": k,
            "kanal": {kk: {"stok": e["total"], "terkunci": e["terkunci"],
                           "aktif": e["aktif"], "listing": len(e["listing"]),
                           "stok_nonaktif": e["tersedia_nonaktif"],
                           "detail": e["listing"]}
                      for kk, e in per.items()},
            **nilai,
            "gudang": ({"fisik": g["fisik"], "dipesan": g["dipesan"], "tersedia": g["tersedia"]}
                       if g and g["dihitung"] else None),
            "rencana": r.stok_target if r else None,
        }
        ringkas["selisih"] += nilai["selisih"]
        ringkas["habis"] += nilai["habis_palsu"]
        ringkas["satu_kanal"] += nilai["satu_kanal"]
        ringkas["gudang"] += nilai["sumber_saran"] == "gudang"
        ringkas["rencana"] += r is not None

        pk = kunci_produk(k, nama) or k
        p = produk.setdefault(pk, {"kunci": pk, "nama": nama, "sku": []})
        p["nama"] = p["nama"] or nama
        p["sku"].append(baris)
    ringkas["produk"] = len(produk)

    if saring not in SARINGAN:
        saring = "semua"
    cocok = {
        "semua": lambda b: True,
        "selisih": lambda b: b["selisih"],
        "habis": lambda b: b["habis_palsu"],
        "satu_kanal": lambda b: b["satu_kanal"],
        "rencana": lambda b: b["rencana"] is not None,
    }[saring]
    kata = (q or "").strip().lower()

    daftar = []
    for p in produk.values():
        if not any(cocok(b) for b in p["sku"]):
            continue
        if kata and kata not in (p["nama"] or "").lower() and kata not in p["kunci"] \
                and not any(kata in b["seller_sku"] for b in p["sku"]):
            continue
        p["sku"].sort(key=lambda b: b["seller_sku"])
        total = {}
        for b in p["sku"]:
            for kk, v in b["kanal"].items():
                total[kk] = total.get(kk, 0) + v["stok"]
        p["total"] = total
        p["n_selisih"] = sum(b["selisih"] for b in p["sku"])
        p["n_habis"] = sum(bool(b["habis_palsu"]) for b in p["sku"])
        p["n_rencana"] = sum(b["rencana"] is not None for b in p["sku"])
        daftar.append(p)

    daftar.sort(key=lambda p: (-p["n_habis"], -p["n_selisih"], (p["nama"] or p["kunci"]).lower(), p["kunci"]))
    total_produk = len(daftar)
    awal = (page - 1) * per_page
    return {
        "ringkasan": ringkas,
        "kanal": _urut_kanal(label),
        "kanal_label": label,
        "total": total_produk,
        "page": page,
        "per_page": per_page,
        "produk": daftar[awal:awal + per_page],
    }


class RencanaTidakValid(ValueError):
    pass


async def simpan_rencana(db: AsyncSession, items: list[dict], oleh: str) -> list[dict]:
    """Simpan stok target per SKU sebagai RENCANA — tidak dikirim ke mana pun.

    Angka tiap kanal saat ini ikut dicatat (`stok_saat_dibuat`): rencana bisa
    menunggu berjam-jam, dan pesanan yang masuk di antaranya membuat target
    yang dulu benar jadi terlalu tinggi. Pratinjau memakainya untuk memberi
    tahu, bukan diam-diam mengirim angka basi.
    """
    kanal, _ = await kumpulkan_stok(db, segar=True)
    hasil = []
    for it in items:
        k = _kunci(it.get("seller_sku"))
        target = it.get("stok_target")
        if not k:
            raise RencanaTidakValid("seller_sku kosong")
        if not isinstance(target, int) or isinstance(target, bool) or not 0 <= target <= 1_000_000:
            raise RencanaTidakValid(f"{k}: stok harus bilangan bulat 0–1.000.000")
        per = {kk: kanal[kk][k]["total"] for kk in kanal if k in kanal[kk]}
        if not per:
            raise RencanaTidakValid(f"{k}: SKU tidak ditemukan di kanal mana pun")
        stmt = pg_insert(StokRencana).values(
            seller_sku=k, stok_target=target, stok_saat_dibuat=per,
            diubah_oleh=oleh, diubah_at=datetime.now(timezone.utc),
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["seller_sku"],
            set_={"stok_target": stmt.excluded.stok_target,
                  "stok_saat_dibuat": stmt.excluded.stok_saat_dibuat,
                  "diubah_oleh": stmt.excluded.diubah_oleh,
                  "diubah_at": stmt.excluded.diubah_at},
        )
        await db.execute(stmt)
        hasil.append({"seller_sku": k, "stok_target": target, "stok_saat_dibuat": per})
    return hasil


async def hapus_rencana(db: AsyncSession, seller_skus: list[str] | None) -> int:
    stmt = delete(StokRencana)
    if seller_skus is not None:
        stmt = stmt.where(StokRencana.seller_sku.in_([_kunci(s) for s in seller_skus if _kunci(s)]))
    return (await db.execute(stmt)).rowcount or 0


async def pratinjau_rencana(db: AsyncSession) -> dict:
    """Apa yang AKAN dikirim ke tiap kanal bila rencana diterapkan — tanpa
    mengirim apa pun.

    Per SKU per kanal: dari → menjadi, ditolak bila di bawah stok terkunci
    promo, dan peringatan bila stok kanal sudah berubah sejak rencana dibuat.
    """
    kanal, label = await kumpulkan_stok(db, segar=True)
    rencana = await _muat_rencana(db)

    daftar = []
    produk_kirim: dict[str, set[str]] = {}
    listing_kirim: dict[str, int] = {}
    n_ditolak = 0
    for k in sorted(rencana):
        r = rencana[k]
        per = {kk: kanal[kk][k] for kk in _urut_kanal(kanal) if k in kanal[kk]}
        awal = r.stok_saat_dibuat or {}
        berubah = {kk: {"saat_rencana": awal[kk], "sekarang": e["total"]}
                   for kk, e in per.items() if kk in awal and awal[kk] != e["total"]}
        perubahan = []
        for kk, e in per.items():
            alasan = None
            if not e["aktif"]:
                # Mengirim stok ke listing beku/terhapus tidak menjual apa pun
                # dan biasanya ditolak; dilewati.
                status = "dilewati"
                alasan = "tidak ada listing aktif di kanal ini"
            elif r.stok_target < e["terkunci"]:
                status = "ditolak"
                alasan = (f"di bawah stok terkunci promo ({e['terkunci']}), "
                          "marketplace akan menolak")
                n_ditolak += 1
            elif r.stok_target == e["total"]:
                status = "tetap"
            else:
                status = "akan_dikirim"
                aktif_saja = [l for l in e["listing"] if l["aktif"]]
                produk_kirim.setdefault(kk, set()).update(l["produk_id"] for l in aktif_saja)
                listing_kirim[kk] = listing_kirim.get(kk, 0) + len(aktif_saja)
            perubahan.append({
                "kanal": kk, "dari": e["total"], "menjadi": r.stok_target,
                "status": status, "alasan": alasan, "aktif": e["aktif"],
                "listing": sum(1 for l in e["listing"] if l["aktif"]),
                "listing_nonaktif": sum(1 for l in e["listing"] if not l["aktif"]),
            })
        daftar.append({
            "seller_sku": k,
            "stok_target": r.stok_target,
            "diubah_oleh": r.diubah_oleh,
            "diubah_at": r.diubah_at.isoformat() if r.diubah_at else None,
            "berubah_sejak_rencana": berubah,
            "hilang": not per,
            "perubahan": perubahan,
        })

    # Prasyarat yang belum terpenuhi untuk benar-benar mengirim. TikTok menulis
    # stok PER GUDANG: tanpa warehouse_id tidak ada alamat tujuan, dan dengan
    # >1 gudang perlu aturan pembagian yang belum diputuskan.
    tanpa_gudang, banyak_gudang = set(), set()
    for d in daftar:
        for p in d["perubahan"]:
            if p["status"] != "akan_dikirim" or not p["kanal"].startswith("tiktok"):
                continue
            for l in kanal[p["kanal"]][d["seller_sku"]]["listing"]:
                if not l["aktif"]:
                    continue
                g = l.get("gudang") or []
                if not g:
                    tanpa_gudang.add(d["seller_sku"])
                elif len(g) > 1:
                    banyak_gudang.add(d["seller_sku"])
    prasyarat = []
    if tanpa_gudang:
        prasyarat.append(f"{len(tanpa_gudang)} SKU TikTok belum punya warehouse_id, "
                         "jalankan refresh inventory TikTok sekali.")
    if banyak_gudang:
        prasyarat.append(f"{len(banyak_gudang)} SKU TikTok tersebar di >1 gudang, "
                         "perlu aturan pembagian stok antar gudang sebelum dikirim.")

    panggilan = {}
    for kk in _urut_kanal(set(produk_kirim) | set(listing_kirim)):
        if kk.startswith("lazada"):
            panggilan[kk] = math.ceil(listing_kirim.get(kk, 0) / _LAZADA_PER_PANGGILAN)
        else:
            panggilan[kk] = len(produk_kirim.get(kk, ()))

    return {
        "terapkan_aktif": False,
        "jumlah_rencana": len(daftar),
        "akan_dikirim": sum(1 for d in daftar for p in d["perubahan"]
                            if p["status"] == "akan_dikirim"),
        "ditolak": n_ditolak,
        "basi": sum(1 for d in daftar if d["berubah_sejak_rencana"]),
        "panggilan_api": panggilan,
        "prasyarat": prasyarat,
        "kanal_label": label,
        "rencana": daftar,
        "catatan": ("BELUM ADA YANG DIKIRIM. Pengiriman ke marketplace sengaja "
                    "dimatikan selama BigSeller masih aktif. Sebelum dinyalakan: "
                    "matikan BigSeller, simpan warehouse_id TikTok di snapshot "
                    "(wajib untuk update stok TikTok), lalu uji 1 SKU."),
    }
