-- Normalisasi order_status ke lowercase di seluruh clean_sales.
-- Sebelumnya manual upload simpan "Selesai/Dibatalkan" (Title case dari csv),
-- sementara API sync simpan "selesai/dibatalkan" (lowercase via _map_status).
-- Akibatnya query case-sensitive (mis. report.py "== 'Selesai'") miss data API.
-- Parser sekarang sudah lowercase saat parse; migrasi ini sinkronkan data lama.

UPDATE clean_sales
   SET order_status = LOWER(order_status)
 WHERE order_status IS NOT NULL
   AND order_status <> LOWER(order_status);
