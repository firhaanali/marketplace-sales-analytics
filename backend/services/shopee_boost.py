"""
Boost produk Shopee otomatis — 5 slot, bergilir tiap 4 jam.

Boost menaikkan produk ke atas hasil pencarian & halaman toko. GRATIS, 5 produk
sekaligus, masing-masing bertahan 4 jam (`cool_down_second` ~14400). Artinya ada
30 slot per hari yang selama ini TIDAK PERNAH dipakai sama sekali.

Yang dipilih bukan produk terlaris. Produk yang sudah laris berarti sudah
ditemukan pembeli — boost-nya terbuang. Sasaran terbaik adalah produk yang
**terbukti laku di TikTok tapi diam di Shopee**: permintaannya nyata, yang
kurang cuma keterlihatan — dan persis itu yang diperbaiki boost.

Stok dan margin jadi syarat mati: mendorong trafik ke produk yang stoknya tipis
memicu pembatalan, dan di Shopee pembatalan menurunkan skor toko.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings
from services.shopee_client import ShopeeClient

logger = get_logger(__name__)

SLOT = 5                 # Shopee membatasi 5 produk sekaligus
MIN_STOK = 3             # jangan dorong trafik ke stok tipis → batal → skor toko turun
MIN_MARGIN = 0.10        # trafik ke produk bermargin tipis tidak sepadan
FEE = float(settings.FLASH_FEE_RATE_SHOPEE)


async def kandidat(db: AsyncSession, kecuali: set[int]) -> list[dict]:
    rows = (await db.execute(text("""
      with shopee as (
        select shopee_item_id as item_id, max(product_name) nama,
               sum(stock_qty) stok, avg(price) harga,
               max(seller_sku) sku
        from shopee_stock_snapshot
        where status = 'NORMAL' and stock_qty > 0
        group by shopee_item_id
      ),
      laku as (
        select split_part(seller_sku, '-', 1) produk, marketplace, sum(quantity) qty
        from clean_sales
        where coalesce(is_fake_order, false) = false
          and paid_time >= now() - interval '90 days'
        group by 1, 2
      )
      ,
      -- Produk yang dibekukan marketplace LAIN karena MUTU (ulasan buruk,
      -- pelanggaran merek, relist produk terlarang) tidak boleh didorong di
      -- sini: boost hanya mempercepat ulasan buruk berikutnya.
      --
      -- Pembekuan karena "High Seller Fault Cancellation Rate" sengaja TIDAK
      -- ikut disaring, sebabnya stok habis, bukan produknya jelek, dan syarat
      -- stok >= MIN_STOK sudah menanganinya. Menyaringnya justru membuang
      -- produk bagus seperti Verbena dan Freesia.
      --
      -- seller_sku NULL wajib dibuang: NOT IN dengan NULL di dalamnya bernilai
      -- NULL untuk SEMUA baris, dan satu SKU kosong menyapu seluruh kandidat.
      -- Dicocokkan lewat NAMA PRODUK, bukan prefix SKU: prefix tidak bisa
      -- dipercaya lintas marketplace, di Shopee `Larkspur-*` dipakai oleh DUA
      -- produk berbeda (Kemeja Brokat dan LUNA x JOOL Blouse), sehingga
      -- penyaring berbasis prefix ikut membuang produk yang sehat.
      bermasalah as (
        select distinct lower(product_name) nama
        from tiktok_stock_snapshot
        where status in ('FAILED', 'FREEZE', 'PLATFORM_DEACTIVATED')
          and coalesce(product_name, '') <> ''
          and coalesce(audit_reasons, '') not ilike '%Cancellation Rate%'
      )
      select s.item_id, s.nama, s.stok, s.harga,
             coalesce(max(case when l.marketplace = 'tiktok' then l.qty end), 0) tiktok,
             coalesce(max(case when l.marketplace = 'shopee' then l.qty end), 0) shopee,
             (select hh.hpp from master_hpp_history hh
               where hh.seller_sku = coalesce(a.canonical_sku, s.sku)
               order by hh.berlaku_dari desc limit 1) hpp
      from shopee s
      left join sku_alias a on a.alias_sku = s.sku
      left join laku l on l.produk = split_part(s.sku, '-', 1)
      where not exists (select 1 from bermasalah b where b.nama = lower(s.nama))
      group by s.item_id, s.nama, s.stok, s.harga, s.sku, a.canonical_sku
    """))).all()

    out = []
    for r in rows:
        iid = int(r.item_id)
        if iid in kecuali or not r.hpp or (r.stok or 0) < MIN_STOK:
            continue
        harga, hpp = float(r.harga or 0), float(r.hpp)
        if harga <= 0:
            continue
        margin = (harga - hpp - harga * FEE) / harga
        if margin < MIN_MARGIN:
            continue
        # Permintaan terbukti di TikTok, tapi Shopee-nya diam → butuh dilihat.
        # +1 pada penyebut supaya produk yang sudah laku di Shopee tidak
        # otomatis nol, hanya turun peringkat.
        skor = float(r.tiktok) / (float(r.shopee) + 1.0) * margin
        if skor <= 0:
            # Tanpa satu pun penjualan di TikTok, tidak ada bukti produk ini
            # akan konversi — slot boost lebih baik diberikan ke yang terbukti.
            continue
        out.append({"item_id": iid, "nama": r.nama, "stok": int(r.stok or 0),
                    "margin": round(margin * 100, 1), "tiktok": int(r.tiktok),
                    "shopee": int(r.shopee), "skor": round(skor, 3)})
    out.sort(key=lambda x: -x["skor"])
    return out


async def jalankan_boost(db: AsyncSession, shop_id: str) -> dict:
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        data = await client._get("/api/v2/product/get_boosted_list", {})
        aktif = {int(x["item_id"]) for x in (data.get("response") or {}).get("item_list") or []}
        kosong = SLOT - len(aktif)
        if kosong <= 0:
            return {"status": "penuh", "aktif": len(aktif)}

        pool = await kandidat(db, aktif)
        if not pool:
            return {"status": "kosong", "error": "Tak ada kandidat (stok/margin/HPP)"}

        # Bergilir per blok 4 jam supaya produk yang sama tidak memonopoli slot
        # sepanjang hari — TAPI hanya di dalam papan atas. Versi pertama menggeser
        # jendela ke seluruh daftar dan di blok 4 justru memilih kandidat
        # berskor 0; rotasi tidak boleh menukar kualitas dengan variasi.
        atas = pool[:SLOT * 3]
        blok = datetime.now(timezone(timedelta(hours=7))).hour // 4
        mulai = (blok * kosong) % max(1, len(atas))
        pilih = (atas + atas)[mulai:mulai + kosong]

        r = await client._post("/api/v2/product/boost_item",
                               {"item_id_list": [p["item_id"] for p in pilih]})
        resp = r.get("response") or {}
        sukses = (resp.get("success_list") or {}).get("item_id_list") or []
        gagal = resp.get("failure_list") or []

    logger.info("Shopee boost: %d/%d berhasil (blok %d, pool %d)",
                len(sukses), len(pilih), blok, len(pool))
    return {"status": "ok", "aktif_sebelum": len(aktif), "diboost": len(sukses),
            "gagal": gagal[:5], "blok": blok, "pool": len(pool),
            "produk": [{"nama": p["nama"][:40], "skor": p["skor"], "margin": p["margin"],
                        "tiktok": p["tiktok"], "shopee": p["shopee"]} for p in pilih]}
