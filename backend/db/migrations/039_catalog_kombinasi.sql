-- Kombinasi SKU yang sebenarnya dijual: [{"atribut":{"Warna":"Black","Ukuran":"M/L"},
-- "stok":25,"harga":350000,"sku":"Iris-Black-M/L"}]
--
-- Kolom `varian` memipihkan opsi per atribut, sehingga menjawab "warna apa saja
-- yang ada" tapi TIDAK menjawab "warna Black ukuran M/L stoknya berapa". Website
-- butuh yang kedua: tanpa itu ukuran hilang sama sekali saat katalog diimpor.

alter table catalog_products
    add column if not exists kombinasi jsonb not null default '[]'::jsonb;
