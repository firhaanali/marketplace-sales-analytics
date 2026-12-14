"""
Susun listing Shopee dari detail produk TikTok — cermin services/lazada_publish.

Semua bentuk di sini DIBACA dari API Shopee, bukan dari dokumentasi:
`/probe-contoh-listing` membaca satu listing yang sudah hidup di toko ini, dan
`/probe-atribut` membaca syarat kategorinya. Rantai Lazada kemarin gagal
berkali-kali justru karena syaratnya ditebak lebih dulu.

Catatan yang menentukan bentuk modul ini:
- `product/get_attributes` SUDAH DITARIK Shopee (balas 403 `api_suspended`,
  bukan 404). Penggantinya `product/get_attribute_tree` dengan parameter
  `category_id_list` — jamak, bentuk tunggalnya ditolak.
- Kategori 100370 mewajibkan dua atribut: Material (100134) dan Pattern
  (100162), keduanya daftar nilai tertutup. Merek wajib tapi ada `NoBrand`.
- Gambar harus masuk media space Shopee dulu; URL luar ditolak, sama seperti
  Lazada.
"""

from __future__ import annotations

import httpx

KATEGORI_BAKU = 100370
BERAT_CADANGAN = 0.5            # kg, sama dengan listing contoh di toko
DIMENSI_BAKU = {"package_length": 5, "package_width": 5, "package_height": 5}
MEREK_BAKU = {"brand_id": 0, "original_brand_name": "NoBrand"}

ATTR_MATERIAL = 100134
ATTR_PATTERN = 100162

# value_id dibaca dari get_attribute_tree kategori 100370. Kata kuncinya
# dicocokkan ke JUDUL produk, yang memang sudah menyebut bahannya
# ("Bahan Katun Miracle Premium", "Silk Jacquard", "Linen Angel").
MATERIAL: list[tuple[tuple[str, ...], int]] = [
    (("katun", "cotton", "poplin"), 1149),
    (("linen", "rami"), 1252),
    (("sifon", "chiffon"), 1227),
    (("renda", "lace", "brokat"), 1248),
    (("rajut", "knit"), 1243),
    (("silk", "sutra", "satin"), 1271),
    (("scuba", "sintetis", "polyester", "spandex"), 1280),
    (("denim", "jeans"), 1229),
    (("wol", "wool"), 1775),
    (("velvet", "beludru"), 1198),
]
MATERIAL_LAIN = 1257

POLA: list[tuple[tuple[str, ...], int]] = [
    (("polkadot", "polka"), 1474),
    (("batik",), 1428),
    (("bunga", "floral"), 1447),
    (("garis", "stripe", "salur"), 1495),
    (("kotak", "plaid", "tartan"), 1439),
    (("tie dye", "tiedye"), 1531),
    (("motif", "print"), 1486),
    (("polos", "plain"), 1463),
]
POLA_BAKU = 1463                # Polos — mayoritas katalog, bukan tebakan buta


def _cocok(teks: str, peta: list[tuple[tuple[str, ...], int]], baku: int) -> int:
    t = (teks or "").lower()
    for kata, nilai in peta:
        if any(k in t for k in kata):
            return nilai
    return baku


def atribut_wajib(judul: str) -> list[dict]:
    """Material + Pattern, diturunkan dari judul produk.

    Yang tidak terbaca jatuh ke "Lainnya" (material) dan "Polos" (pola) —
    bukan dikarang jadi nilai yang kelihatan spesifik padahal tidak diketahui.
    """
    return [
        {"attribute_id": ATTR_MATERIAL,
         "attribute_value_list": [{"value_id": _cocok(judul, MATERIAL, MATERIAL_LAIN)}]},
        {"attribute_id": ATTR_PATTERN,
         "attribute_value_list": [{"value_id": _cocok(judul, POLA, POLA_BAKU)}]},
    ]


def berat_kg(detail: dict) -> float:
    b = (detail or {}).get("package_weight") or {}
    try:
        f = float(str(b.get("value") or "").strip())
    except (TypeError, ValueError):
        return BERAT_CADANGAN
    return f if 0.05 <= f <= 30 else BERAT_CADANGAN


async def unggah_gambar(client, urls: list[str], maks: int = 9) -> list[str]:
    """Pindahkan gambar TikTok ke media space Shopee, kembalikan image_id.

    Satu berkas per panggilan. Gambar diunduh dulu ke memori lalu diunggah —
    Shopee tidak menerima URL luar, dan tidak ada endpoint "migrasi dari URL"
    seperti Lazada.
    """
    keluar: list[str] = []
    async with httpx.AsyncClient(timeout=30) as unduh:
        for u in [x for x in urls if x and x.startswith("http")][:maks]:
            r = await unduh.get(u)
            r.raise_for_status()
            d = await client._post_file(
                "/api/v2/media_space/upload_image",
                {"image": ("gambar.jpg", r.content, "image/jpeg")},
                {"scene": "normal"},
            )
            for info in (((d or {}).get("response") or {}).get("image_info_list") or []):
                gid = ((info or {}).get("image_info") or {}).get("image_id")
                if gid:
                    keluar.append(str(gid))
    return keluar


def _panduan(p: dict | None) -> dict:
    """Panduan ukuran dalam bentuk yang add_item terima: BERSARANG.

        {"size_chart_info": {"size_chart_id": 506591281}}

    Bukan `size_chart_id` di tingkat atas — dikirim begitu, Shopee tidak
    menganggapnya nilai panduan ukuran sama sekali dan menolak dengan
    "Size Chart is required" seolah-olah tidak ada yang dikirim.

    Dua field yang didukung, dipakai SALAH SATU:
      size_chart_id (int64)  — id template, untuk toko LOKAL  <- kita
      size_chart    (string) — id gambar, untuk toko cross-border
    """
    p = p or {}
    sid = p.get("size_chart_id")
    if sid:
        return {"size_chart_info": {"size_chart_id": int(sid)}}
    teks = str(p.get("size_chart") or "").strip()
    if teks:
        return {"size_chart_info": {"size_chart": teks}}
    return {}


def susun_item(detail: dict, harga: dict[str, float], gambar: list[str],
               logistik: list[dict], *, kategori: int = KATEGORI_BAKU,
               terbitkan: bool = False,
               panduan_ukuran: dict | None = None,
               atribut: list[dict] | None = None) -> dict:
    """Payload `product/add_item`. Belum termasuk varian (lihat susun_varian).

    `terbitkan=False` -> item_status UNLIST: listing dibuat tapi belum terlihat
    pembeli, sepadan dengan listing Lazada kemarin yang sengaja berstok 0.
    """
    from services.lazada_publish import bersihkan_deskripsi

    judul = str(detail.get("title") or "").strip()[:255]
    deskripsi = bersihkan_deskripsi(str(detail.get("description") or "")) or judul
    nilai = [h for k, h in harga.items() if k != "_default" and h] or [harga.get("_default") or 0]

    return {
        "category_id":    kategori,
        "item_name":      judul,
        "description":    deskripsi[:3000],
        "original_price": float(max(nilai)),
        "weight":         berat_kg(detail),
        "dimension":      dict(DIMENSI_BAKU),
        "item_status":    "NORMAL" if terbitkan else "UNLIST",
        "condition":      "NEW",
        "brand":          dict(MEREK_BAKU),
        "attribute_list": atribut if atribut is not None else atribut_wajib(judul),
        "image":          {"image_id_list": gambar[:9]},
        "logistic_info":  [{"logistic_id": k, "enabled": True} for k in logistik],
        "seller_stock":   [{"stock": 0}],
        # Kategori pakaian MEWAJIBKAN panduan ukuran — add_item ditolak dengan
        # `product.error_busi: Size Chart is required` tanpanya. Yang dipakai
        # adalah panduan ukuran yang SUDAH ADA di toko, diambil dari listing
        # contoh: mengarang panduan ukuran baru berarti menerbitkan ukuran yang
        # belum tentu benar ke pembeli.
        **_panduan(panduan_ukuran),
    }


def susun_varian(detail: dict, harga: dict[str, float]) -> dict:
    """Payload `product/init_tier_variation`.

    Warna & ukuran dibaca dari `sales_attributes` TikTok — bukan dari
    pemecahan seller_sku, karena sebagian produk memakai SKU yang sama untuk
    semua varian. Kombinasi warna+ukuran yang berulang dilewati: Shopee
    memetakan model lewat indeks tier, jadi kombinasi ganda tidak punya
    tempat sama sekali.
    """
    from services.lazada_publish import _dari_atribut, _warna_ukuran

    warna_urut: list[str] = []
    ukuran_urut: list[str] = []
    model: list[dict] = []
    dipakai: set[tuple[str, str]] = set()
    dilewati: list[str] = []

    for s in detail.get("skus") or []:
        sku = str(s.get("seller_sku") or "").strip()
        if not sku:
            continue
        warna, ukuran = _dari_atribut(s)
        if not warna and not ukuran:
            warna, ukuran = _warna_ukuran(sku)
        warna = (warna or "Default")[:20]
        ukuran = (ukuran or "All Size")[:20]

        kunci = (warna.lower(), ukuran.lower())
        if kunci in dipakai:
            dilewati.append(sku)
            continue
        dipakai.add(kunci)

        if warna not in warna_urut:
            warna_urut.append(warna)
        if ukuran not in ukuran_urut:
            ukuran_urut.append(ukuran)

        model.append({
            "tier_index":     [warna_urut.index(warna), ukuran_urut.index(ukuran)],
            "original_price": float(harga.get(sku) or harga.get("_default") or 0),
            "model_sku":      sku[:100],
            "seller_stock":   [{"stock": 0}],
        })

    tier = [{"name": "Warna", "option_list": [{"option": w} for w in warna_urut]}]
    if len(ukuran_urut) > 1 or ukuran_urut not in ([], ["All Size"]):
        tier.append({"name": "Ukuran",
                     "option_list": [{"option": u} for u in ukuran_urut]})
    else:
        # Satu ukuran saja: tier kedua tidak dibuat, indeksnya dipangkas.
        for m in model:
            m["tier_index"] = m["tier_index"][:1]

    return {"tier_variation": tier, "model": model, "varian_dilewati": dilewati}

async def saran_kategori(client, nama: str) -> int | None:
    """Kategori DAUN yang Shopee sarankan dari judul produk.

    Menyalin kategori dari listing contoh salah untuk sebagian besar produk:
    contohnya kebetulan jaket (100370 "Jaket"), sedangkan Violet adalah cape dan
    sebagian lain blus atau rok. Kategori keliru bukan cuma soal penempatan —
    atribut wajibnya beda, pembeli tidak menemukannya lewat pencarian, dan
    moderasi bisa menolaknya.

    Saran pertama yang merupakan DAUN yang dipakai; Shopee kadang menyarankan
    kategori induk (mis. "Fashion Muslim") yang tidak menerima listing.
    """
    try:
        d = await client._get("/api/v2/product/category_recommend",
                              {"item_name": (nama or "")[:255]})
    except Exception:
        return None
    saran = ((d or {}).get("response") or {}).get("category_id") or []
    if not saran:
        return None
    try:
        dk = await client._get("/api/v2/product/get_category", {"language": "id"})
        daftar = ((dk or {}).get("response") or {}).get("category_list") or []
        induk = {c.get("parent_category_id") for c in daftar}
        for cid in saran:
            if cid not in induk:
                return int(cid)
    except Exception:
        pass
    return int(saran[0])


def _pilih_nilai(judul: str, nilai: list[dict]) -> int | None:
    """Satu value_id untuk sebuah atribut, dicocokkan dari judul produk.

    Urutan: nama nilai yang muncul di judul -> "Lainnya"/"Others" -> "Polos" ->
    nilai pertama. Yang tidak terbaca TIDAK dikarang jadi nilai yang terlihat
    spesifik; jatuhnya ke "Lainnya" yang memang berarti tidak diketahui.
    """
    t = (judul or "").lower()

    def _nama(v):
        keluar = [str(v.get("name") or "")]
        keluar += [str(m.get("value") or "") for m in (v.get("multi_lang") or [])]
        return [x.strip().lower() for x in keluar if x.strip()]

    for v in nilai:
        for n in _nama(v):
            if len(n) >= 3 and n in t:
                return v.get("value_id")
    for cari in ("lainnya", "others", "polos", "plain"):
        for v in nilai:
            if cari in _nama(v):
                return v.get("value_id")
    return nilai[0].get("value_id") if nilai else None


async def atribut_untuk(client, category_id: int, judul: str) -> list[dict]:
    """Atribut WAJIB kategori mana pun, diisi dari judul produk.

    Dulu Material (100134) dan Pattern (100162) ditulis mati karena itulah
    yang wajib di kategori 100370. Begitu kategorinya ditentukan per produk,
    daftar wajibnya ikut berubah — jadi dibaca dari get_attribute_tree
    kategori yang dipakai, bukan diasumsikan.
    """
    d = await client._get("/api/v2/product/get_attribute_tree",
                          {"category_id_list": str(category_id), "language": "id"})
    pohon = ((((d or {}).get("response") or {}).get("list") or [{}])[0]
             .get("attribute_tree") or [])
    keluar = []
    for a in pohon:
        if not a.get("mandatory"):
            continue
        vid = _pilih_nilai(judul, a.get("attribute_value_list") or [])
        if vid:
            keluar.append({"attribute_id": a.get("attribute_id"),
                           "attribute_value_list": [{"value_id": vid}]})
    return keluar


async def panduan_untuk(client, category_id: int, kunci: str) -> dict | None:
    """Panduan ukuran milik KATEGORI itu yang namanya cocok dengan produk.

    Toko ini menamai panduan ukurannya mengikuti nama produk ("Iris",
    "Sakura", "Petunia"), dan tiap kategori punya kumpulannya sendiri. Dua hal
    yang keduanya merusak kalau diabaikan:
    - Panduan dari kategori lain DITOLAK add_item
      (`category_not_support_size_chart`).
    - Panduan dari kategori yang benar tapi produk yang salah DITERIMA tanpa
      keluhan apa pun, lalu menampilkan ukuran produk lain ke pembeli. Itu
      kerusakan yang tidak menimbulkan error — dan karena itu paling mudah
      lolos.

    Mengembalikan None bila tidak ada yang cocok: lebih baik listing gagal
    dibuat dengan pesan jelas daripada terbit membawa ukuran yang salah.
    """
    d = await client._get("/api/v2/product/get_size_chart_list",
                          {"category_id": int(category_id), "page_size": 50,
                           "offset": 0})
    ids = [x.get("size_chart_id") for x in
           (((d or {}).get("response") or {}).get("size_chart_list") or [])]
    cari = (kunci or "").strip().lower()
    for sid in ids:
        try:
            dd = await client._get("/api/v2/product/get_size_chart_detail",
                                   {"size_chart_id": sid})
            nama = (((dd or {}).get("response") or {})
                    .get("size_chart_name") or "").strip().lower()
        except Exception:
            continue
        if nama and nama == cari:
            return {"size_chart_id": int(sid)}
    return None
