"""
Tarik katalog produk dari TikTok Shop + Shopee untuk website publik Toko Contoh.

Website-nya etalase tanpa pembayaran — tombol beli mengarah ke marketplace.
Jadi yang ditarik hanya yang perlu ditampilkan: judul, deskripsi, gambar,
varian, harga, stok, plus tautan ke halaman produknya.

Keputusan yang perlu diingat:

- **Deskripsi diambil dari TikTok** kalau ada. TikTok mengembalikan HTML lengkap
  dengan heading dan bullet; Shopee hanya teks polos yang harus diformat ulang.
- **Penggabungan lewat nama produk**, bukan prefix seller_sku. Prefix pernah
  menipu: `Larkspur-*` ternyata dua produk berbeda.
- **Gambar diunduh, bukan di-hotlink.** URL CDN marketplace memang terbuka hari
  ini, tapi website yang bergantung padanya akan rusak diam-diam begitu produk
  didelist. Yang sudah pernah diunduh dilewati lewat unique index.
"""
from __future__ import annotations

import asyncio
import hashlib
import re
import unicodedata
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from services import gambar_storage
from services.tiktok_client import TikTokClient
from services.merek import buang_merek

logger = get_logger(__name__)

PRODUCT_SEARCH_PATH = "/product/202309/products/search"
PRODUCT_DETAIL_PATH = "/product/202309/products"

# Tautan ke halaman produk. TikTok Shop Indonesia mengalihkan ke domain
# Tokopedia setelah merger, jadi itu yang kanonik.
TAUTAN_TIKTOK = "https://shop-id.tokopedia.com/pdp/{product_id}"
TAUTAN_SHOPEE = "https://shopee.co.id/product/{shop_id}/{item_id}"

# Marketplace biasanya menyediakan 8-12 foto per produk. Dipatok 6, halaman
# detail website kehabisan gambar sebelum kolom kanannya selesai sehingga
# bagian bawahnya menyisakan ruang kosong.
MAX_GAMBAR_PER_PRODUK = 12
UKURAN_GAMBAR_MAKS = 3 * 1024 * 1024     # 3MB; lebih dari ini hampir pasti salah


def slugify(nama: str) -> str:
    """Nama produk → slug URL yang stabil.

    Stabil itu syarat, bukan kemewahan: slug adalah primary key, jadi kalau ia
    bergeser gara-gara satu spasi, seluruh gambar produk ikut terputus.
    """
    s = unicodedata.normalize("NFKD", nama or "").encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s or "produk"


def _nama_bersih(nama: str) -> str:
    """Kunci penggabungan antar-marketplace: NAMA MODELNYA saja.

    Versi pertama memakai seluruh segmen pertama judul. Itu gagal untuk 19
    produk yang judulnya tidak memakai pemisah `|` — mis.
    `TOKO CONTOH "Mimosa" Inner Dress Linen Rami Casual Panjang Wanita` — karena
    seluruh judul jadi kuncinya, dan TikTok vs Shopee menulis ekornya sedikit
    berbeda. Akibatnya Mimosa, Jasmin, Lotus, Zinnia, Cempaka Shirt masuk dua kali.

    Yang stabil lintas marketplace cuma nama modelnya, dan ia selalu berada di
    salah satu dari dua tempat: di dalam tanda kutip, atau di segmen pertama
    sebelum `|`.
    """
    s = (nama or "").replace("’", "'").replace("“", '"').replace("”", '"')
    s = buang_merek(s)

    dikutip = re.match(r'^"([^"]+)"', s)
    s = dikutip.group(1) if dikutip else re.split(r"\s*\|\s*", s)[0]

    s = re.sub(r"[^a-zA-Z0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def _angka(v) -> float | None:
    try:
        f = float(v)
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None


async def _tiktok_products(client: TikTokClient) -> list[dict]:
    page_token, ringkas = "", []
    for _ in range(50):
        params: dict[str, Any] = {"page_size": 100}
        if page_token:
            params["page_token"] = page_token
        data = await client._post(PRODUCT_SEARCH_PATH, {"status": "ACTIVATE"}, params)
        batch = data.get("products") or []
        ringkas.extend(batch)
        page_token = data.get("next_page_token") or ""
        if not page_token or not batch:
            break
        await asyncio.sleep(0.4)

    hasil = []
    for p in ringkas:
        pid = str(p.get("id") or "")
        if not pid:
            continue
        try:
            d = await client._get(f"{PRODUCT_DETAIL_PATH}/{pid}")
            hasil.append(d.get("product") or d)
        except Exception as e:
            logger.warning("Detail produk TikTok %s gagal: %s", pid, str(e)[:120])
        await asyncio.sleep(0.35)
    return hasil


def _dari_tiktok(p: dict) -> dict:
    pid = str(p.get("id") or "")
    skus = p.get("skus") or []

    harga = [h for h in (_angka((s.get("price") or {}).get("sale_price")) for s in skus) if h]
    stok = sum(
        sum(int(i.get("quantity") or 0) for i in (s.get("inventory") or []))
        for s in skus
    )

    # Dua bentuk disimpan sekaligus, karena keduanya menjawab pertanyaan berbeda:
    # `varian` untuk "warna apa saja yang ada" (ringkas, buat chip di kartu),
    # `kombinasi` untuk "warna X ukuran M stoknya berapa" — itu yang sebenarnya
    # dijual, dan tanpa ini ukuran hilang sama sekali saat diimpor.
    varian: dict[str, dict[str, dict]] = {}
    kombinasi: list[dict] = []
    gambar_varian: list[tuple[str, str]] = []
    for s in skus:
        s_harga = _angka((s.get("price") or {}).get("sale_price"))
        s_stok = sum(int(i.get("quantity") or 0) for i in (s.get("inventory") or []))
        atribut = {
            a.get("name") or "Varian": a.get("value_name")
            for a in (s.get("sales_attributes") or []) if a.get("value_name")
        }
        if atribut:
            kombinasi.append({
                "atribut": atribut,
                "stok": s_stok,
                "harga": s_harga,
                "sku": s.get("seller_sku"),
            })
        for a in (s.get("sales_attributes") or []):
            nama_attr = a.get("name") or "Varian"
            nilai = a.get("value_name")
            if not nilai:
                continue
            opsi = varian.setdefault(nama_attr, {}).setdefault(
                nilai, {"nilai": nilai, "stok": 0, "harga": s_harga})
            opsi["stok"] += s_stok
            img = (a.get("sku_img") or {}).get("urls") or []
            if img:
                gambar_varian.append((nilai, img[0]))

    utama = []
    for g in (p.get("main_images") or []):
        urls = g.get("urls") or g.get("thumb_urls") or []
        if urls:
            utama.append(urls[0])

    kategori = " / ".join(
        c.get("local_name", "") for c in (p.get("category_chains") or []) if c.get("local_name"))
    berat = _angka((p.get("package_weight") or {}).get("value"))

    return {
        "nama": p.get("title") or "",
        "deskripsi_html": p.get("description"),
        "brand": (p.get("brand") or {}).get("name"),
        "kategori": kategori or None,
        "berat_gram": int(berat * 1000) if berat else None,
        "harga_min": min(harga) if harga else None,
        "harga_max": max(harga) if harga else None,
        "stok_total": stok,
        "varian": [{"nama": k, "opsi": list(v.values())} for k, v in varian.items()],
        "kombinasi": kombinasi,
        # `kini` diisi belakangan di sync_catalog dari harga promo yang sedang
        # berjalan; di sini baru harga katalognya.
        "harga_pasar": {"tiktok": {"normal": min(harga) if harga else None,
                                   "kini": min(harga) if harga else None}},
        "tautan": {"tiktok": TAUTAN_TIKTOK.format(product_id=pid)} if pid else {},
        "sumber": "tiktok",
        # Kapan produk ini dibuat DI MARKETPLACE. Tanpa ini website mengurutkan
        # "baru tiba" berdasarkan waktu impor — dan karena seluruh katalog
        # diimpor dalam satu momen, urutannya praktis acak.
        "dibuat_at": int(p.get("create_time") or 0) or None,
        "gambar_utama": utama[:MAX_GAMBAR_PER_PRODUK],
        "gambar_varian": gambar_varian,
    }


async def _shopee_products(client, shop_id: str) -> list[dict]:
    item_ids: list[int] = []
    offset = 0
    for _ in range(40):
        d = await client._get("/api/v2/product/get_item_list", {
            "offset": offset, "page_size": 100, "item_status": "NORMAL"})
        r = d.get("response") or {}
        batch = [int(i["item_id"]) for i in (r.get("item") or []) if i.get("item_id")]
        item_ids.extend(batch)
        if not r.get("has_next_page") or not batch:
            break
        offset = r.get("next_offset") or (offset + len(batch))
        await asyncio.sleep(0.3)

    hasil = []
    for i in range(0, len(item_ids), 20):
        grup = item_ids[i:i + 20]
        try:
            d = await client._get("/api/v2/product/get_item_base_info",
                                  {"item_id_list": ",".join(str(x) for x in grup)})
        except Exception as e:
            logger.warning("Shopee base info gagal: %s", str(e)[:120])
            continue
        for it in ((d.get("response") or {}).get("item_list") or []):
            model = {}
            try:
                m = await client._get("/api/v2/product/get_model_list",
                                      {"item_id": it.get("item_id")})
                model = m.get("response") or {}
            except Exception as e:
                logger.warning("Shopee model %s gagal: %s", it.get("item_id"), str(e)[:100])
            hasil.append(_dari_shopee(it, model, shop_id))
            await asyncio.sleep(0.3)
    return hasil


def _dari_shopee(it: dict, model: dict, shop_id: str) -> dict:
    iid = str(it.get("item_id") or "")

    harga, stok = [], 0
    for m in (model.get("model") or []):
        for p in (m.get("price_info") or []):
            h = _angka(p.get("current_price"))
            if h:
                harga.append(h)
        info = (m.get("stock_info_v2") or {}).get("summary_info") or {}
        stok += int(info.get("total_available_stock") or 0)

    tiers = model.get("tier_variation") or []
    kombinasi = []
    for m in (model.get("model") or []):
        idx = m.get("tier_index") or []
        atribut = {}
        for posisi, i in enumerate(idx):
            if posisi >= len(tiers):
                continue
            opsi_tier = (tiers[posisi].get("option_list") or [])
            if i < len(opsi_tier):
                atribut[tiers[posisi].get("name") or "Varian"] = opsi_tier[i].get("option")
        if atribut:
            info = (m.get("stock_info_v2") or {}).get("summary_info") or {}
            harga_m = next((_angka(x.get("current_price")) for x in (m.get("price_info") or [])), None)
            kombinasi.append({
                "atribut": {k: v for k, v in atribut.items() if v},
                "stok": int(info.get("total_available_stock") or 0),
                "harga": harga_m,
                "sku": m.get("model_sku"),
            })

    varian, gambar_varian = [], []
    for tier in tiers:
        opsi = []
        for o in (tier.get("option_list") or []):
            nilai = o.get("option")
            if not nilai:
                continue
            opsi.append({"nilai": nilai, "stok": None, "harga": None})
            url = (o.get("image") or {}).get("image_url")
            if url:
                gambar_varian.append((nilai, url))
        if opsi:
            varian.append({"nama": tier.get("name") or "Varian", "opsi": opsi})

    berat = _angka(it.get("weight"))
    return {
        "nama": it.get("item_name") or "",
        # Shopee hanya mengirim teks polos; dibungkus <p> per paragraf supaya
        # bisa dirender sebagaimana deskripsi TikTok tanpa cabang khusus.
        "deskripsi_html": "".join(
            f"<p>{b.strip()}</p>" for b in (it.get("description") or "").split("\n") if b.strip()
        ) or None,
        "brand": (it.get("brand") or {}).get("original_brand_name"),
        "kategori": None,
        "berat_gram": int(berat * 1000) if berat else None,
        "harga_min": min(harga) if harga else None,
        "harga_max": max(harga) if harga else None,
        "stok_total": stok,
        "varian": varian,
        "kombinasi": kombinasi,
        # Shopee sudah mengirim harga yang sedang berlaku di `current_price`,
        # jadi normal dan kini sama kecuali ada harga coret terpisah.
        "harga_pasar": {"shopee": {"normal": max(harga) if harga else None,
                                   "kini": min(harga) if harga else None}},
        "tautan": ({"shopee": TAUTAN_SHOPEE.format(shop_id=shop_id, item_id=iid)} if iid else {}),
        "sumber": "shopee",
        "dibuat_at": int(it.get("create_time") or 0) or None,
        "gambar_utama": ((it.get("image") or {}).get("image_url_list") or [])[:MAX_GAMBAR_PER_PRODUK],
        "gambar_varian": gambar_varian,
    }


def _gabung(a: dict, b: dict) -> dict:
    """Gabungkan dua listing produk fisik yang sama.

    TikTok menang untuk deskripsi (HTML, bukan teks polos) dan varian (membawa
    stok per opsi). Yang lain diisi dari mana pun yang ada.
    """
    utama, lain = (a, b) if a["sumber"] == "tiktok" else (b, a)
    hasil = dict(utama)
    hasil["tautan"] = {**lain.get("tautan", {}), **utama.get("tautan", {})}
    for k in ("deskripsi_html", "brand", "kategori", "berat_gram", "harga_min", "harga_max"):
        if hasil.get(k) in (None, ""):
            hasil[k] = lain.get(k)
    if not hasil.get("varian"):
        hasil["varian"] = lain.get("varian") or []
    if not hasil.get("kombinasi"):
        hasil["kombinasi"] = lain.get("kombinasi") or []
    # Harga TIDAK boleh ikut tergabung — tiap marketplace menyimpan miliknya.
    hasil["harga_pasar"] = {**lain.get("harga_pasar", {}), **utama.get("harga_pasar", {})}
    hasil["stok_total"] = max(utama.get("stok_total") or 0, lain.get("stok_total") or 0)
    # Produk fisik yang sama bisa diunggah ke dua marketplace pada waktu beda;
    # yang paling awal yang mencerminkan kapan ia benar-benar ada.
    tgl = [x for x in (utama.get("dibuat_at"), lain.get("dibuat_at")) if x]
    hasil["dibuat_at"] = min(tgl) if tgl else None
    # Gambar diambil dari SATU marketplace saja — yang utama (TikTok), dan
    # jatuh ke yang lain hanya kalau utamanya tidak punya foto sama sekali.
    #
    # Versi sebelumnya menggabung keduanya dengan alasan "supaya lebih kaya".
    # Itu keliru: seller mengunggah foto YANG SAMA ke kedua marketplace, jadi
    # yang dihasilkan bukan variasi melainkan pengulangan. Dedup berbasis isi
    # pun tidak menangkapnya karena tiap CDN mengompresi ulang berkasnya
    # sehingga byte-nya berbeda meski gambarnya identik.
    hasil["gambar_utama"] = (
        utama.get("gambar_utama") or lain.get("gambar_utama") or []
    )[:MAX_GAMBAR_PER_PRODUK]
    hasil["gambar_varian"] = utama.get("gambar_varian") or lain.get("gambar_varian") or []
    return hasil


def _url_stabil(url: str) -> str:
    """Buang query string — jalan pintas agar gambar tak perlu diunduh ulang.

    Ini HANYA optimasi, bukan penjamin keunikan: path URL CDN marketplace pun
    berganti (subdomain p16/p19, segmen transformasi tplv-*). Yang benar-benar
    menjaga agar tidak menumpuk salinan adalah hash isi di `_simpan_gambar`.
    """
    return url.split("?")[0]


async def _simpan_gambar(db: AsyncSession, http: httpx.AsyncClient, slug: str,
                         daftar: list[tuple[str | None, str]]) -> int:
    sudah = {
        r[0] for r in (await db.execute(
            text("select sumber_url from catalog_images where slug = :s"), {"s": slug})).all()
    }
    baru = 0
    for urutan, (varian, url) in enumerate(daftar):
        if not url:
            continue
        kunci = _url_stabil(url)
        if kunci in sudah:
            continue
        try:
            r = await http.get(url, timeout=30)
            r.raise_for_status()
        except Exception as e:
            logger.warning("Unduh gambar gagal %s: %s", url[:70], str(e)[:80])
            continue
        if len(r.content) > UKURAN_GAMBAR_MAKS:
            logger.warning("Gambar dilewati, terlalu besar (%d byte): %s", len(r.content), url[:70])
            continue
        ct = r.headers.get("content-type", "image/jpeg").split(";")[0]
        if not ct.startswith("image/"):
            continue

        # Penanda sebenarnya: isi gambarnya. URL tidak bisa dipercaya karena
        # berganti di dua lapis sekaligus, sehingga indeks berbasis URL
        # menumpuk salinan tiap sinkronisasi.
        sha = hashlib.sha256(r.content).hexdigest()
        isi, path = r.content, None
        if gambar_storage.aktif():
            # A failed upload falls back to bytea: the image must not go missing; the mover retries later.
            try:
                path = gambar_storage.jalur(slug, sha, ct)
                await gambar_storage.unggah(http, path, r.content, ct)
                isi = None
            except (gambar_storage.GagalStorage, httpx.HTTPError) as e:
                logger.warning("Gambar ke Storage gagal, disimpan di database: %s", type(e).__name__)
                path = None
        await db.execute(text("""
            insert into catalog_images
              (slug, urutan, varian, content_type, bytes, storage_path, sumber_url, sha)
            values (:slug, :urutan, :varian, :ct, :b, :p, :url, :sha)
            on conflict (slug, sha) do nothing
        """), {"slug": slug, "urutan": urutan, "varian": varian,
               "ct": ct, "b": isi, "p": path, "url": kunci, "sha": sha})
        sudah.add(kunci)
        baru += 1
    return baru


async def sync_catalog(db: AsyncSession, tiktok_shop_id: str | None = None,
                       shopee_shop_id: str | None = None) -> dict:
    # Penanda mulai dipakai untuk menandai baris yang TIDAK tersentuh sync ini.
    # Versi pertama memakai ambang "lebih tua dari 1 jam", yang meleset dua arah:
    # baris basi bertahan sampai satu jam lewat, dan sync yang kebetulan lambat
    # bisa menonaktifkan produk yang baru saja diperbarui.
    mulai = (await db.execute(text("select now()"))).scalar_one()
    kumpulan: list[dict] = []

    if tiktok_shop_id:
        try:
            async with await TikTokClient.from_db(db, tiktok_shop_id) as c:
                kumpulan += [_dari_tiktok(p) for p in await _tiktok_products(c)]
        except Exception as e:
            logger.warning("Katalog TikTok gagal: %s", str(e)[:200])

    if shopee_shop_id:
        try:
            from services.shopee_client import ShopeeClient
            async with await ShopeeClient.from_db(db, shopee_shop_id) as c:
                kumpulan += await _shopee_products(c, shopee_shop_id)
        except Exception as e:
            logger.warning("Katalog Shopee gagal: %s", str(e)[:200])

    # Berapa unit terjual 90 hari terakhir, per seller_sku. Dipakai website
    # untuk mengurutkan "terlaris" — tanpa ini urutannya hanya bisa abjad
    # atau tanggal, dan produk yang jelas diminati tenggelam di halaman
    # belakang.
    terjual_sku: dict[str, int] = {}
    try:
        for r in (await db.execute(text("""
            select seller_sku, sum(quantity)::int as unit
            from clean_sales
            where is_fake_order = false
              and order_status not ilike '%batal%'
              and order_status not ilike '%cancel%'
              and paid_time >= now() - interval '90 day'
              and seller_sku is not null
            group by seller_sku
        """))).all():
            terjual_sku[r.seller_sku] = int(r.unit or 0)
    except Exception as e:
        logger.warning("Data terjual gagal dibaca: %s", str(e)[:120])

    # Harga TikTok yang BENAR-BENAR berlaku hari ini (setelah flash sale,
    # diskon, dan voucher SmartAuto). `sale_price` dari API produk cuma harga
    # katalog — menampilkannya di website membuat pengunjung mengklik ke
    # marketplace lalu menemukan angka yang berbeda.
    efektif: dict[str, float] = {}
    try:
        from services.harga_efektif import harga_efektif_map
        efektif = await harga_efektif_map(db, "tiktok")
    except Exception as e:
        logger.warning("Harga efektif TikTok gagal, pakai harga katalog: %s", str(e)[:120])

    per_kunci: dict[str, dict] = {}
    for p in kumpulan:
        if not p.get("nama"):
            continue
        k = _nama_bersih(p["nama"])
        per_kunci[k] = _gabung(per_kunci[k], p) if k in per_kunci else p

    disimpan = gambar_baru = 0
    async with httpx.AsyncClient(follow_redirects=True) as http:
        for p in per_kunci.values():
            slug = slugify(p["nama"])

            # Turunkan harga TikTok ke harga promo yang sedang berjalan, dicari
            # lewat seller_sku di kombinasi. Kalau tak satu pun SKU-nya tersentuh
            # promo, harga katalognya dipertahankan.
            # Total unit terjual produk ini = jumlah seluruh SKU-nya.
            p["terjual"] = sum(
                terjual_sku.get(k["sku"], 0)
                for k in (p.get("kombinasi") or [])
                if k.get("sku")
            )

            pasar = p.get("harga_pasar") or {}
            if "tiktok" in pasar:
                promo = [
                    efektif[k["sku"]]
                    for k in (p.get("kombinasi") or [])
                    if k.get("sku") and k["sku"] in efektif
                ]
                if promo:
                    pasar["tiktok"]["kini"] = min(promo)
                p["harga_pasar"] = pasar
            await db.execute(text("""
                insert into catalog_products
                  (slug, nama, deskripsi_html, brand, kategori, berat_gram,
                   harga_min, harga_max, stok_total, varian, kombinasi,
                   harga_pasar, tautan, sumber, dibuat_at, terjual, aktif,
                   terakhir_sync, updated_at)
                values
                  (:slug, :nama, :desc, :brand, :kategori, :berat,
                   :hmin, :hmax, :stok, cast(:varian as jsonb),
                   cast(:kombinasi as jsonb), cast(:harga_pasar as jsonb),
                   cast(:tautan as jsonb),
                   :sumber, to_timestamp(:dibuat_at), :terjual, true, now(), now())
                on conflict (slug) do update set
                  nama = excluded.nama, deskripsi_html = excluded.deskripsi_html,
                  brand = excluded.brand, kategori = excluded.kategori,
                  berat_gram = excluded.berat_gram, harga_min = excluded.harga_min,
                  harga_max = excluded.harga_max, stok_total = excluded.stok_total,
                  varian = excluded.varian, kombinasi = excluded.kombinasi,
                  harga_pasar = excluded.harga_pasar, tautan = excluded.tautan,
                  sumber = excluded.sumber, dibuat_at = excluded.dibuat_at,
                  terjual = excluded.terjual, aktif = true,
                  terakhir_sync = now(), updated_at = now()
            """), {
                "slug": slug, "nama": p["nama"], "desc": p.get("deskripsi_html"),
                "brand": p.get("brand"), "kategori": p.get("kategori"),
                "berat": p.get("berat_gram"), "hmin": p.get("harga_min"),
                "hmax": p.get("harga_max"), "stok": p.get("stok_total") or 0,
                "varian": __import__("json").dumps(p.get("varian") or [], ensure_ascii=False),
                "kombinasi": __import__("json").dumps(p.get("kombinasi") or [], ensure_ascii=False),
                "harga_pasar": __import__("json").dumps(p.get("harga_pasar") or {}, ensure_ascii=False),
                "tautan": __import__("json").dumps(p.get("tautan") or {}, ensure_ascii=False),
                "sumber": p.get("sumber"),
                "dibuat_at": p.get("dibuat_at"),
                "terjual": int(p.get("terjual") or 0),
            })
            await db.commit()

            daftar = [(None, u) for u in (p.get("gambar_utama") or [])]
            daftar += [(v, u) for v, u in (p.get("gambar_varian") or [])]
            gambar_baru += await _simpan_gambar(db, http, slug, daftar)
            await db.commit()
            disimpan += 1

    # Produk yang tidak lagi muncul di marketplace disembunyikan, BUKAN dihapus
    # — gambarnya mahal diunduh ulang, dan produk sering kembali aktif.
    nonaktif = (await db.execute(text("""
        update catalog_products set aktif = false, updated_at = now()
        where terakhir_sync < :mulai and aktif
    """), {"mulai": mulai})).rowcount
    await db.commit()

    logger.info("Katalog: %d produk, %d gambar baru, %d dinonaktifkan",
                disimpan, gambar_baru, nonaktif)
    return {"produk": disimpan, "gambar_baru": gambar_baru, "dinonaktifkan": nonaktif}
