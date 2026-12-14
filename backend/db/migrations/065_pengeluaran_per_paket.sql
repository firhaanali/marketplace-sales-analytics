-- Pengeluaran rutin berbasis jumlah paket terkirim (mis. polymailer), selain nominal tetap per bulan.
ALTER TABLE recurring_expenses ADD COLUMN IF NOT EXISTS dasar TEXT NOT NULL DEFAULT 'bulanan';
ALTER TABLE recurring_expenses ADD COLUMN IF NOT EXISTS harga_pak NUMERIC(14, 2);
ALTER TABLE recurring_expenses ADD COLUMN IF NOT EXISTS isi_pak INTEGER;
ALTER TABLE recurring_expenses ADD COLUMN IF NOT EXISTS rusak_pct NUMERIC(5, 2) NOT NULL DEFAULT 0;
ALTER TABLE recurring_expenses ADD COLUMN IF NOT EXISTS qty_min INTEGER;
ALTER TABLE recurring_expenses ADD COLUMN IF NOT EXISTS qty_max INTEGER;
