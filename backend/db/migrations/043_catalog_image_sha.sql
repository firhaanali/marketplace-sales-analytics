-- Penanda gambar berdasarkan ISI, bukan URL.
--
-- URL CDN marketplace tidak stabil dalam dua lapis: query string berubah tiap
-- pemanggilan, DAN path-nya ikut berganti (subdomain p16/p19, segmen
-- transformasi tplv-*). Indeks unik berbasis URL karena itu tidak pernah bisa
-- mengenali gambar yang sama, dan tiap sinkronisasi menumpuk salinan baru —
-- 1702 baris untuk 681 gambar nyata.
--
-- Hash isi adalah satu-satunya penanda yang benar-benar stabil.

alter table catalog_images add column if not exists sha text;

update catalog_images set sha = encode(sha256(bytes), 'hex') where sha is null;

-- Sisakan satu baris per (slug, isi).
delete from catalog_images c using catalog_images k
 where c.slug = k.slug and c.sha = k.sha and c.id > k.id;

alter table catalog_images alter column sha set not null;

create unique index if not exists ux_catalog_images_sha on catalog_images(slug, sha);
