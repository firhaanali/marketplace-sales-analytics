-- Per-user switches per feature group (services/izin.py): {"laba": "baca", "marketplace": "tidak", ...}.
-- Missing group = whatever the role allows. A switch can only narrow the role, never widen it.
alter table users add column if not exists izin jsonb not null default '{}'::jsonb;
