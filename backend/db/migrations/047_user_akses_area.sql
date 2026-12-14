-- Area kerja per user: 'bisnis' (analitik, keuangan, harga, promosi, HPP) dan
-- 'operasional' (pesanan, stok, resi, retur, COD, fake order).
--
-- Role tetap mengatur hak ubah (superadmin/staff/viewer); kolom ini mengatur
-- bagian mana yang boleh dibuka. Default KEDUA area → user yang sudah ada
-- tidak berubah sampai superadmin mengaturnya di Manajemen Akun.
-- Dijaga di backend: services/area_akses.py.
--
-- Rollback: ALTER TABLE users DROP COLUMN IF EXISTS akses;

ALTER TABLE users
    ADD COLUMN IF NOT EXISTS akses TEXT[] NOT NULL DEFAULT ARRAY['bisnis', 'operasional'];

ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_akses;
ALTER TABLE users ADD CONSTRAINT ck_users_akses
    CHECK (akses <@ ARRAY['bisnis', 'operasional']::TEXT[] AND cardinality(akses) >= 1);
