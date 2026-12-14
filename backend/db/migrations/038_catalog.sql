-- Katalog produk untuk website publik Toko Contoh.
--
-- Website-nya hanya etalase: tidak ada keranjang, tidak ada pembayaran, tombol
-- beli mengarah ke marketplace. Jadi tabel ini cukup menyimpan apa yang perlu
-- DITAMPILKAN, bukan apa yang perlu ditransaksikan.
--
-- Gambar disimpan sebagai bytea, bukan URL marketplace. Hotlink ke CDN TikTok/
-- Shopee memang jalan hari ini, tapi begitu produk didelist atau URL dirotasi,
-- halaman rusak tanpa peringatan apa pun. Katalognya ~250 gambar x 80KB = 20MB,
-- tidak berarti bagi Postgres. Kalau kelak tumbuh 10x, pindahkan ke object
-- storage dan ganti `/catalog/image/{id}` jadi redirect — pemanggilnya tidak
-- perlu berubah.

create table if not exists catalog_products (
    slug            text primary key,
    nama            text        not null,
    deskripsi_html  text,
    brand           text,
    kategori        text,
    berat_gram      integer,
    harga_min       numeric(14,2),
    harga_max       numeric(14,2),
    stok_total      integer     not null default 0,
    -- [{"nama": "Warna", "opsi": [{"nilai": "Black", "stok": 25, "harga": 350000}]}]
    varian          jsonb       not null default '[]'::jsonb,
    -- {"tiktok": "https://shop-id.tokopedia.com/pdp/...", "shopee": "https://..."}
    tautan          jsonb       not null default '{}'::jsonb,
    sumber          text,       -- marketplace asal deskripsi
    aktif           boolean     not null default true,
    terakhir_sync   timestamptz not null default now(),
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now()
);

create index if not exists ix_catalog_products_aktif on catalog_products(aktif, nama);

create table if not exists catalog_images (
    id           bigserial primary key,
    slug         text        not null references catalog_products(slug) on delete cascade,
    urutan       integer     not null default 0,
    varian       text,        -- nama warna; NULL = gambar utama produk
    content_type text        not null,
    lebar        integer,
    tinggi       integer,
    bytes        bytea       not null,
    sumber_url   text        not null,
    created_at   timestamptz not null default now()
);

-- Dipakai sinkronisasi untuk melewati gambar yang sudah pernah diunduh:
-- tanpa ini setiap sync mengunduh ulang seluruh katalog tiap hari.
create unique index if not exists ux_catalog_images_sumber
    on catalog_images(slug, sumber_url);
create index if not exists ix_catalog_images_slug on catalog_images(slug, urutan);
