-- Usulan aksi yang menunggu persetujuan manusia (mis. lewat tombol Telegram).
-- Satu baris = satu usulan; status berpindah SEKALI dari 'menunggu' ke keputusan,
-- jadi ketukan ganda atau ketukan kedaluwarsa tidak mengeksekusi apa pun dua kali.
CREATE TABLE IF NOT EXISTS aksi_usulan (
  id                  BIGSERIAL PRIMARY KEY,
  dibuat_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
  kedaluwarsa_at      TIMESTAMPTZ NOT NULL,
  jenis               TEXT        NOT NULL,
  marketplace         TEXT,
  shop_id             TEXT,
  payload             JSONB       NOT NULL,
  ringkasan           TEXT        NOT NULL,
  sidik               TEXT        NOT NULL,
  status              TEXT        NOT NULL DEFAULT 'menunggu',
  telegram_message_id BIGINT,
  diputuskan_at       TIMESTAMPTZ,
  diputuskan_oleh     TEXT,
  hasil               JSONB
);

-- Usulan identik yang masih menunggu tidak dibuat dua kali.
CREATE UNIQUE INDEX IF NOT EXISTS ux_aksi_usulan_menunggu
  ON aksi_usulan (sidik) WHERE status = 'menunggu';

CREATE INDEX IF NOT EXISTS ix_aksi_usulan_status ON aksi_usulan (status, kedaluwarsa_at);
