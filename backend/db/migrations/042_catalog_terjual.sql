-- Unit terjual 90 hari terakhir, untuk pengurutan "terlaris" di website.
--
-- Tanpa ini website hanya bisa mengurutkan menurut abjad atau tanggal, dan
-- produk yang jelas diminati tenggelam di halaman belakang. Angkanya dari
-- clean_sales, dijumlahkan per seller_sku lalu per produk.

alter table catalog_products
    add column if not exists terjual integer not null default 0;
