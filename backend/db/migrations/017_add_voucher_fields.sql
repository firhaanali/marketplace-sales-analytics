-- Migration 017: tambah kolom untuk tipe voucher di tabel promotions
ALTER TABLE promotions ADD COLUMN IF NOT EXISTS min_belanja        NUMERIC(14, 2);
ALTER TABLE promotions ADD COLUMN IF NOT EXISTS kuota_penggunaan   INTEGER;
ALTER TABLE promotions ADD COLUMN IF NOT EXISTS batas_klaim_per_user INTEGER;
