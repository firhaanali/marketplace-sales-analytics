-- margin_pct NUMERIC(6,2) (max 9999.99) overflow saat ada order test/anomali
-- dengan net_sales sangat kecil (mis. diskon 99%) tapi HPP normal.
-- Naikkan ke NUMERIC(10,2) (max 99.999.999,99) supaya data ekstrem tetap
-- bisa di-insert (calculator juga sekarang clamp sebagai safety belt).

ALTER TABLE sales_profit_fact
  ALTER COLUMN margin_pct TYPE NUMERIC(10, 2);
