"""Katalog kemampuan API TikTok Shop, Shopee, dan Lazada — dokumentasi hidup.

Satu tempat untuk menjawab "fitur X bisa diotomasi atau tidak?" tanpa menyelidiki ulang.
Status fitur ber-saklar dibaca dari settings saat diminta (nyala/mati sesuai server).
Fakta "tidak tersedia" berasal dari uji nyata — tanggalnya dicatat di `bukti`.
Tambahkan entri di sini setiap kali kemampuan baru dibangun atau batas API ditemukan.

status:
  otomatis       — berjalan terjadwal sendiri
  aktif          — bisa dipakai dari aplikasi (manual, biasanya dengan pratinjau)
  mati           — sudah dibangun, saklarnya sedang dimatikan
  baca           — API hanya bisa membaca; mengubah harus di Seller Center
  belum_diuji    — sudah dibangun, belum pernah dijalankan pada data nyata
  belum_dibangun — API tersedia, belum dibangun di aplikasi
  tidak_ada      — tidak ada API (terbukti diuji)
"""
from __future__ import annotations

from config.settings import settings

STATUS_LABEL = {
    "otomatis": "Berjalan otomatis",
    "aktif": "Bisa dipakai",
    "mati": "Dimatikan",
    "baca": "Hanya baca",
    "belum_diuji": "Belum diuji",
    "belum_dibangun": "Belum dibangun",
    "tidak_ada": "Tidak ada API",
}

# saklar: nama env di settings; nyala → status_nyala, mati → "mati".
_E = dict
KATALOG: list[dict] = [
    _E(mp="tiktok", area="Pesanan", fitur="Tarik pesanan & detail", status="otomatis",
       dipakai="Pesanan, Dashboard", catatan="Tiap {SYNC_PESANAN_MENIT} menit."),
    _E(mp="tiktok", area="Pesanan", fitur="Username pembeli (untuk deteksi fake order)", status="tidak_ada",
       bukti="Dikonfirmasi asisten TikTok Shop Partner 2026-11-15: tidak ada API username; Get Order Detail hanya memberi user_id, buyer_email anonim, "
             "dan buyer_nickname (nama tampilan, bukan username tersamar di ekspor)",
       catatan="API hanya memberi user_id terenkripsi; username hanya dari unggah file pesanan manual."),
    _E(mp="tiktok", area="Keuangan", fitur="Pencairan, fee, retur dari statement", status="otomatis",
       dipakai="Laba, Keuangan", catatan="Satu endpoint statement memuat fee, GMV ads, dan retur."),
    _E(mp="tiktok", area="Keuangan", fitur="Rincian biaya per jenis per pesanan", status="otomatis",
       dipakai="Kalkulator Harga, Rincian uang pesanan",
       catatan="Disimpan di clean_sales.rincian_biaya saat sinkron dana (komisi, pre-order, PPh 22, logistik)."),
    _E(mp="tiktok", area="Pesanan", fitur="Webhook pesanan baru (notifikasi detik)", status="otomatis",
       dipakai="Notifikasi pesanan", bukti="Kiriman tipe 1 diterima & tanda tangan cocok 2026-11-11",
       catatan="POST /webhook/tiktok; aktif setelah URL didaftarkan di Partner Center → "
       "Webhooks (Order status change). Cadangan: cek tiap menit."),
    _E(mp="tiktok", area="Iklan", fitur="Biaya iklan GMV Max (total toko)", status="otomatis",
       catatan="Dari transaksi GMV_PAYMENT_FOR_TIKTOK_ADS di statement."),
    _E(mp="tiktok", area="Iklan", fitur="Biaya GMV Max per pesanan/produk", status="belum_diuji",
       bukti="Dikonfirmasi asisten TikTok Shop Partner 2026-11-15: field gmv_max_ad_fee_amount & gmv_max_coupon_fee di fee_tax_breakdown "
             "/finance/202501/.../statement_transactions (scope Finance Information)",
       catatan="Statement itu sudah ditarik dan rincian_biaya menyimpan semua kunci fee apa adanya, "
               "periksa apakah kuncinya muncul di data toko sebelum dipakai per produk."),
    _E(mp="tiktok", area="Iklan", fitur="Nyalakan/matikan/jadwal iklan GMV Max", status="tidak_ada",
       bukti="Dikonfirmasi asisten TikTok Shop Partner 2026-11-15: tidak ada OpenAPI manajemen GMV Max",
       catatan="Tidak ada API di Seller Center; jadwal iklan diatur manual (Kalender Iklan memberi pengingat)."),
    _E(mp="tiktok", area="Stok", fitur="Baca stok listing", status="otomatis",
       catatan="Penuh tiap {JEDA_STOK_JAM} jam + listing yang baru laku setiap sinkron pesanan."),
    _E(mp="tiktok", area="Stok", fitur="Kirim stok gudang ke listing", saklar="STOK_KIRIM_AKTIF", status="aktif",
       dipakai="Stok Gudang → Kirim", catatan="Dimatikan selama BigSeller masih mengatur stok."),
    _E(mp="tiktok", area="Harga", fitur="Ubah harga listing", status="aktif", dipakai="Harga, Saran Otomatis",
       catatan="Pratinjau + konfirmasi."),
    _E(mp="tiktok", area="Promosi", fitur="Buat promo diskon / flash sale", status="aktif", dipakai="Promosi",
       bukti="Kontrak diuji 2026-09-25", catatan="Produk wajib dikirim terpisah setelah promo dibuat."),
    _E(mp="tiktok", area="Promosi", fitur="Flash sale harian otomatis", saklar="TIKTOK_FLASH_AUTO", status="otomatis",
       catatan="Didaftarkan tiap malam untuk besok."),
    _E(mp="tiktok", area="Promosi", fitur="Ubah harga produk di promo berjalan", status="aktif",
       catatan="Mengirim seluruh isi promo agar produk lain tidak terlepas."),
    _E(mp="tiktok", area="Promosi", fitur="Tambah produk ke promo diskon yang sudah ada", status="aktif",
       bukti="2026-11-13/14: 14 produk masuk DISKON TETAP 2905-3112 (58→72), produk lama utuh, harga terbaca persis",
       catatan="Baca-gabung-tulis + baca ulang. Diskon tetap & flash sale boleh bertumpuk."),
    _E(mp="tiktok", area="Promosi", fitur="Baca promo Smart Growth / SmartAuto", status="tidak_ada",
       bukti="Galat 17029028 = 'activities not in your shop' (aktivitas milik platform, bukan masalah izin). "
             "Dikonfirmasi asisten TikTok Shop Partner 2026-11-15: tidak ada API baca maupun pengecualian produk Smart Growth/SmartAuto",
       catatan="Vouchernya terbaca, aktivitas promonya tidak. Pengecualian produk hanya lewat Account Manager."),
    _E(mp="tiktok", area="Promosi", fitur="Baca campaign platform & status pendaftaran produk (Gajian Sale, 12.12, Voucher Boost, flash sale TikTok)",
       status="baca", dipakai="Promosi → Campaign TikTok; email + push sekali per pendaftaran yang menunggu konfirmasi (dicek sekali sehari)",
       bukti="13 Des 2026: Promotion API 202611 membalas di toko ID: GET /promotion/202611/campaign_groups (6 grup), "
             "/campaigns, /registered_campaigns (41 pernah didaftar, 13 aktif; Voucher Boost 103 produk: 53 disetujui, "
             "52 terjadwal, 50 kedaluwarsa), /registered_campaigns/counts, /pending_campaign_registrations (GARDENIA didaftarkan "
             "tim TikTok 1 Des 2025, menunggu konfirmasi). Juga /product_campaigns/{id}/products|registrations|registrations/{rid}/skus. "
             "Semua GET: mendaftar/menarik produk tetap tidak ada. Riwayat: diuji 2026-09-28, semua path 404. Diuji ulang 2026-11-15 dengan app 'tokocontoh main' "
             "(GET /api/tiktok/sync/probe-campaign): 23 path POST 404; /promotion/{v}/campaigns ada "
             "(POST 405) tapi GET 'Invalid API version' di 14 versi 202309–202510. "
             "Dikonfirmasi asisten TikTok Shop Partner 2026-11-15: tidak ada OpenAPI publik untuk daftar/daftar-produk/ubah harga campaign",
       catatan="Daftar produk tetap manual di Seller Center. Harga campaign tidak bisa diubah setelah produk "
               "didaftarkan, tarik produk lalu daftar ulang. API kini bisa membaca campaign yang dibuka, kandidat "
               "produk, status pendaftaran, dan undangan yang menunggu konfirmasi."),
    _E(mp="tiktok", area="Voucher", fitur="Baca voucher & produknya", status="otomatis", dipakai="Rekomendasi Voucher"),
    _E(mp="tiktok", area="Voucher", fitur="Buat voucher dari saran (pelanggan baru, pembeli berulang, voucher toko)",
       status="aktif", dipakai="Rekomendasi Voucher → Buat di TikTok",
       bukti="14 Des 2026: voucher pertama terbuat lewat POST /promotion/202611/coupons (ID 7000000000000000015, pembeli "
             "berulang Rp4.000 min. Rp220.000, kuota 10, 6 produk), dibaca ulang cocok. Template ID: kuota wajib "
             "total_claim_limit (redemption_limit ditolak 17029001); batas potongan persen harus ≥ persen × min. belanja "
             "(17029112), bila tidak dikirim sebagai potongan tetap; masa pakai ABSOLUTE diterima",
       catatan="Khusus superadmin, pratinjau + token konfirmasi, satu voucher per konfirmasi, dibaca ulang dari TikTok."),
    _E(mp="tiktok", area="Voucher", fitur="Buat / ubah / akhiri voucher", status="belum_dibangun",
       bukti="13 Des 2026: Promotion API 202611 mendokumentasikan POST /promotion/202611/coupons, PUT /coupons/{id}, "
             "POST /coupons/{id}/deactivate (scope seller.promotion.write, sama dengan flash sale). Pembuatan dari saran sudah dibangun (entri di atas). "
             "Riwayat: diuji 2026-09-28: create 404, update 405. Dikonfirmasi asisten TikTok Shop Partner 2026-11-15: voucher hanya bisa dibaca "
             "(/promotion/202406/coupons/search & /coupons/{id}); buat/ubah/akhiri hanya di Seller Center",
       catatan="Jenis: biasa, follower, ulasan, chat, khusus kreator, LIVE, kode promo; mengikuti template pasar. "
               "Voucher Smart Growth tetap dari TikTok. Ubah dan akhiri voucher masih di Seller Center."),
    _E(mp="tiktok", area="Pengiriman", fitur="Atur pengiriman (jemput)", status="aktif", dipakai="Pesanan",
       catatan="Khusus superadmin, pratinjau + konfirmasi."),
    _E(mp="tiktok", area="Pengiriman", fitur="Cetak resi (PDF, gabungan)", status="aktif", dipakai="Pesanan"),
    _E(mp="tiktok", area="Retur", fitur="Permintaan retur + riwayat sengketa", status="aktif", dipakai="Bukti Retur",
       catatan="Ditarik lewat tombol (superadmin)."),
    _E(mp="tiktok", area="Produk", fitur="Status listing & alasan dibekukan", status="otomatis",
       catatan="Dipindai saat sinkron stok."),
    _E(mp="tiktok", area="Produk", fitur="Buat listing baru", status="belum_dibangun",
       catatan="TikTok adalah katalog sumber; listing dibuat di Seller Center."),
    _E(mp="tiktok", area="Analitik", fitur="Performa produk (dilihat, klik)", status="aktif",
       catatan="Lewat aplikasi TikTok utama, dibaca saat dibutuhkan."),
    _E(mp="tiktok", area="Affiliate", fitur="Kolaborasi terbuka produk (komisi, jumlah kreator)", status="baca",
       catatan="POST search, hanya baca; halaman /affiliate tab Produk affiliate.",
       bukti="2026-11-12 probe-affiliate: HTTP 200, 5 data, ada halaman berikutnya"),
    _E(mp="tiktok", area="Affiliate", fitur="Kandidat kreator (pengumpul latar + saringan fashion wanita)", status="otomatis",
       dipakai="Affiliate → Kandidat kreator",
       catatan="1 halaman pencarian kreator tiap ±4 menit, maks 50 halaman, sekali seminggu → kreator_kandidat "
               "+ rekam mingguan (konsistensi GMV). Disaring & diperingkat dari DB. Avatar, kategori (nama dari "
               "/product/202309/categories), demografi pengikut ikut; % gender = basis poin (4884 = 48,84%). "
               "Batas laju = 'shared app-group rate limit' (dipakai bersama panggilan app lain), bukan per endpoint.",
       bukti="2026-11-15: kategori & demografi terbaca dari data nyata. 2026-11-25: search_text & creator_username "
             "DIABAIKAN (cari 'kreator_satu' → kreator acak); hasil hampir semua level 6–8, kreator kecil penjual LIVE "
             "tidak pernah muncul. Syarat level 5 → 3, skor berbobot LIVE (porsi GMV live + rata-rata penonton live)."),
    _E(mp="tiktok", area="Affiliate", fitur="Cari kreator di marketplace kreator", status="baca",
       catatan="POST search, hanya baca; halaman /affiliate. GMV kreator dalam USD (bukan Rupiah; menurut "
               "asisten TikTok tidak ada opsi mata uang lokal di endpoint ini, hanya di Analytics). "
               "Halaman berikutnya wajib membawa search_key dari halaman pertama. Sering 429 (36009002).",
       bukti="2026-11-12 probe-affiliate: HTTP 200, 12 data. 2026-11-14: halaman 2 (offset 12→24) "
             "tanpa kreator berulang; gmv.currency = USD"),
    _E(mp="tiktok", area="Affiliate", fitur="Permintaan sampel kreator", status="baca",
       catatan="POST search, hanya baca; halaman /affiliate tab Permintaan sampel. Saran memakai penjualan kreator "
               "untuk produk kita (pesanan affiliate), porsi LIVE, penjualan & stok produk, dan pcs balik modal sampel.",
       bukti="2026-11-12 probe-affiliate: HTTP 200, 5 data, ada halaman berikutnya"),
    _E(mp="tiktok", area="Affiliate", fitur="Pesanan affiliate per kreator", status="baca",
       dipakai="Affiliate → Kreator terbukti (GET /api/tiktok/affiliate/penjualan-kreator); sumber pertama undangan otomatis",
       bukti="2026-11-25: POST /affiliate_seller/202410/orders/search {create_time_ge, create_time_lt}, page_token; "
             "skus[] berisi creator_username, content_type (LIVE/VIDEO/SHOP/LINKSHARE), quantity, price, komisi, "
             "fully_return, target_collaboration_id. TIDAK ada creator_open_id → ID undangan dicari lewat pencarian "
             "kreator (keyword, hanya diterima bila username cocok persis), terbukti 25 Nov: @queensrahelia ketemu.",
       catatan="Maks 80 halaman (1.600 pesanan) per baca, cache 6 jam."),
    _E(mp="shopee", area="Affiliate", fitur="Daftar targeted campaign (AMS)", status="baca",
       bukti="24 Nov 2026: GET v2.ams.get_targeted_campaign_list (page_no, page_size) -> 11 campaign (mis. 'komisi mombeb' "
             "2 affiliate 15 item 15-20%); get_targeted_campaign_settings wajib campaign_id"),
    _E(mp="shopee", area="Affiliate", fitur="Isi targeted campaign: produk yang bisa ditambah, affiliate terkelola, setelan campaign",
       status="baca",
       bukti="24 Nov 2026: get_targeted_campaign_settings(campaign_id) -> affiliate_list + item_list (rate); "
             "get_targeted_campaign_addable_product_list (page_no, page_size) 48 produk; get_managed_affiliate_list 3"),
    _E(mp="shopee", area="Affiliate", fitur="Undang kreator / kampanye targeted (AMS), tulis", status="otomatis", saklar="SHOPEE_UNDANG_OTOMATIS",
       dipakai="Affiliate > Shopee > Rencana undangan (GET/POST /api/shopee/write/ams/undangan/*); harian services/shopee_undangan.kirim_harian",
       catatan="Harian (maks 1 kampanye/hari, 5 kreator, 5 produk) sejak 25 Nov; manual tetap bisa. Komisi 10-15% dari harga "
               "NYATA pesanan Shopee 90 hari (produk tanpa pesanan tidak ditawarkan), dibaca ulang.",
       bukti="24 Nov 2026: create_new_targeted_campaign (campaign_name, period_start/end_time, is_set_budget, "
             "seller_message, item_list[item_id, rate], affiliate_list[affiliate_id]) -> campaign Upcoming, dibaca ulang "
             "cocok (1 kreator, 4 produk 15%). 17 Nov 2026: app utama 403 untuk v2.ams (AMS hanya untuk app kategori Affiliate Marketing Solution "
             "Management); app kedua \"TokoContoh Affiliate\" tersambung 23 Nov dan endpoint baca jalan."),
    _E(mp="shopee", area="Affiliate", fitur="Permintaan sampel kreator", status="tidak_ada",
       bukti="26 Nov 2026: v2.ams get_sample_request_list / get_free_sample_list / get_sample_list / "
             "get_sample_application_list / query_sample_request_list / get_sample_order_list / "
             "get_affiliate_sample_list -> HTTP 404; asisten AI Shopee Open Platform: tidak ada dokumentasi resmi. "
             "13 Des 2026: daftar resmi modul AMS (39 endpoint) tetap tanpa sampel; yang baru: get_shop_suggested_rate "
             "(toko kita: saran komisi 7–12%), batch_get_products_suggested_rate, get_managed_affiliate_list",
       catatan="Setujui/tolak sampel di Seller Center Shopee → Affiliate. Yang ada API-nya: kinerja per affiliate "
               "(get_affiliate_performance: affiliate_id, penjualan, pcs, klik, komisi)."),
    _E(mp="lazada", area="Affiliate", fitur="Atur komisi & laporan Sponsored Affiliate (LazAffiliate)", status="belum_dibangun",
       dipakai="GET /api/lazada/probe-affiliate-sa (diagnostik)",
       bukti="27 Nov 2026: Lazada menerbitkan Sponsored Affiliate API: /affiliate/sa/campaign/rate/query|update, "
             "/item/commission/update|remove, /report/order/list, /report/product/list, /report/revenue/get, "
             "/report/investment/get, /transaction/list, /tc/agreement/get|sign, /campaign/pause (POST, wilayah ID ada). "
             "13 Des 2026: probe -> InsufficientPermission (app belum diberi izin grup API ini). "
             "24 Nov asisten Lazada masih menyatakan tidak ada.",
       catatan="Minta izin grup Sponsored Affiliate di Lazada Open Platform console untuk app kita. Mengundang kreator "
               "tetap tidak ada API."),
    _E(mp="tiktok", area="Produk", fitur="Diagnosis & saran listing (bagian Akselerator Penjualan)", status="baca",
       dipakai="Insight > Optimasi Listing (GET /report/optimasi-listing, cache 6 jam)",
       bukti="Diuji 2026-11-25: GET /product/202405/products/diagnoses membalas per produk (mis. "
             "MAIN_IMG_NUMBER_LESS_THAN_FIVE + cara memperbaiki); /product/202405/products/suggestions ada "
             "(saran judul/deskripsi, kosong untuk Begonia). Daftar tugas Akselerator (Smart Growth, flash sale "
             "platform, video AI) TIDAK ada: /product/202501/sales_accelerator/tasks 404."),
    _E(mp="tiktok", area="Affiliate", fitur="Rencana undangan kreator (simulasi)", status="baca",
       dipakai="GET /api/tiktok/affiliate/undangan/rencana",
       bukti="Diuji 2026-11-16: target_collaborations membalas galat validasi berurutan (name, end_time string, "
             "products) → akses ada; /affiliate_seller/202412/conversations terbaca; ID kreator = creator_open_id",
       catatan="Batas atas 300 ribu pengikut + kuartil atas GMV dibuang; komisi 10–15% dari harga nyata."),
    _E(mp="tiktok", area="Affiliate", fitur="Status undangan terkirim (target collaboration)", status="baca",
       dipakai="GET /api/tiktok/affiliate/undangan/status; halaman Affiliate → Rencana undangan",
       bukti="2026-11-17 GET /affiliate_seller/202508/target_collaborations/{id} membalas per kreator "
             "collaboration_status (hanya NORMAL teramati), product_effective_status, showcase_product_count, "
             "content_product_count; POST .../search wajib CollaborationStatus",
       catatan="Tidak ada nilai 'diterima/ditolak' terbukti; respons kreator dinilai dari produk dipajang & konten."),
    _E(mp="tiktok", area="Affiliate", fitur="Kirim undangan kreator otomatis", saklar="AFILIASI_UNDANG_OTOMATIS",
       status="aktif",
       bukti="Skema terbukti 2026-11-16 lewat galat validasi: name, message, end_time (string detik), "
             "products [{id, target_commission_rate (1/100 %)}], creator_user_open_ids. "
             "17 Nov 2026: undangan pertama terkirim (1 kreator, kolaborasi 7000000000000000016); wajib seller_contact_info & free_sample_rule{has_free_sample, is_sample_approval_exempt}",
       catatan="Bawaan mati. Butuh env AFILIASI_KONTAK_EMAIL/AFILIASI_KONTAK_WA. Kirim manual: POST /api/tiktok/affiliate/undangan/kirim?konfirmasi=true (1 kreator)."),
    _E(mp="tiktok", area="Affiliate", fitur="Undang kreator (target collaboration), catatan lama", status="belum_dibangun",
       bukti="Dikonfirmasi asisten TikTok Shop Partner 2026-11-15: POST /affiliate_seller/202508/target_collaborations, scope Manage Seller Affiliate "
             "Collaboration (Affiliate API perlu approval di Partner Center)",
       catatan="MENULIS ke TikTok: wajib pratinjau + konfirmasi bila dibangun."),
    _E(mp="tiktok", area="Pesanan", fitur="Asal pesanan TikTok vs Tokopedia", status="otomatis",
       dipakai="clean_sales.kanal_asal (migrasi 066), GET /report/kanal-asal, kartu di Insight > Optimasi Listing",
       bukti="26 Nov 2026 /sync/probe-asal-pesanan: field commerce_platform; 1.500 pesanan 60 hari = 1.499 "
             "TIKTOK_SHOP, 1 TOKOPEDIA. Pesanan Tokopedia ikut endpoint pesanan yang sama."),
    _E(mp="tiktok", area="Produk", fitur="Riwayat & penilaian perubahan judul", status="otomatis",
       dipakai="judul_produk_riwayat (migrasi 066) diisi sinkron katalog; Peluang > Hasil aksi 'Perubahan judul'",
       catatan="Judul diubah manual di Seller Center; sistem hanya mendeteksi dan menilai 14 hari sebelum vs sesudah."),
    _E(mp="tiktok", area="Affiliate", fitur="Komisi bertingkat kreator terbukti (usulan, setujui di Telegram/Agenda)",
       status="belum_diuji",
       dipakai="services/aksi_komisi_kreator.py; dipilih Agenda harian 08.00 WIB",
       catatan="Awal 10%; ≥50 pcs/30 hari → 15% (batas atas), lebih rendah hanya bila margin <10% setelah fee & HPP. "
               "KOMISI_KREATOR_TETAP (bawaan kreator_satu) tidak pernah dinaikkan. "
               "Dikirim sebagai target collaboration 30 hari; apakah TikTok menerima kolaborasi kedua untuk kreator "
               "yang sudah punya kolaborasi belum terbukti, usulan pertama yang disetujui membuktikannya."),
    _E(mp="tiktok", area="Affiliate", fitur="Buat kolaborasi terbuka", status="belum_dibangun",
       bukti="Dikonfirmasi asisten TikTok Shop Partner 2026-11-15: POST /affiliate_seller/202412/open_collaborations, scope Manage Seller Affiliate Collaboration",
       catatan="Sampel gratis untuk kolaborasi terbuka tidak bisa lewat API (Seller Center)."),
    _E(mp="tiktok", area="Affiliate", fitur="Setujui / tolak permintaan sampel", status="belum_dibangun",
       bukti="Dikonfirmasi asisten TikTok Shop Partner 2026-11-15: POST /affiliate_seller/202507/sample_applications/{application_id}/review; "
             "cari 'Seller Review Sample Applications' di Manage API",
       catatan="MENULIS ke TikTok (sampel = barang keluar), wajib pratinjau + konfirmasi bila dibangun."),
    _E(mp="tiktok", area="Akun", fitur="Skor kesehatan toko", status="tidak_ada",
       bukti="Semua path performance 404. Dikonfirmasi asisten TikTok Shop Partner 2026-11-15: API SPS /analytics/202606/shop_performances/* hanya "
             "untuk toko US; Indonesia hanya lewat Seller Center"),
    _E(mp="tiktok", area="Chat", fitur="Broadcast pesan ke banyak pembeli", status="tidak_ada",
       bukti="Dikonfirmasi asisten TikTok Shop Partner 2026-11-15: tidak ada OpenAPI broadcast",
       catatan="Rencana Broadcast hanya menyusun jadwal; kirim manual."),
    _E(mp="tiktok", area="Chat", fitur="Chat 1:1 pembeli", status="belum_dibangun",
       bukti="Dikonfirmasi asisten TikTok Shop Partner 2026-11-15: Customer Service API /customer_service/202309/conversations (+ /messages; kirim versi "
             "202606), scope Instant Message & Customer Service, perlu approval khusus",
       catatan="Belum diminta izinnya."),

    _E(mp="shopee", area="Pesanan", fitur="Tarik pesanan & detail", status="otomatis",
       catatan="Tiap {SYNC_PESANAN_MENIT} menit; riwayat tahun berjalan disegarkan sekali sehari."),
    _E(mp="shopee", area="Keuangan", fitur="Pencairan (escrow) & fee", status="otomatis"),
    _E(mp="shopee", area="Keuangan", fitur="Rincian biaya per jenis per pesanan", status="otomatis",
       dipakai="Kalkulator Harga", bukti="22 pesanan cair 2026-11-09",
       catatan="Dari order_income escrow; selisih (±1,1%, kemungkinan ongkir) masuk 'lain'."),
    _E(mp="shopee", area="Pesanan", fitur="Webhook pesanan baru (notifikasi detik)", status="otomatis",
       dipakai="Notifikasi pesanan", bukti="Push verifikasi (kode 0) diterima & tanda tangan cocok 2026-11-11", catatan="POST /webhook/shopee; aktif setelah URL didaftarkan di Open Platform → "
       "Push Mechanism (Order Status Push); tanda tangan memakai Live Push Partner Key (env SHOPEE_PUSH_PARTNER_KEY). Cadangan: cek tiap menit."),
    _E(mp="shopee", area="Iklan", fitur="Biaya iklan harian (total toko)", status="otomatis"),
    _E(mp="shopee", area="Iklan", fitur="Performa iklan per produk + penilaian untung/rugi", status="baca",
       dipakai="GET /api/shopee/write/ads/rencana",
       catatan="ROAS dibanding ROAS impas (harga ÷ margin kontribusi). Saldo iklan Rp0 per 2026-11-16."),
    _E(mp="shopee", area="Iklan", fitur="Jeda otomatis kampanye rugi", saklar="IKLAN_OTOMATIS_AKTIF", status="aktif",
       bukti="Diuji 2026-11-16: /api/v2/ads/edit_manual_product_ads membalas galat parameter (campaign_id 0), "
             "bukan galat izin → akses ada; edit_auto_product_ads = ads_deprecated; get_total_balance terbaca",
       catatan="Bawaan mati = simulasi harian ke Telegram. Jeda sungguhan belum pernah dijalankan ke toko."),
    _E(mp="shopee", area="Iklan", fitur="Usulan jeda iklan rugi (setujui di Telegram atau dashboard Agenda)",
       status="aktif", dipakai="services/aksi_iklan_shopee.py, dari rencana iklan harian selama jeda otomatis mati",
       catatan="Saat eksekusi rencana dihitung ulang; kampanye yang tidak lagi dinilai rugi tidak dijeda. "
               "Usulan yang ditolak tidak diulang 7 hari."),
    _E(mp="shopee", area="Iklan", fitur="Buat kampanye iklan produk", status="belum_diuji",
       catatan="create_manual_product_ads belum dicoba; menyalakan iklan masih saran manual."),
    _E(mp="shopee", area="Stok", fitur="Baca stok listing", status="otomatis"),
    _E(mp="shopee", area="Stok", fitur="Kirim stok gudang ke listing", saklar="STOK_KIRIM_AKTIF", status="aktif"),
    _E(mp="shopee", area="Harga", fitur="Ubah harga listing / harga dalam Diskon", status="aktif",
       catatan="Khusus superadmin."),
    _E(mp="shopee", area="Promosi", fitur="Flash sale toko", status="aktif", dipakai="Promosi → Flash Sale Shopee"),
    _E(mp="shopee", area="Promosi", fitur="Flash sale harian otomatis", saklar="SHOPEE_FLASH_AUTO", status="otomatis"),
    _E(mp="shopee", area="Promosi", fitur="Kampanye Diskon baru (dari Saran Otomatis)", status="aktif",
       bukti="2026-11-14: Diskon 500000000000017 (Iris, 4 varian) dibuat, 4 anggota terbaca ulang",
       catatan="Mulai digeser ≥1 jam (syarat Shopee). Isi & harga promo dibaca lewat /api/shopee/write/_discount-items."),
    _E(mp="shopee", area="Promosi", fitur="Bundle deal & add-on deal", status="aktif",
       catatan="Produk utama add-on tidak bisa masuk bundle."),
    _E(mp="shopee", area="Promosi", fitur="Hadiah Ikuti Toko", status="aktif",
       catatan="Jangan uji endpoint 'end', langsung menghentikan promo berjalan."),
    _E(mp="shopee", area="Promosi", fitur="Boost produk (5 slot / 4 jam)", saklar="SHOPEE_BOOST_AUTO", status="otomatis"),
    _E(mp="shopee", area="Promosi", fitur="Daftar campaign platform (9.9, 11.11)", status="tidak_ada",
       catatan="Daftar manual di Seller Centre."),
    _E(mp="shopee", area="Voucher", fitur="Buat / hapus voucher toko", status="aktif", dipakai="Promosi → Voucher Shopee"),
    _E(mp="shopee", area="Voucher", fitur="Voucher toko selalu tersedia (otomatis)", saklar="SHOPEE_VOUCHER_AUTO",
       status="otomatis"),
    _E(mp="shopee", area="Pengiriman", fitur="Atur pengiriman (jemput)", status="belum_diuji", dipakai="Pesanan"),
    _E(mp="shopee", area="Pengiriman", fitur="Cetak resi (PDF)", status="belum_diuji", dipakai="Pesanan"),
    _E(mp="shopee", area="Retur", fitur="Permintaan retur + foto bukti", status="aktif", dipakai="Bukti Retur"),
    _E(mp="shopee", area="Produk", fitur="Buat listing baru", status="aktif",
       bukti="8 listing terbit 2026-10-17", catatan="Panduan ukuran wajib per kategori."),
    _E(mp="shopee", area="Akun", fitur="Skor kesehatan toko", status="otomatis",
       catatan="Dipakai audit mingguan."),
    _E(mp="shopee", area="Chat", fitur="Chat pembeli", status="belum_dibangun",
       catatan="Endpoint kandidat belum diverifikasi."),

    _E(mp="lazada", area="Pesanan", fitur="Tarik pesanan & item", status="otomatis",
       catatan="Otomatis untuk bulan berjalan; bulan lama lewat sinkron manual."),
    _E(mp="lazada", area="Keuangan", fitur="Transaksi keuangan (fee, pencairan, retur)", status="otomatis",
       bukti="Dipetakan dari data nyata 2026-11-08"),
    _E(mp="lazada", area="Keuangan", fitur="Rincian biaya per jenis per pesanan", status="otomatis",
       dipakai="Kalkulator Harga", catatan="Dikelompokkan dari fee_name transaksi keuangan."),
    _E(mp="lazada", area="Iklan", fitur="Biaya iklan Sponsored Solutions (total toko per bulan)", status="otomatis",
       bukti="24 Nov 2026: getReportOverview 4 bizCode terbaca (spend 60 hari Rp0); disimpan ke ads_cost tiap sinkron"),
    _E(mp="lazada", area="Stok", fitur="Baca stok listing", status="otomatis"),
    _E(mp="lazada", area="Stok", fitur="Kirim stok gudang ke listing", saklar="STOK_KIRIM_AKTIF", status="aktif"),
    _E(mp="lazada", area="Harga", fitur="Ubah harga / harga diskon listing", status="aktif", catatan="Khusus superadmin."),
    _E(mp="lazada", area="Harga", fitur="Usulan harga diskon (Agenda / Telegram, 1 ketukan)", status="belum_diuji",
       dipakai="services/aksi_harga_lazada.py, dari peluang 'lebih mahal di Lazada' & 'laku tanpa promo'",
       catatan="Hanya SalePrice; margin ≥10% setelah fee (fee Lazada masih asumsi 17%), turun maks 40%, stok > 0, satu listing aktif; dicek ulang saat dijalankan."),
    _E(mp="tiktok", area="Retur", fitur="Tarik retur otomatis harian (TikTok + Shopee, 30 hari)",
       saklar="RETUR_SYNC_AKTIF", status="otomatis",
       dipakai="scheduler harian, semua toko terhubung; ringkasan jumlah (termasuk nol) dan galat per toko → Telegram",
       bukti="18 Nov 2026: dibangun. 20 Nov: TikTok ditolak 105005 (app Main belum punya scope Return & Refund); "
             "dulu hanya toko pertama yang ditarik dan galat tertelan. 22 Nov: scope aktif, tarik berhasil; "
             "15 retur 4 Okt s/d 21 Nov terisi (total 139). Shopee normal"),
    _E(mp="tiktok", area="Stok", fitur="Kirim stok dalam detik setelah webhook pesanan (TikTok + Shopee)",
       saklar="STOK_CERMIN_DARI_WEBHOOK", status="otomatis",
       dipakai="webhook pesanan -> satu putaran sinkron + cermin (jeda STOK_WEBHOOK_JEDA_DETIK); butuh STOK_KIRIM_AKTIF + STOK_CERMIN_OTOMATIS",
       bukti="18 Nov 2026: dibangun, bawaan mati; jadwal 20 menit tetap sebagai cadangan. Gagal 3x berturut-turut per listing -> Telegram",
       catatan="Lazada belum: tidak ada webhook pesanan Lazada. Sejak 22 Nov webhook juga memicu sinkron pesanan saja "
               "(SINKRON_DARI_WEBHOOK, hanya pesanan BARU, jeda SINKRON_WEBHOOK_JEDA_DETIK=900) walau kirim stok mati."),
    _E(mp="tiktok", area="Retur", fitur="Setujui atau sanggah retur pembeli (TikTok + Shopee) dari Scan Resi / Bukti Retur",
       status="aktif", dipakai="POST /report/retur-aksi/jalankan (superadmin, konfirmasi, audit + Telegram, status dibaca ulang)",
       bukti="22 Nov 2026: dibangun dari probe baca nyata (TikTok seller_next_action SELLER_RESPOND_RECEIVE_PACKAGE + "
             "5 alasan tolak; Shopee retur PROCESSING). Belum ada aksi tulis yang dieksekusi.",
       catatan="Foto bukti sanggahan TikTok bisa dilampirkan (POST /product/202309/images/upload, uri jadi images[].image_id); Shopee: foto ke media_space/upload_image, URL di /returns/dispute images (dibangun 23 Nov 2026, belum diuji di retur nyata)."),
    _E(mp="tiktok", area="Promosi", fitur="Daftar / tarik produk di campaign platform (Gajian Sale, 12.12, Voucher Boost) + batas L30D",
       status="tidak_ada", bukti="23 Nov 2026: jawaban AI Partner Center TikTok untuk app Custom Toko Contoh Main: tidak ada OpenAPI umum; Partner Campaign API hanya untuk kampanye affiliate/agensi. "
             "13 Des 2026: Promotion API 202611 menambah BACA campaign, kandidat produk, dan status pendaftaran (lihat entri baca campaign); mendaftar/menarik tetap tidak ada. Batas harga per SKU mungkin terbaca dari kandidat produk (belum diuji)",
       catatan="Pakai template Excel dari Seller Center + Campaign Builder > Isi template campaign TikTok."),
    _E(mp="tiktok", area="Promosi", fitur="Buat / ubah / akhiri voucher toko & voucher follower",
       status="belum_dibangun", bukti="23 Nov 2026: jawaban AI Partner Center: tidak ada API tulis. 13 Des 2026: Promotion API 202611 kini mendokumentasikan Create/Update/Deactivate Coupon (lihat entri Voucher). 14 Des 2026: pembuatan voucher pelanggan baru, pembeli berulang, dan voucher toko dari saran sudah dibangun; voucher follower belum"),
    _E(mp="tiktok", area="Pemasaran", fitur="Broadcast ke follower / pembeli (Customer Engagement)",
       status="tidak_ada", bukti="23 Nov 2026: jawaban AI Partner Center TikTok untuk app Custom Toko Contoh Main: API ada (seller.customer_engagement.write) tapi hanya penjual lokal AS dan butuh persetujuan"),
    _E(mp="tiktok", area="Chat", fitur="Baca / balas chat pembeli (Customer Service API)",
       status="tidak_ada", bukti="23 Nov 2026: jawaban AI Partner Center TikTok untuk app Custom Toko Contoh Main: API ada (seller.customer_service) tapi butuh persetujuan khusus"),
    _E(mp="tiktok", area="Iklan", fitur="Kinerja & biaya GMV Max",
       status="tidak_ada", bukti="23 Nov 2026: jawaban AI Partner Center TikTok untuk app Custom Toko Contoh Main: tidak ada API kinerja iklan; biaya hanya terlihat di transaksi finance (sudah dipakai)"),
    _E(mp="tiktok", area="Program", fitur="Status keikutsertaan PayLater Cicilan 0% (Asuransi Pengiriman belum terlihat)",
       status="baca", bukti="23 Nov 2026: AI Partner Center: tidak ada API status program. 13 Des 2026: PayLater muncul sebagai campaign SHOP "
             "subtipe SHOP_BUY_NOW_PAY_LATER di Promotion API 202611: 'PayLater 0% Interest Free Program' approved_count 1. "
             "Asuransi Pengiriman tidak muncul di daftar campaign"),
    _E(mp="shopee", area="Affiliate", fitur="Kinerja affiliate toko, kreator rekomendasi, kampanye terbuka (app AMS)",
       status="baca", dipakai="GET /api/shopee/write/ams/probe; uji parameter GET /api/shopee/write/ams/coba",
       bukti="23 Nov 2026: tersambung lewat akun utama (toko 100000001). Parameter benar: marker_type=AmsMarker; "
             "get_shop_performance period_type=Last30d + order_type=ConfirmedOrder + start/end_date YYYYMMDD; "
             "recommended_affiliate_list page_no/page_size. 30 hari: 4 pesanan, Rp927.727, 363 klik, komisi Rp46.386, ROI 20.",
       catatan="query_affiliate_list parameternya belum ketemu."),
    _E(mp="tiktok", area="Program", fitur="Misi penjual Growth Center (daftar misi, progres, klaim hadiah)",
       status="tidak_ada", bukti="23 Nov 2026: AI Partner Center TikTok: tidak ada OpenAPI untuk misi Growth Center; "
             "API SKPP (/product/202606/skpps/*) hanya untuk penjual AS yang memenuhi syarat, tanpa endpoint klaim",
       catatan="Pantau dan klaim manual di Seller Center (lencana Misi aktif)."),
    _E(mp="shopee", area="Program", fitur="Misi penjual", status="tidak_ada",
       bukti="23 Nov 2026: tidak ada API; Seller Center Shopee juga tidak punya menu misi (dicek pemilik)"),
    _E(mp="lazada", area="Harga", fitur="Tangga harga Lazada (harga umpan: naik tiap 10 unit, turun bila sepi)",
       saklar="HARGA_TANGGA_AKTIF", status="otomatis",
       dipakai="GET /api/lazada/write/harga-tangga (laporan); scheduler harian → Telegram",
       bukti="17 Nov 2026: dibangun; bawaan mode laporan. Angka dihitung kode; penjaga: impas+margin, batas TikTok +15%, "
             "maks 3 tangga, 1 perubahan/hari, baca ulang dari Lazada setelah menulis",
       catatan="Berlaku untuk HARGA_TANGGA_PRODUK. Nyalakan HARGA_TANGGA_AKTIF=true setelah melihat laporan ~1 minggu."),
    _E(mp="lazada", area="Harga", fitur="Pemantau harga Lazada vs TikTok harian (+ ringkasan LLM)", saklar="PANTAU_HARGA_AKTIF", status="otomatis",
       dipakai="GET /api/lazada/write/pantau-harga; scheduler harian → Telegram",
       bukti="17 Nov 2026: dibangun; perbandingan & margin dihitung kode, LLM (OpenRouter, env OPENROUTER_API_KEY/OPENROUTER_MODEL) hanya merangkum",
       catatan="HANYA membaca & mengabari; tidak mengubah harga. Pesan tidak diulang bila temuan sama."),
    _E(mp="lazada", area="Produk", fitur="Tambah SKU/varian ke listing yang sudah ada", status="tidak_ada",
       bukti="2026-11-17 POST /product/update dengan <Sku> baru tanpa SkuId ditolak: code=4216 E501 "
             "'skuId is a mandatory field and must be filled in'; listing tidak berubah",
       catatan="Tambahkan varian manual di Seller Center; harga & stoknya bisa diisi lewat alat yang ada. "
               "GET /api/lazada/tambah-sku/pratinjau hanya membaca SKU TikTok yang belum ada di Lazada."),
    _E(mp="lazada", area="Voucher", fitur="Baca voucher & Flexi Combo", status="otomatis",
       dipakai="Rekomendasi Voucher",
       bukti="Diuji 2026-11-15 (GET /api/lazada/probe-voucher): /promotion/vouchers/get COLLECTIBLE_VOUCHER "
             "10 voucher, CODE_VOUCHER 0; /promotion/flexicombo/list 2, kolom sesuai pemetaan",
       catatan="Sinkron tiap jam ke Promosi (hanya status ONGOING/NOT_START)."),
    _E(mp="lazada", area="Voucher", fitur="Buat voucher toko & voucher pengikut", status="aktif",
       bukti="Diuji 2026-11-16: /promotion/voucher/create COLLECTIBLE_VOUCHER ENTIRE_SHOP MONEY_VALUE_OFF, "
             "display_area REGULAR_CHANNEL (id 900000000000018) & STORE_FOLLOWER (id 900000000000019) "
             "terbuat NOT_START, dibaca ulang cocok. STORE_NEW_BUYER_ONLY ditolak (E023 invalid display area)",
       catatan="Khusus superadmin, pratinjau + token. Voucher pembeli baru hanya lewat Seller Center."),
    _E(mp="lazada", area="Promosi", fitur="Flash sale toko (Store Flash Sale API)", status="belum_dibangun",
       bukti="13 Des 2026: dokumentasi Lazada: CreateStoreFlashSale, UpdateStoreFlashSale, Activate/Deactivate, "
             "getStoreFlashSale, ListStoreFlashSale",
       catatan="Baru berguna bila pesanan Lazada naik (0 pesanan sejak Juni 2026)."),
    _E(mp="tiktok", area="Promosi", fitur="Hidupkan lagi promo/flash sale yang berakhir ≤7 hari (Republish Activity)",
       status="belum_dibangun",
       bukti="13 Des 2026: changelog TikTok 19 Jul 2026: POST /promotion/202607/activities/{id}/republish untuk "
             "FIXED_PRICE, FLASHSALE, DIRECT_DISCOUNT; produk & SKU ikut, hanya periode baru",
       catatan="Bisa menggantikan buat-ulang flash sale harian (lebih sedikit panggilan API)."),
    _E(mp="tiktok", area="Affiliate", fitur="Kabar permintaan sampel baru (email + push dengan saran beri/tolak)",
       status="otomatis", dipakai="Tiap 3 jam bersama sinkron pesanan; sekali per permintaan; tautan ke Affiliate → Permintaan sampel",
       bukti="14 Des 2026: dibangun dengan pencarian sampel status PENDING (API yang sama dengan halaman Affiliate), "
             "tanpa webhook sehingga tidak perlu pengaturan di Partner Center"),
    _E(mp="tiktok", area="Affiliate", fitur="Webhook permintaan sampel baru / berubah status + deeplink permintaan sampel",
       status="belum_dibangun",
       bukti="13 Des 2026: changelog TikTok 30 Des 2025: webhook Sample Application Status Change dan API Seller Get Sample "
             "Request Deeplink (202512)",
       catatan="Kabar sampel sudah berjalan lewat pencarian berkala; webhook hanya mempercepat dan butuh langganan event di Partner Center."),
    _E(mp="shopee", area="Konten", fitur="Unggah video & kinerja video (modul Video)", status="belum_dibangun",
       bukti="13 Des 2026: dokumentasi Shopee: post_video, init/upload/complete_video_upload, get_video_performance_list, "
             "get_video_detail_product_performance"),
    _E(mp="shopee", area="Iklan", fitur="Iklan GMS produk (create/edit_gms_product_campaign)", status="belum_dibangun",
       bukti="13 Des 2026: dokumentasi Shopee modul Ads: check_create_gms_product_campaign_eligibility, create/edit_gms_product_campaign, "
             "get_gms_campaign_performance",
       catatan="Iklan Shopee sedang mati karena saldo Rp0."),
    _E(mp="lazada", area="Promosi", fitur="Buat Flexi Combo bertingkat", status="aktif",
       bukti="Diuji 2026-11-16: /promotion/flexicombo/create apply=ENTIRE_STORE (ENTIRE_SHOP ditolak "
             "'No enum constant FcScopeEnum'), criteria_type QUANTITY, discount_type discount, "
             "criteria/discount_value JSON list → id 900000000000020, dibaca ulang cocok",
       catatan="Khusus superadmin, pratinjau + token."),
    _E(mp="lazada", area="Promosi", fitur="Akhiri voucher & Flexi Combo", status="aktif", dipakai="Promo marketplace",
       bukti="17 Nov 2026: /promotion/voucher/deactivate (id+voucher_type) & /promotion/flexicombo/deactivate (id), "
             "diuji ID 0 -> CAMPAIGN_NOT_FOUND; pratinjau + token + baca ulang"),
    _E(mp="lazada", area="Promosi", fitur="Ubah voucher & Flexi Combo yang sudah ada", status="belum_dibangun",
       catatan="update butuh parameter lengkap yang belum terbukti (voucher: E021, flexi: 'apply' wajib). "
               "Sementara: akhiri lalu buat baru."),
    _E(mp="lazada", area="Pengiriman", fitur="Kemas + siap kirim", status="belum_diuji", dipakai="Pesanan"),
    _E(mp="lazada", area="Pengiriman", fitur="Cetak resi (PDF)", status="belum_diuji", dipakai="Pesanan"),
    _E(mp="lazada", area="Retur", fitur="Permintaan retur (tarik harian ke Bukti Retur)", status="otomatis",
       bukti="24 Nov 2026: /reverse/getreverseordersforseller + detail + alasan tolak terbaca (1 retur, sudah refund)"),
    _E(mp="lazada", area="Retur", fitur="Setujui / tolak retur", status="belum_dibangun",
       catatan="Menunggu retur Lazada yang benar-benar menunggu tindakan untuk membuktikan bentuk API tulis."),
    _E(mp="lazada", area="Pesanan", fitur="Push pesanan (webhook) memicu sinkron", status="otomatis",
       bukti="24 Nov 2026: Push Mechanism diaktifkan, 2 pesan uji (message_type 0) diterima, tanda tangan "
             "HMAC-SHA256(app_secret, app_key + body) cocok, 0 ditolak"),
    _E(mp="lazada", area="Produk", fitur="Buat listing baru", status="aktif",
       bukti="Diuji 2026-11-16: Begonia, Magnolia, Marigold, Petunia terbit Active lewat /product/create, dibaca ulang",
       catatan="Stok dibuat 0. Pratinjau menahan kategori di luar saran Lazada, atribut wajib "
               "kategori yang kosong, dan deskripsi tanpa tabel ukuran."),
    _E(mp="lazada", area="Produk", fitur="Saran kategori & atribut wajib kategori", status="baca",
       bukti="Diuji 2026-11-16: /product/category/suggestion/get (wajib product_name + image_url) "
             "dan /category/attributes/get (is_mandatory, options)",
       catatan="Listing salah kategori disuspend (Miscategorisation Policy), 21 listing kena."),
    _E(mp="lazada", area="Produk", fitur="Pindah kategori listing (pulihkan Suspended)", status="aktif",
       bukti="Diuji 2026-11-16: /product/update dengan ItemId+PrimaryCategory+atribut wajib → "
             "10 listing Suspended kembali Active, harga/stok tetap",
       catatan="Khusus superadmin, berkonfirmasi."),
    _E(mp="lazada", area="Produk", fitur="Nonaktifkan listing", status="aktif",
       bukti="Diuji 2026-11-16: /product/deactivate (apiRequestBody ItemId) → Gerbera duplikat InActive",
       catatan="Item tidak dihapus. Produk yang sudah tidak online membalas E0004."),
    _E(mp="lazada", area="Produk", fitur="Baca produk Suspended & alasannya", status="baca",
       bukti="Diuji 2026-11-16: /products/get filter=rejected; /product/item/get memuat rejectReason, "
             "suspendedSkus, subStatus",
       catatan="/products/get tanpa filter (\"all\") tidak memuat produk Suspended."),
]


def katalog() -> dict:
    # Every switch named in KATALOG is read, so a new entry can never show "mati" just because it was
    # missing from a hand-kept list (SHOPEE_UNDANG_OTOMATIS did, 26 Nov 2026).
    nama = {"SYNC_PESANAN_MENIT", "JEDA_STOK_JAM", "STOK_KIRIM_AKTIF", "STOK_CERMIN_OTOMATIS"}
    nama |= {e["saklar"] for e in KATALOG if e.get("saklar")}
    nilai = {k: getattr(settings, k, None) for k in sorted(nama)}
    fitur = []
    for e in KATALOG:
        status = e["status"]
        if e.get("saklar"):
            status = status if nilai.get(e["saklar"]) else "mati"
        fitur.append({
            "marketplace": e["mp"], "area": e["area"], "fitur": e["fitur"], "status": status,
            "status_label": STATUS_LABEL[status],
            "bisa_otomasi": status not in ("baca", "tidak_ada"),
            "saklar": e.get("saklar"), "dipakai": e.get("dipakai"), "bukti": e.get("bukti"),
            "catatan": (e.get("catatan") or "").format(**{k: v for k, v in nilai.items() if v is not None}) or None,
        })
    return {"fitur": fitur, "saklar": {k: v for k, v in nilai.items() if isinstance(v, bool)},
            "status_label": STATUS_LABEL}
