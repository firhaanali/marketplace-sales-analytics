-- Hitungan kunjungan halaman per hari (untuk memutuskan halaman mana yang dipakai).
-- Satu baris = (tanggal WIB, rute, username); `jumlah` bertambah tiap kunjungan.
-- Tidak menyimpan IP, query string, atau isi halaman.
--
-- Rollback: DROP TABLE IF EXISTS page_view_daily;  (tidak ada yang bergantung)

CREATE TABLE IF NOT EXISTS page_view_daily (
    tanggal  DATE    NOT NULL,
    path     TEXT    NOT NULL,
    username TEXT    NOT NULL,
    jumlah   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (tanggal, path, username)
);
