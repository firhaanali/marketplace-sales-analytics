from __future__ import annotations

import math
import re
from xml.sax.saxutils import escape


from config.logging_config import get_logger

logger = get_logger(__name__)

# Dimensi paket tidak pernah diisi di TikTok (semua 0x0x0), jadi memakai
# ketetapan dari penjual. Berat hanya dipakai kalau TikTok tidak punya.
DIMENSI_DEFAULT = {"height": "5", "width": "5", "length": "5"}
BERAT_CADANGAN = "0.65"          # tengah rentang 0,5-0,8 kg dari penjual


def _kunci(seller_sku: str | None) -> str | None:
    if not seller_sku:
        return None
    inti = str(seller_sku).split("-")[0].strip().lower()
    return inti if len(inti) >= 3 else None


def _warna_ukuran(seller_sku: str) -> tuple[str, str]:
    """Pecah `Aster-Beige-XL` → (warna, ukuran).

    Bagian terakhir dianggap ukuran HANYA kalau memang terlihat seperti
    ukuran; kalau tidak, seluruh sisa jadi warna. SKU seperti `Verbena-
    BrokenWhite` tidak punya ukuran, dan memaksakan potongan terakhir sebagai
    ukuran akan membuat warnanya hilang.
    """
    bagian = [b.strip() for b in str(seller_sku).split("-")[1:] if b.strip()]
    if not bagian:
        return "", "All Size"
    pola_ukuran = re.compile(r"^(XS|S|M|L|XL|XXL|XXXL|ALL ?SIZE|\d{1,3})$", re.I)
    if len(bagian) >= 2 and pola_ukuran.match(bagian[-1]):
        return "-".join(bagian[:-1]), bagian[-1]
    if pola_ukuran.match(bagian[-1]):
        return "", bagian[-1]
    return "-".join(bagian), "All Size"


def bersihkan_deskripsi(teks: str) -> str:
    """Buang gambar dan tautan luar dari deskripsi.

    Lazada menolak deskripsi yang memuat URL non-Lazada
    (`BIZ_CHECK_EXIST_OUTER_DESCRIPTION_IMAGE`). Deskripsi TikTok kerap
    menyisipkan <img> yang menunjuk CDN mereka sendiri, jadi menyalinnya
    mentah-mentah selalu ditolak — dan penolakannya baru muncul setelah
    gambar utama berhasil dipindahkan, sehingga mudah disangka masalah
    gambar yang sama.

    Yang dibuang hanya elemen bergambar dan tautannya; teksnya dipertahankan
    karena itulah isi yang berguna bagi pembeli.
    """
    if not teks:
        return ""
    bersih = re.sub(r"<img\b[^>]*>", "", teks, flags=re.I)
    bersih = re.sub(r"<a\b[^>]*>(.*?)</a>", r"\1", bersih, flags=re.I | re.S)
    # Sisa URL telanjang di dalam teks juga dihitung Lazada sebagai tautan luar.
    bersih = re.sub(r"https?://\S+", "", bersih)
    bersih = re.sub(r"\s{2,}", " ", bersih).strip()
    return bersih


def url_gambar(g) -> str | None:
    """Ambil satu URL dari entri gambar TikTok, apa pun bentuknya.

    `g.get("urls", [None])[0]` tampak aman padahal tidak: nilai bawaan hanya
    dipakai saat KUNCINYA tidak ada. Kalau `urls` ada tapi kosong, indeks [0]
    melempar IndexError dan seluruh permintaan gagal dengan 500 tanpa petunjuk.
    """
    if isinstance(g, dict):
        daftar = g.get("urls") or []
        nilai = daftar[0] if daftar else (g.get("url") or g.get("uri"))
    else:
        nilai = g
    teks = str(nilai or "").strip()
    return teks if teks.startswith("http") else None


def _dari_atribut(sku: dict) -> tuple[str, str]:
    """Warna & ukuran dari `sales_attributes` TikTok.

    Lebih dapat dipercaya daripada memecah `seller_sku`: sebagian produk
    memakai SKU yang SAMA untuk semua varian (mis. Cempaka, 14 varian ber-SKU
    "Cempaka"), sehingga pemecahan SKU menghasilkan warna & ukuran identik dan
    Lazada menolak seluruh listing dengan `CHK_SKU_PROPS_DUPLICATE`.
    """
    warna, ukuran = "", ""
    for a in (sku.get("sales_attributes") or []):
        nama = str((a or {}).get("name") or "").strip().lower()
        nilai = str((a or {}).get("value_name") or "").strip()
        if not nilai:
            continue
        if nama in ("warna", "color", "colour"):
            warna = nilai
        elif nama in ("ukuran", "size"):
            ukuran = nilai
    return warna, ukuran


def _berat(detail: dict) -> str:
    b = (detail or {}).get("package_weight") or {}
    nilai = str(b.get("value") or "").strip()
    try:
        f = float(nilai)
    except (TypeError, ValueError):
        return BERAT_CADANGAN
    # Satuan TikTok KILOGRAM; nilai di luar nalar dianggap tidak terisi.
    return nilai if 0.05 <= f <= 30 else BERAT_CADANGAN


def susun_payload(detail: dict, kategori: str, harga: dict[str, float],
                  gambar_lazada: list[str] | None = None,
                  atribut_tambahan: dict | None = None) -> dict:
    """Bentuk listing Lazada dari detail produk TikTok.

    Mengembalikan dict berisi payload XML dan ringkasannya, BUKAN memanggil
    API. Lazada `/product/create` menerima XML, sementara `/products/get`
    membalas JSON — bentuknya tidak simetris, jadi payload ini harus dilihat
    manusia sekali sebelum dipakai sungguhan.
    """
    judul = str(detail.get("title") or "").strip()
    deskripsi = bersihkan_deskripsi(str(detail.get("description") or "")) or judul
    merek = ((detail.get("brand") or {}).get("name")
             if isinstance(detail.get("brand"), dict) else detail.get("brand"))
    merek = str(merek or "No Brand")

    if gambar_lazada:
        gambar = list(gambar_lazada)[:8]
    else:
        gambar = [u for u in (url_gambar(g)
                              for g in (detail.get("main_images") or [])) if u][:8]

    skus = []
    harga_kosong = []
    dipakai: set[str] = set()
    kombinasi_dipakai: set[tuple[str, str]] = set()
    dilewati: list[str] = []
    for s in detail.get("skus") or []:
        sku_penjual = str(s.get("seller_sku") or "").strip()
        if not sku_penjual:
            dilewati.append(f"tanpa SKU (id: {s.get('id') or 'tidak diketahui'})")
            continue
        # Atribut varian TikTok lebih dipercaya daripada pemecahan SKU;
        # SKU hanya dipakai kalau atributnya kosong.
        warna, ukuran = _dari_atribut(s)
        if not warna and not ukuran:
            warna, ukuran = _warna_ukuran(sku_penjual)
        else:
            w2, u2 = _warna_ukuran(sku_penjual)
            warna = warna or w2
            ukuran = ukuran or u2
        ukuran = ukuran or "All Size"

        # Lazada menolak KOMBINASI warna+ukuran yang berulang
        # (`CHK_SKU_PROPS_DUPLICATE`), bukan hanya SKU yang berulang.
        kombinasi = (warna.lower(), ukuran.lower())
        if kombinasi in kombinasi_dipakai:
            dilewati.append(sku_penjual)
            continue
        kombinasi_dipakai.add(kombinasi)

        # SellerSku juga harus unik dalam satu listing. Produk dengan SKU
        # seragam diberi akhiran varian supaya tetap bisa dilacak balik.
        unik = sku_penjual
        if unik in dipakai:
            tambahan = "-".join(x for x in (warna, ukuran) if x) or str(len(dipakai) + 1)
            unik = f"{sku_penjual}-{tambahan}"
        n = 2
        while unik in dipakai:
            unik = f"{sku_penjual}-{n}"
            n += 1
        dipakai.add(unik)

        harga_sku = harga.get(sku_penjual) or 0
        if not math.isfinite(harga_sku) or harga_sku <= 0:
            harga_kosong.append(sku_penjual)
            harga_sku = 0
        skus.append({
            "SellerSku": unik,
            "sku_sumber": sku_penjual,
            "color_family": warna or "Multicolor",
            "size": ukuran,
            "quantity": 0,          # stok diisi terpisah, bukan saat pembuatan
            "price": harga_sku,
            "package_weight": _berat(detail),
            **DIMENSI_DEFAULT,
        })

    def el(tag: str, isi) -> str:
        return f"<{tag}>{escape(str(isi))}</{tag}>"

    xml_gambar = "".join(f"<Image>{escape(g)}</Image>" for g in gambar)
    xml_sku = ""
    for s in skus:
        xml_sku += (
            "<Sku>"
            + el("SellerSku", s["SellerSku"])
            + el("quantity", s["quantity"])
            + el("price", s["price"])
            + el("package_height", s["height"])
            + el("package_width", s["width"])
            + el("package_length", s["length"])
            + el("package_weight", s["package_weight"])
            + el("color_family", s["color_family"])
            + el("size", s["size"])
            + f"<Images>{xml_gambar}</Images>"
            + "</Sku>"
        )

    payload = (
        "<Request><Product>"
        + el("PrimaryCategory", kategori)
        + f"<Images>{xml_gambar}</Images>"
        + "<Attributes>"
        + el("name", judul)
        + el("description", deskripsi)
        + el("brand", merek)
        # Lazada mewajibkan panduan ukuran (`BIZ_PRODUCT_SIZE_CHART_REQUIRED`).
        # TikTok hanya memberi ID template miliknya sendiri, yang tak berarti
        # apa-apa di Lazada — jadi yang dipakai adalah panduan milik produk
        # Lazada yang sudah ada, bukan nilai karangan.
        + "".join(el(k, v) for k, v in (atribut_tambahan or {}).items() if v)
        + "</Attributes>"
        + f"<Skus>{xml_sku}</Skus>"
        + "</Product></Request>"
    )

    kurang = []
    if not judul:
        kurang.append("judul produk")
    if not gambar:
        kurang.append("gambar produk")
    if not skus:
        kurang.append("varian/SKU")
    if harga_kosong:
        kurang.append("harga SKU belum tersedia: " + ", ".join(harga_kosong))
    if dilewati:
        kurang.append("varian tidak dapat disalin: " + ", ".join(dilewati))

    return {
        "judul": judul,
        "kategori": kategori,
        "merek": merek,
        "jumlah_gambar": len(gambar),
        "jumlah_sku": len(skus),
        "varian_dilewati": len(dilewati),
        "varian_bermasalah": dilewati,
        "berat_dipakai": skus[0]["package_weight"] if skus else None,
        "berat_dari_tiktok": bool((detail.get("package_weight") or {}).get("value")),
        "sku": skus,
        "kurang": kurang,
        "payload_xml": payload,
    }


_DIISI_SENDIRI = {
    "name", "description", "brand", "size_chart", "SellerSku", "quantity",
    "price", "special_price", "package_height", "package_width",
    "package_length", "package_weight", "color_family", "size",
}


def periksa_atribut_wajib(atribut_kategori: list[dict],
                          diisi: dict[str, str]) -> tuple[list[dict], list[str]]:
    """Atribut wajib kategori Lazada yang belum diisi atau nilainya tidak sah.

    Tiap kategori punya atribut wajib sendiri (atasan: Motif, Bentuk Leher,
    ...). Tanpa pemeriksaan ini pratinjau tampak lengkap lalu `/product/create`
    menolak dengan CHK_CATPROP_CPV_REQUIRED. Nilainya tidak ditebak: diisi
    manusia lewat `atribut`, dan untuk atribut berpilihan harus salah satu
    pilihan Lazada.
    """
    rincian, masalah = [], []
    for a in atribut_kategori or []:
        if not isinstance(a, dict) or a.get("is_mandatory") not in (1, "1", True):
            continue
        kunci = a.get("name")
        if not kunci or kunci in _DIISI_SENDIRI or a.get("attribute_type") == "sku":
            continue
        pilihan = [str(o.get("name")) for o in (a.get("options") or [])
                   if isinstance(o, dict) and o.get("name")]
        nilai = (diisi or {}).get(kunci)
        label = a.get("label") or kunci
        rincian.append({"kunci": kunci, "label": label, "tipe": a.get("input_type"),
                        "pilihan": pilihan[:60], "nilai": nilai})
        if not nilai:
            masalah.append(f"atribut wajib Lazada kosong: {label} ({kunci})")
        elif pilihan and nilai not in pilihan:
            masalah.append(f"atribut {label} ({kunci}) bukan pilihan Lazada: {nilai}")
    return rincian, masalah


def susun_pindah_kategori(item: dict, kategori: str,
                          atribut: dict[str, str] | None = None) -> str:
    """Payload `/product/update` yang hanya memindah kategori listing yang ADA.

    Dipakai untuk listing yang disuspend karena salah kategori: Lazada
    mengaktifkannya lagi setelah dipindah ke kategori sarannya. Item & SKU
    tetap (ItemId/SkuId), jadi tidak ada listing ganda; harga, stok, gambar
    dan judul tidak dikirim sehingga tidak berubah.
    """
    def el(tag: str, isi) -> str:
        return f"<{tag}>{escape(str(isi))}</{tag}>"

    xml_sku = ""
    for sk in item.get("skus") or []:
        xml_sku += (
            "<Sku>"
            + el("SkuId", sk.get("SkuId"))
            + el("SellerSku", sk.get("SellerSku"))
            + "".join(el(k, sk[k]) for k in ("color_family", "size") if sk.get(k))
            + "</Sku>"
        )
    return (
        "<Request><Product>"
        + el("ItemId", item.get("item_id"))
        + el("PrimaryCategory", kategori)
        + "<Attributes>"
        + "".join(el(k, v) for k, v in (atribut or {}).items() if v)
        + "</Attributes>"
        + f"<Skus>{xml_sku}</Skus>"
        + "</Product></Request>"
    )


def periksa_hpp_listing(skus: list[dict], hpp: dict[str, float | None]) -> tuple[list[dict], list[str]]:
    hasil, masalah = [], []
    for item in skus:
        sku = item["sku_sumber"]
        modal = hpp.get(sku)
        harga = item["price"]
        if modal is None or not math.isfinite(modal) or modal <= 0:
            status = "hpp_tidak_tersedia"
            modal = None
        elif not math.isfinite(harga) or harga <= 0:
            status = "harga_tidak_valid"
        elif harga < modal:
            status = "harga_di_bawah_hpp"
        else:
            status = "belum_hitung_biaya"
        hasil.append({"seller_sku": item["SellerSku"], "sku_sumber": sku,
                      "harga": harga, "hpp": modal, "status": status})
        if status != "belum_hitung_biaya":
            masalah.append(f"{sku}: {status}")
    return hasil, masalah


async def migrasi_gambar(client, urls: list[str], maks: int = 8) -> list[str]:
    """Pindahkan gambar luar ke CDN Lazada, kembalikan URL Lazada-nya.

    Lazada menolak listing yang memuat URL gambar non-Lazada
    (`BIZ_CHECK_EXIST_OUTER_MAIN_IMAGE`), jadi gambar TikTok tidak bisa
    dipakai langsung.

    Dua hal yang baru jelas setelah diuji berdampingan:
    1. `/image/migrate` bekerja SINKRON — satu panggilan per gambar, langsung
       membalas URL Lazada-nya. Tidak ada batch yang perlu ditunggu;
       `/images/migrate` jamak memang membalas `batch_id`, tapi endpoint untuk
       mengambil hasilnya tidak ada (semua tebakan dijawab `InvalidApiPath`).
    2. URL harus di-ESCAPE. URL gambar TikTok memuat query param dengan `&`;
       tanpa escape, XML-nya rusak dan Lazada membalas `E005 Invalid Request
       Format` — pesan yang terbaca seolah strukturnya salah padahal hanya
       karakternya. URL palsu tanpa `&` justru lolos lebih jauh, sehingga
       menguji dengan data contoh menyesatkan.
    """
    keluar: list[str] = []
    for u in [x for x in urls if x and x.startswith("http")][:maks]:
        xml = ("<Request><Image><Url>" + escape(u) + "</Url></Image></Request>")
        try:
            d = await client._request("/image/migrate", {"payload": xml},
                                      method="POST")
        except Exception as e:
            logger.warning("migrasi gambar gagal (%s): %s", u[:60], str(e)[:140])
            continue
        url = (((d or {}).get("data") or {}).get("image") or {}).get("url")
        if url:
            keluar.append(str(url))
    return keluar
