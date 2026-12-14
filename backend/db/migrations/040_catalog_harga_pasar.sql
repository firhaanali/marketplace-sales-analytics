-- Harga per marketplace, bukan satu angka gabungan.
--
-- `harga_min`/`harga_max` adalah hasil penggabungan dua marketplace, sehingga
-- website menampilkan angka yang SAMA untuk TikTok dan Shopee — padahal
-- keduanya kerap berbeda. Mimosa, 7 Okt 2026: Shopee Rp250.000 sementara TikTok
-- efektif Rp196.540 karena voucher SmartAuto memotong Rp53.460.
--
-- Bentuk: {"tiktok": {"normal": 250000, "kini": 196540}, "shopee": {...}}
--   normal = harga katalog (harga coret)
--   kini   = yang benar-benar dibayar hari ini, setelah promo yang sedang jalan

alter table catalog_products
    add column if not exists harga_pasar jsonb not null default '{}'::jsonb;
