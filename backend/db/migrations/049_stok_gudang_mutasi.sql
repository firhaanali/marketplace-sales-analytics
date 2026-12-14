-- Buku mutasi STOK GUDANG (stok induk) — sumber kebenaran stok fisik per SKU.
--
-- Stok tiap kanal (TikTok/Shopee/Lazada) hanya cermin: marketplace mengurangi
-- stoknya SENDIRI saat ada pesanan. Karena itu "stok tertinggi antar kanal"
-- tidak bisa dipakai sebagai patokan penyelarasan terus-menerus — pesanan di
-- satu kanal akan "dikembalikan" oleh angka kanal lain → oversell. Stok gudang
-- dihitung (services/stok_gudang.py):
--
--   fisik    = hitungan opname terakhir
--              + mutasi sesudahnya (masuk, keluar, retur_masuk)
--              − barang pesanan yang KELUAR gudang sesudahnya (dibaca dari clean_sales)
--   dipesan  = pesanan terbuka yang belum dikirim
--   tersedia = fisik − dipesan
--
-- Tabel ini hanya mencatat gerakan MANUAL; penjualan dibaca langsung dari
-- clean_sales sehingga sinkron ulang pesanan tidak pernah memotong dua kali.
-- Append-only: salah catat dibetulkan dengan mutasi lawan atau opname baru.
--
-- qty: opname = jumlah fisik terhitung (absolut, >= 0); masuk > 0; keluar < 0;
-- retur_masuk >= 0 (0 = paket retur diterima tetapi barang tidak layak jual).
-- ref retur_masuk = "marketplace:order_id" — indeks unik mencegah satu retur
-- diterima dua kali.
--
-- Rollback: DROP TABLE IF EXISTS stok_gudang_mutasi;  (tidak ada tabel lain
-- yang bergantung padanya)

CREATE TABLE IF NOT EXISTS stok_gudang_mutasi (
    id           BIGSERIAL PRIMARY KEY,
    seller_sku   TEXT NOT NULL,
    jenis        TEXT NOT NULL,
    qty          INTEGER NOT NULL,
    ref          TEXT,
    catatan      TEXT,
    dibuat_oleh  TEXT,
    dibuat_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ck_stok_gudang_jenis
        CHECK (jenis IN ('opname', 'masuk', 'keluar', 'retur_masuk')),
    CONSTRAINT ck_stok_gudang_qty CHECK (
        (jenis = 'opname'      AND qty >= 0) OR
        (jenis = 'masuk'       AND qty > 0)  OR
        (jenis = 'keluar'      AND qty < 0)  OR
        (jenis = 'retur_masuk' AND qty >= 0)
    )
);

CREATE INDEX IF NOT EXISTS ix_stok_gudang_mutasi_sku
    ON stok_gudang_mutasi (seller_sku, dibuat_at);

CREATE UNIQUE INDEX IF NOT EXISTS uq_stok_gudang_retur_masuk
    ON stok_gudang_mutasi (ref, seller_sku) WHERE jenis = 'retur_masuk';
