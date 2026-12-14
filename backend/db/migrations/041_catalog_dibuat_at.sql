-- Kapan produk dibuat DI MARKETPLACE, bukan kapan ia diimpor.
--
-- Website mengurutkan "Koleksi yang baru tiba" dari waktu pembuatan baris di
-- database-nya. Karena seluruh katalog diimpor dalam satu momen, urutan itu
-- praktis acak — dan kebetulan memunculkan empat produk yang stoknya habis
-- sebagai "baru tiba".

alter table catalog_products
    add column if not exists dibuat_at timestamptz;
