-- Migration 016: rename kolom catatan → keterangan di tabel promotions
ALTER TABLE promotions RENAME COLUMN catatan TO keterangan;
