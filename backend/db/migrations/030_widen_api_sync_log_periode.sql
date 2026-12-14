-- 030: Widen api_sync_log.periode VARCHAR(7) → VARCHAR(50).
-- Incremental sync set periode = '2026-03-15 s/d 2026-06-13' (20+ chars)
-- yg overflow VARCHAR(7) → INSERT fail → auto-sync TikTok tidak pernah
-- jalan since 1154208.

ALTER TABLE api_sync_log
  ALTER COLUMN periode TYPE VARCHAR(50);
