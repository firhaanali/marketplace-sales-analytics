from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import OAuthToken, TikTokStockSnapshot
from services.tiktok_client import TikTokClient

logger = get_logger(__name__)

# Jalur yang TERBUKTI hidup lewat probe 14 Okt 2026. Versi lain
# (202406 shop, 202409 shop_products, 202409 shop_skus) membalas
# `36009004 Invalid API version` — jangan dicoba lagi tanpa alasan.
PATH_PRODUK = "/analytics/202405/shop_products/performance"
PATH_TOKO = "/analytics/202405/shop/performance"


# Halaman penuh. Tanpa `page_size` eksplisit, API memberi 10 baris per
# halaman — membaca 1373 video akan butuh 138 panggilan.
UKURAN_HALAMAN = 100


def _token_halaman(n: int) -> str:
    """Token paginasi untuk halaman ke-`n`, disusun sendiri.

    Kontrak paginasi Analytics dipastikan lewat uji 4 strategi berdampingan
    (`/sync/probe-paginasi-analytics`), bukan ditebak:
      * `page_size` DIPATUHI — 100 berarti 100 baris.
      * `page_token` MEMAJUKAN halaman.
      * `page_number` sebagai parameter langsung DIABAIKAN — halaman 2-4
        mengembalikan isi yang sama persis dengan halaman 1 (0 id baru),
        padahal jumlah barisnya terlihat benar. Menghitung baris saja akan
        menyimpulkan "berhasil"; yang membongkarnya adalah menghitung id BARU.

    Gabungan `page_size` + token memberi 100 id baru tiap halaman.

    Koreksi catatan lama: token TIDAK "selalu sama". Kesimpulan itu diambil
    dari SATU kali panggilan sehingga hanya token pertama yang pernah terlihat.
    """
    import base64
    return base64.b64encode(f"page_number={n}".encode()).decode()


async def _shop_id_analytics(db: AsyncSession) -> str | None:
    return (await db.execute(
        select(OAuthToken.shop_id).where(
            OAuthToken.marketplace == "tiktok",
            OAuthToken.is_active == True,  # noqa: E712
        ).limit(1)
    )).scalar_one_or_none()


async def performa_produk(db: AsyncSession, hari: int = 30,
                          maks_halaman: int = 20,
                          semua: bool = False) -> dict:
    shop_id = await _shop_id_analytics(db)
    if not shop_id:
        return {"status": "belum_terotorisasi",
                "langkah": "Buka /api/tiktok/oauth/auth di browser."}

    akhir = date.today()
    mulai = akhir - timedelta(days=hari)
    params = {"start_date_ge": mulai.isoformat(), "end_date_lt": akhir.isoformat()}

    produk: list[dict] = []
    client = await TikTokClient.from_db(db, shop_id, app="main")
    async with client:
        for n in range(1, maks_halaman + 1):
            p = dict(params)
            p["page_size"] = UKURAN_HALAMAN
            if n > 1:
                p["page_token"] = _token_halaman(n)
            data = await client._get(PATH_PRODUK, p)
            batch = data.get("products") or []
            produk.extend(batch)
            # Berhenti saat halaman kosong ATAU sudah mencakup total_count —
            # BUKAN saat token berubah, karena tokennya memang tak pernah
            # berubah (lihat `_token_halaman`).
            if not batch or len(produk) >= int(data.get("total_count") or 0):
                break
        tanggal_data = data.get("latest_available_date")

    # Nama & stok dari snapshot kita sendiri — Analytics hanya memberi id.
    snap = (await db.execute(
        select(TikTokStockSnapshot.tiktok_product_id,
               TikTokStockSnapshot.product_name,
               TikTokStockSnapshot.stock_available)
        .where(TikTokStockSnapshot.status == "ACTIVATE")
    )).all()
    nama: dict[str, str] = {}
    stok: dict[str, int] = {}
    for pid, nm, st in snap:
        k = str(pid)
        nama.setdefault(k, nm or "")
        stok[k] = stok.get(k, 0) + int(st or 0)

    baris = []
    dilewati_mati = 0
    for p in produk:
        pid = str(p.get("id"))
        # Listing yang tidak ada di snapshot AKTIF dan tanpa stok adalah
        # produk lama/nonaktif. Analytics tetap mengembalikannya, dan tanpa
        # saringan ini 77 dari 100 baris pertama hanya berisi id tanpa nama —
        # menenggelamkan segelintir produk yang benar-benar perlu ditindak.
        if not semua and pid not in nama and stok.get(pid, 0) == 0:
            dilewati_mati += 1
            continue
        ctr = float(p.get("click_through_rate") or 0)
        orders = int(p.get("orders") or 0)
        terjual = int(p.get("units_sold") or 0)
        gmv = float((p.get("gmv") or {}).get("amount") or 0)
        baris.append({
            "produk": nama.get(pid) or f"(id {pid})",
            "tiktok_product_id": pid,
            "ctr": ctr, "orders": orders, "units_sold": terjual,
            "gmv": gmv, "stok": stok.get(pid, 0),
        })

    # Ambang relatif terhadap toko sendiri, bukan angka mutlak dari luar:
    # "CTR bagus" berbeda jauh antar kategori dan antar pasar.
    ctr_ada = sorted(b["ctr"] for b in baris if b["ctr"] > 0)
    ctr_tengah = ctr_ada[len(ctr_ada) // 2] if ctr_ada else 0.0

    for b in baris:
        if b["units_sold"] > 0:
            b["diagnosis"] = "bergerak"
        elif b["ctr"] == 0:
            b["diagnosis"] = "tidak terpapar"
        elif b["ctr"] >= ctr_tengah:
            b["diagnosis"] = "dilihat tapi tak dibeli"
        else:
            b["diagnosis"] = "kurang menarik perhatian"

    urut = {"tidak terpapar": 0, "dilihat tapi tak dibeli": 1,
            "kurang menarik perhatian": 2, "bergerak": 3}
    baris.sort(key=lambda b: (urut[b["diagnosis"]], -b["stok"]))

    ringkas: dict[str, int] = {}
    for b in baris:
        ringkas[b["diagnosis"]] = ringkas.get(b["diagnosis"], 0) + 1

    return {
        "status": "ok",
        "rentang": params,
        "data_terakhir": tanggal_data,
        "ctr_tengah": round(ctr_tengah, 4),
        "ringkas": ringkas,
        "dilewati_listing_mati": dilewati_mati,
        "produk": baris,
        "catatan": ("`tidak terpapar` = butuh eksposur (iklan/konten/promo). "
                    "`dilihat tapi tak dibeli` = butuh perbaikan harga, foto, "
                    "atau deskripsi, bukan iklan."),
    }


PATH_VIDEO = "/analytics/202409/shop_videos/performance"


async def performa_video(db: AsyncSession, hari: int = 30,
                         maks_halaman: int = 20) -> dict:
    shop_id = await _shop_id_analytics(db)
    if not shop_id:
        return {"status": "belum_terotorisasi",
                "langkah": "Buka /api/tiktok/oauth/auth di browser."}

    akhir = date.today()
    mulai = akhir - timedelta(days=hari)
    params = {"start_date_ge": mulai.isoformat(), "end_date_lt": akhir.isoformat()}

    video: list[dict] = []
    data: dict = {}
    client = await TikTokClient.from_db(db, shop_id, app="main")
    async with client:
        for n in range(1, maks_halaman + 1):
            p = dict(params)
            p["page_size"] = UKURAN_HALAMAN
            if n > 1:
                p["page_token"] = _token_halaman(n)
            data = await client._get(PATH_VIDEO, p)
            batch = data.get("videos") or []
            video.extend(batch)
            if not batch or len(video) >= int(data.get("total_count") or 0):
                break

    baris = []
    for v in video:
        gmv = float((v.get("gmv") or {}).get("amount") or 0)
        produk = [p.get("name") or str(p.get("id")) for p in (v.get("products") or [])]
        baris.append({
            "video_id": str(v.get("id")),
            "gmv": gmv,
            "ctr": float(v.get("click_through_rate") or 0),
            "produk": produk[:4],
            "jumlah_produk": len(produk),
        })

    baris.sort(key=lambda b: -b["gmv"])
    menjual = [b for b in baris if b["gmv"] > 0]
    total_gmv = sum(b["gmv"] for b in baris)

    # Berapa video teratas yang menyumbang separuh GMV — ukuran seberapa
    # terpusat hasilnya. Kalau segelintir video membawa sebagian besar uang,
    # menirunya lebih berharga daripada menambah jumlah unggahan.
    jalan, n_separuh = 0.0, 0
    for b in baris:
        if jalan >= total_gmv / 2:
            break
        jalan += b["gmv"]
        n_separuh += 1

    return {
        "status": "ok",
        "rentang": params,
        "data_terakhir": data.get("latest_available_date"),
        "video_terbaca": len(baris),
        "video_menghasilkan_gmv": len(menjual),
        "total_gmv": total_gmv,
        "video_penyumbang_separuh_gmv": n_separuh,
        "teratas": baris[:25],
        "catatan": ("Diurut berdasarkan GMV, bukan tontonan, video paling "
                    "ditonton belum tentu paling menjual."),
    }


async def cakupan_konten(db: AsyncSession, hari: int = 30) -> dict:
    prod = await performa_produk(db, hari=hari)
    if prod.get("status") != "ok":
        return prod

    # Video dibaca langsung dari sumbernya, BUKAN lewat `performa_video` —
    # fungsi itu hanya mengembalikan 25 teratas, sementara rekap per produk
    # butuh seluruh 1.273 video. Memanggilnya hanya akan membuang satu putaran
    # paginasi penuh untuk hasil yang lalu dibuang.
    #
    # Penyandingan memakai id produk, bukan nama: nama bisa berubah di
    # marketplace sementara id tidak.
    per_produk: dict[str, dict] = {}
    shop_id = await _shop_id_analytics(db)
    if not shop_id:
        return {"status": "belum_terotorisasi"}
    akhir = date.today()
    params = {"start_date_ge": (akhir - timedelta(days=hari)).isoformat(),
              "end_date_lt": akhir.isoformat()}
    client = await TikTokClient.from_db(db, shop_id, app="main")
    async with client:
        for n in range(1, 21):
            p = dict(params)
            p["page_size"] = UKURAN_HALAMAN
            if n > 1:
                p["page_token"] = _token_halaman(n)
            data = await client._get(PATH_VIDEO, p)
            batch = data.get("videos") or []
            for v in batch:
                gmv = float((v.get("gmv") or {}).get("amount") or 0)
                for pr in (v.get("products") or []):
                    pid = str(pr.get("id"))
                    r = per_produk.setdefault(pid, {"video": 0, "gmv_video": 0.0,
                                                    "nama": pr.get("name") or ""})
                    r["video"] += 1
                    r["gmv_video"] += gmv
            if not batch:
                break

    baris = []
    for b in prod.get("produk", []):
        pid = b["tiktok_product_id"]
        k = per_produk.get(pid, {"video": 0, "gmv_video": 0.0})
        terjual = b["units_sold"]
        n_video = k["video"]
        if terjual > 0:
            d = "bekerja"
        elif n_video == 0:
            d = "belum pernah ada kontennya"
        else:
            d = "sudah ada konten, tetap sepi"
        baris.append({
            "produk": b["produk"], "tiktok_product_id": pid,
            "video": n_video, "gmv_dari_video": k["gmv_video"],
            "ctr": b["ctr"], "units_sold": terjual, "stok": b["stok"],
            "diagnosis": d,
        })

    urut = {"belum pernah ada kontennya": 0, "sudah ada konten, tetap sepi": 1, "bekerja": 2}
    baris.sort(key=lambda x: (urut[x["diagnosis"]], -x["stok"]))
    ringkas: dict[str, int] = {}
    for b in baris:
        ringkas[b["diagnosis"]] = ringkas.get(b["diagnosis"], 0) + 1

    return {
        "status": "ok",
        "rentang": params,
        "produk_dengan_video": len(per_produk),
        "ringkas": ringkas,
        "produk": baris,
        "catatan": ("`belum pernah ada kontennya` = buat video dulu; menurunkan "
                    "harga percuma kalau tak ada yang tahu produknya ada. "
                    "`sudah ada konten, tetap sepi` = menambah video hanya "
                    "mengulang hasil yang sama, periksa harga, foto, deskripsi."),
    }


# Nama field tingkat toko BELUM pernah dilihat langsung — probe hanya
# merekam 300 karakter pertama. Jadi tiap metrik dicari lewat beberapa
# ejaan yang masuk akal, dan `kunci_tak_dikenal` di hasil memuat sisa field
# yang tak terpetakan. Satu panggilan nyata cukup untuk memastikan
# pemetaannya; selama belum, yang hilang tampil sebagai None — BUKAN 0,
# supaya "tidak terbaca" tidak pernah tersaji sebagai "turun ke nol".
_EJAAN = {
    "gmv": ("gmv",),
    "pesanan": ("orders", "order_cnt", "sku_orders"),
    "unit": ("units_sold", "sku_units_sold"),
    "pengunjung": ("visitors", "product_page_visitors", "shop_visitors"),
    "dilihat": ("page_views", "product_page_views", "views"),
    "pembeli": ("buyers", "customers"),
    "ctr": ("click_through_rate", "ctr"),
    "nilai_rata_pesanan": ("avg_order_value", "average_order_value"),
}


def _nilai(sumber: dict, ejaan: tuple[str, ...]):
    """Ambil angka dari field pertama yang ADA, bukan yang pertama benar.

    `or` tidak dipakai untuk memilih antar-ejaan: nol yang sah akan
    terlewat dan jatuh ke ejaan berikutnya. Yang menentukan adalah
    keberadaan kunci.
    """
    for k in ejaan:
        if k not in sumber:
            continue
        v = sumber[k]
        if isinstance(v, dict):
            v = v.get("amount")
        if v is None or v == "":
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    return None


async def _ambil_toko(client, mulai: date, akhir: date) -> tuple[dict, str | None]:
    data = await client._get(PATH_TOKO, {"start_date_ge": mulai.isoformat(),
                                         "end_date_lt": akhir.isoformat()})
    perf = data.get("performance")
    if isinstance(perf, dict):
        selang = perf.get("intervals")
        if isinstance(selang, list) and selang:
            # Satu rentang bisa dibalas sebagai beberapa selang harian;
            # yang dipakai adalah jumlahnya, bukan selang pertama.
            gabung: dict = {}
            for s in selang:
                for k, v in (s or {}).items():
                    if k in ("start_date", "end_date"):
                        continue
                    if isinstance(v, dict):
                        v = v.get("amount")
                    try:
                        f = float(v)
                    except (TypeError, ValueError):
                        continue
                    gabung[k] = gabung.get(k, 0.0) + f
            return gabung, data.get("latest_available_date")
        return perf, data.get("latest_available_date")
    return data if isinstance(data, dict) else {}, None


async def performa_toko(db: AsyncSession, hari: int = 7) -> dict:
    shop_id = await _shop_id_analytics(db)
    if not shop_id:
        return {"status": "belum_terotorisasi",
                "langkah": "Buka /api/tiktok/oauth/auth di browser."}

    akhir = date.today()
    mulai = akhir - timedelta(days=hari)
    mulai_lalu = mulai - timedelta(days=hari)

    client = await TikTokClient.from_db(db, shop_id, app="main")
    async with client:
        kini, tanggal_data = await _ambil_toko(client, mulai, akhir)
        lalu, _ = await _ambil_toko(client, mulai_lalu, mulai)

    def baca(sumber: dict) -> dict:
        return {nama: _nilai(sumber, ejaan) for nama, ejaan in _EJAAN.items()}

    a, b = baca(kini), baca(lalu)

    # Konversi dihitung sendiri, tidak diambil dari API — definisinya harus
    # sama antar kedua periode agar perbandingannya berarti.
    for sisi, sumber in ((a, kini), (b, lalu)):
        pv, ps = sisi.get("pengunjung"), sisi.get("pesanan")
        sisi["konversi"] = round(ps / pv * 100, 2) if pv and ps is not None else None

    perubahan = {}
    for k in set(a) | set(b):
        x, y = a.get(k), b.get(k)
        if x is None or y is None:
            perubahan[k] = None
        elif y == 0:
            perubahan[k] = None if x == 0 else 100.0
        else:
            perubahan[k] = round((x - y) / y * 100, 1)

    d_kunjung, d_konv = perubahan.get("pengunjung"), perubahan.get("konversi")
    if d_kunjung is None or d_konv is None:
        bacaan = ("Belum bisa disimpulkan: lihat `kunci_tak_dikenal`, nama "
                  "field tingkat toko belum terpetakan.")
    elif d_kunjung < -10 and d_konv > -10:
        bacaan = ("Trafik turun, minat pembeli tetap → masalah EKSPOSUR. "
                  "Perbaiki lewat konten dan iklan, bukan lewat harga.")
    elif d_konv < -10 and d_kunjung > -10:
        bacaan = ("Trafik tetap, yang beli lebih sedikit → masalah HALAMAN "
                  "PRODUK: harga, foto, stok habis, atau ulasan.")
    elif d_kunjung < -10 and d_konv < -10:
        bacaan = "Trafik DAN konversi turun bersamaan, tangani eksposur lebih dulu."
    else:
        bacaan = "Tidak ada tahap yang bergerak lebih dari 10%."

    terpetakan = {k for ejaan in _EJAAN.values() for k in ejaan}
    return {
        "status": "ok",
        "hari": hari,
        "data_terakhir": tanggal_data,
        "periode_ini": {"mulai": mulai.isoformat(), "akhir": akhir.isoformat(), **a},
        "periode_lalu": {"mulai": mulai_lalu.isoformat(), "akhir": mulai.isoformat(), **b},
        "perubahan_persen": perubahan,
        "bacaan": bacaan,
        "kunci_tak_dikenal": sorted(set(kini) - terpetakan),
        "catatan": ("None berarti TIDAK TERBACA, bukan nol. Persen dihitung "
                    "terhadap periode sebelumnya yang sama panjang."),
    }
