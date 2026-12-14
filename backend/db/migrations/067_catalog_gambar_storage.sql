-- Catalog images move from bytea to Supabase Storage (public bucket "katalog", services/gambar_storage.py).
--
-- They were ~86 MB of the 500 MB Supabase Free database quota, and every image request read its bytes out of
-- the database (egress). A moved row keeps its id (so /catalog/image/{id} keeps working as a redirect) and
-- drops its bytes. Each row must hold one or the other.

alter table catalog_images add column if not exists storage_path text;
alter table catalog_images alter column bytes drop not null;

alter table catalog_images drop constraint if exists ck_catalog_images_isi;
alter table catalog_images add constraint ck_catalog_images_isi
    check (bytes is not null or storage_path is not null);
