from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from config import profil

BASE_DIR = Path(__file__).resolve().parent.parent

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    DATABASE_URL: str
    UPLOAD_DIR: Path = BASE_DIR / "uploads"
    ASSETS_DIR: Path = BASE_DIR / "assets"
    MAX_UPLOAD_MB: int = 50

    DEFAULT_MARKETPLACE: str = "tiktok"
    ALLOWED_MARKETPLACES: list[str] = ["tiktok", "shopee", "lazada"]

    FRONTEND_URL: str = "http://localhost:5173"
    BACKEND_URL: str = "http://localhost:8000"

    TIKTOK_APP_KEY: str = ""
    TIKTOK_APP_SECRET: str = ""
    TIKTOK_REDIRECT_URI: str = "http://localhost:8000/api/tiktok/oauth/callback"

    TIKTOK_API_BASE: str = "https://open-api.tiktokglobalshop.com"
    TIKTOK_SHOP_CIPHER: str = ""
    TIKTOK_SHOP_CODE: str = ""

    SHOPEE_PARTNER_ID: int = 0
    SHOPEE_PARTNER_KEY: str = ""
    # "Live Push Partner Key" dari Open Platform → Push Mechanism (berbeda dari partner key app).
    SHOPEE_PUSH_PARTNER_KEY: str = ""
    SHOPEE_REDIRECT_URI: str = "http://localhost:8000/api/shopee/oauth/callback"
    # App Shopee KEDUA berkategori Affiliate Marketing Solution Management (AMS API
    # tidak bisa ditambahkan ke app Seller In House System). Kosong = belum ada.
    # Toko BARU yang boleh disambungkan lewat callback OAuth publik (koma). Toko yang sudah
    # punya baris token (sambung ulang) tidak perlu didaftarkan di sini.
    SHOPEE_SHOP_IDS_DIIZINKAN: str = ""
    SHOPEE_AMS_PARTNER_ID: int = 0
    SHOPEE_AMS_PARTNER_KEY: str = ""
    SHOPEE_AMS_REDIRECT_URI: str = ""
    SHOPEE_API_BASE: str = "https://partner.shopeemobile.com"

    LAZADA_APP_KEY: str = ""
    LAZADA_APP_SECRET: str = ""
    LAZADA_REDIRECT_URI: str = "http://localhost:8000/api/lazada/oauth/callback"

    # ── Google Business Profile ────────────────────────────────────
    # Google menyebutnya Client ID/Secret (bukan App Key seperti TikTok &
    # Lazada), jadi namanya disamakan dengan yang tertera di Cloud Console
    # supaya gampang dicocokkan saat menyalin.
    #
    # PENTING: consent screen HARUS berstatus `In production`. Selama masih
    # `Testing`, Google menghapus refresh token tiap 7 hari — scheduler akan
    # berhenti diam-diam seminggu setelah otorisasi.
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:8000/api/google/oauth/callback"
    GOOGLE_SCOPE: str = "https://www.googleapis.com/auth/business.manage"
    # Alamat publik backend ini. Dipakai untuk URL yang harus bisa ditarik
    # pihak luar tanpa token — mis. Lazada menarik gambar panduan ukuran.
    PUBLIC_BASE_URL: str = profil.URL_API_PUBLIK

    LAZADA_API_BASE: str = "https://api.lazada.co.id/rest"
    # Auth pakai domain REGIONAL (id) — domain global auth.lazada.com nge-drop
    # param client_id/redirect_uri saat redirect ke region → "Missing parameter".
    LAZADA_AUTH_URL: str = "https://api.lazada.co.id/oauth/authorize"

    # Auth / JWT — WAJIB diisi di .env (tidak ada default agar fail-fast bila kosong).
    JWT_SECRET: str
    JWT_EXPIRE_HOURS: int = 8
    ALLOWED_ORIGINS: list[str] = ["http://localhost:5173"]

    SENTRY_DSN: str = ""
    SENTRY_ENVIRONMENT: str = "production"

    # "staging" = salinan aman untuk uji coba (DB = branch Neon dari prod).
    # Token di DB salinan adalah token toko SUNGGUHAN, jadi staging tetap
    # berbicara ke toko asli. Mode ini mematikan semua scheduler (refresh
    # token memutar refresh_token → token di prod ikut mati; flash sale &
    # voucher otomatis akan dibuat dobel di toko asli) dan menolak semua
    # endpoint yang MENULIS ke marketplace. Membaca tetap boleh.
    APP_ENV: str = "production"

    # true = backend menerapkan migrasi SQL tertunda sendiri saat menyala,
    # sebelum melayani request (db/migrate.py). false = hanya memperingatkan
    # (log + Telegram) bila ada migrasi yang belum dijalankan.
    MIGRASI_OTOMATIS: bool = False

    # Pengiriman stok ke marketplace (services/stok_kirim.py) — saklar utama.
    # false = hanya pratinjau. Nyalakan HANYA setelah BigSeller dimatikan:
    # dua sistem yang sama-sama menulis stok saling menimpa.
    STOK_KIRIM_AKTIF: bool = False
    # Pengatur iklan produk Shopee (services/iklan_otomatis.py). false = simulasi:
    # rencana harian hanya dilaporkan ke Telegram. true = kampanye rugi dijeda.
    IKLAN_OTOMATIS_AKTIF: bool = False
    IKLAN_BUDGET_HARIAN_SHOPEE: float = 100_000
    # Undangan kreator TikTok harian (services/kreator_undangan.py). false = tidak
    # mengirim apa pun; rencana tetap terlihat di halaman Affiliate.
    AFILIASI_UNDANG_OTOMATIS: bool = False
    # Undangan kreator Shopee harian (services/shopee_undangan.kirim_harian; maks 1 kampanye/hari, kiriman
    # manual ikut dihitung). Dinyalakan atas keputusan pemilik 25 Nov 2026. false = berhenti.
    SHOPEE_UNDANG_OTOMATIS: bool = True
    SHOPEE_UNDANGAN_PER_HARI: int = 5
    AFILIASI_KONTAK_EMAIL: str = ""
    AFILIASI_KONTAK_WA: str = ""
    # true (dan STOK_KIRIM_AKTIF) = setelah tiap sinkron pesanan terjadwal,
    # tersedia Stok Gudang dicerminkan otomatis ke listing yang berbeda.
    STOK_CERMIN_OTOMATIS: bool = False
    # Setelah mutasi stok disimpan, kirim hanya SKU itu ke semua kanal. Opt-in terpisah; butuh STOK_KIRIM_AKTIF.
    STOK_KIRIM_SETELAH_MUTASI: bool = False
    # Webhook pesanan TikTok/Shopee memicu satu putaran sinkron + cermin (jeda minimum antar putaran). Butuh
    # STOK_KIRIM_AKTIF dan STOK_CERMIN_OTOMATIS; mati = stok tetap menunggu sinkron terjadwal.
    STOK_CERMIN_DARI_WEBHOOK: bool = False
    # Mode bayangan: tiap jam catat selisih hitungan gudang vs stok kanal (hanya membaca DB). Berhenti sendiri bila kirim stok menyala.
    STOK_BAYANGAN_AKTIF: bool = True
    STOK_WEBHOOK_JEDA_DETIK: int = 60
    # Webhook memicu sinkron pesanan SAJA (kirim stok tetap diatur saklarnya sendiri) supaya pesanan baru
    # muncul di dashboard tanpa menunggu jadwal 20 menit. Jeda lebih panjang menjaga biaya Neon.
    SINKRON_DARI_WEBHOOK: bool = True
    SINKRON_WEBHOOK_JEDA_DETIK: int = 900
    # Alarm Telegram pesanan baru terjual di bawah modal. Produk cuci gudang yang disengaja hanya
    # dikecualikan dari tingkat "rugi setelah fee"; di bawah HPP selalu dikabari.
    ALARM_RUGI_AKTIF: bool = True
    ALARM_RUGI_ABAIKAN: str = profil.ALARM_RUGI_ABAIKAN
    # Jeda sinkron pesanan otomatis, menit. 120 = perilaku lama (2 jam).
    # Saat cermin otomatis menyala, pendekkan (mis. 15): jeda ini adalah
    # jendela oversell — pesanan baru belum mengurangi stok kanal lain.
    # Sinkron pesanan otomatis. 20 menit, bukan 120.
    #
    # Diukur, bukan ditebak: satu siklus incremental selesai dalam ~1 DETIK
    # (riwayat sync 15 Okt, 3 pesanan ditarik). Jeda dua jam bukan menghemat
    # apa pun yang berarti — ia hanya membuat halaman Penjualan tertinggal
    # sampai dua jam dari kenyataan. Dan saat cermin stok dinyalakan nanti,
    # jeda ini menjadi jendela oversell, jadi memperpendeknya sekarang juga
    # mempersempit risiko itu di kemudian hari.
    SYNC_PESANAN_MENIT: int = 20
    PESANAN_MASUK_DETIK: int = 60

    # Sinkron stok PENUH (seluruh katalog tiap kanal). Jauh lebih jarang dari
    # pesanan karena marketplace tidak punya endpoint "stok apa yang berubah":
    # harus satu panggilan per produk (TikTok) / per item (Shopee), ~900
    # panggilan sekali jalan. Perubahan stok karena PENJUALAN tidak menunggu
    # ini — services/stok_terjual.py menyegarkan listing yang baru laku tiap
    # sinkron pesanan. Putaran penuh ini untuk perubahan di luar penjualan
    # (stok diubah manual di Seller Center, listing baru/dibekukan).
    JEDA_STOK_JAM: int = 6

    @property
    def is_staging(self) -> bool:
        return self.APP_ENV.strip().lower() == "staging"
    SENTRY_TRACES_SAMPLE_RATE: float = 0.0

    VAPID_PUBLIC_KEY: str = ""
    VAPID_PRIVATE_KEY: str = ""
    VAPID_SUBJECT: str = "mailto:admin@example.com"
    TELEGRAM_BOT_TOKEN: str = ""
    TELEGRAM_CHAT_ID: str = ""
    # Egress & disk Supabase (services/supabase_usage.py). Supabase → Account → Access Tokens,
    # Resource access: Project, Logs = Read only. Kosong = hanya ukuran database yang dipantau.
    SUPABASE_ACCESS_TOKEN: str = ""
    # Gambar katalog di Supabase Storage (services/gambar_storage.py): Project Settings > API Keys > Secret keys.
    # Kosong = gambar tetap disimpan di database.
    SUPABASE_SECRET_KEY: str = ""
    # Peringatan penting lewat email (services/warta.py, API Resend; SMTP diblokir Railway Hobby).
    # Tanpa domain terverifikasi Resend hanya mengirim ke email pemilik akun Resend = EMAIL_TUJUAN.
    RESEND_API_KEY: str = ""
    EMAIL_TUJUAN: str = ""
    EMAIL_PENGIRIM: str = profil.EMAIL_PENGIRIM
    # Persetujuan 1-tap lewat tombol Telegram. Webhook ditolak (503) selama secret kosong;
    # APPROVAL_AKTIF=false = usulan tidak dikirim & keputusan tidak dieksekusi.
    TELEGRAM_WEBHOOK_SECRET: str = ""
    TELEGRAM_APPROVAL_AKTIF: bool = False
    # Produk yang SENGAJA dijual di bawah impas (cuci gudang / potong rugi, keputusan pemilik):
    # tidak pernah diusulkan naik harga oleh asisten / usulan aksi. Dipisah koma, dicocokkan dengan nama/SKU.
    HARGA_RUGI_DISENGAJA: str = profil.HARGA_RUGI_DISENGAJA
    # Creators whose commission is NOT raised further (owner decision 26 Nov 2026), comma-separated usernames.
    KOMISI_KREATOR_TETAP: str = "kreator_satu"

    # LLM lewat OpenRouter (model & provider bisa diganti lewat env). Dipakai HANYA untuk meringkas
    # temuan yang sudah dihitung kode — angka uang tidak pernah dihitung/diputuskan LLM, dan
    # yang dikirim hanya data produk agregat (tanpa data pembeli). Kosong = ringkasan biasa.
    OPENROUTER_API_KEY: str = ""
    OPENROUTER_MODEL: str = "deepseek/deepseek-chat"
    # Pemantau harga Lazada vs TikTok harian (HANYA membaca & mengabari Telegram; tidak menulis ke toko).
    PANTAU_HARGA_AKTIF: bool = True
    RETUR_SYNC_AKTIF: bool = True
    PANTAU_HARGA_BATAS: float = 0.10
    # Tangga harga Lazada ("harga umpan"): mulai dari harga TikTok, naik tiap N unit terjual, turun bila
    # sepi. AKTIF=false (bawaan) = hanya menghitung & melaporkan "andai diterapkan"; tidak menulis ke toko.
    HARGA_TANGGA_AKTIF: bool = False
    HARGA_TANGGA_PRODUK: str = "aster,edelweis,seruni,audi"   # hanya produk dengan permintaan nyata (TikTok ≥15 unit/60 hari)
    HARGA_TANGGA_UNIT: int = 10          # unit terjual per anak tangga
    HARGA_TANGGA_NAIK_PCT: float = 5.0   # kenaikan per tangga (dari harga umpan)
    HARGA_TANGGA_MAKS: int = 3           # jumlah tangga maksimum
    HARGA_TANGGA_BATAS_TIKTOK_PCT: float = 15.0   # batas atas: harga TikTok + persen ini
    HARGA_TANGGA_TURUN_HARI: int = 7     # tanpa penjualan selama ini → turun satu tangga
    # Kunci produk yang sengaja berbeda (koma): Jasmin dijual di bawah impas (cuci gudang, keputusan
    # owner), Kenanga/Lavender sengaja di atas harga TikTok karena TikTok hampir menyentuh HPP.
    PANTAU_HARGA_ABAIKAN: str = profil.PANTAU_HARGA_ABAIKAN

    # Auto Flash Sale Shopee harian (opt-in). Kalau True, scheduler mendaftarkan
    # flash sale untuk BESOK setiap malam (mulai jam SHOPEE_FLASH_AUTO_HOUR WIB),
    # produk laris ber-stok, potong 5-10rb, alokasi separuh stok. 1 sesi/hari.
    SHOPEE_FLASH_AUTO: bool = False
    SHOPEE_FLASH_AUTO_TOPN: int = 15
    SHOPEE_FLASH_AUTO_HOUR: int = 20
    # Shopee menyediakan 3 slot/hari (00-12, 12-18, 18-00) yang sudah menutup
    # 24 jam, tapi sesekali dipecah lebih halus (pernah 5: 00-09, 09-12,
    # 12-18, 18-21, 21-00). Angka ini sengaja di atas itu supaya tidak ada
    # slot yang terpotong — nilai 4 dulu membuat lubang di 12:00-18:00.
    SHOPEE_FLASH_AUTO_SLOTS: int = 8

    # Guard margin flash sale — harga minimum = HPP / (1 - fee - margin).
    # Rate fee dari data aktual (clean_sales 2026-04+): TikTok 32.6%, Shopee 26.9%.
    # Tanpa ini, harga sedikit di atas HPP tetap RUGI setelah fee marketplace.
    FLASH_FEE_RATE_TIKTOK: float = 0.33
    FLASH_FEE_RATE_SHOPEE: float = 0.27
    FLASH_MIN_MARGIN: float = 0.10
    # Produk susah laku: kejar CAIRKAN MODAL, bukan margin. Cukup laba kecil.
    FLASH_LABA_MIN_LAMBAT: int = 15000  # 30-90 hari tak laku → laba min Rp15rb
    FLASH_LABA_MIN_MATI: int = 5000     # >90 hari tak laku → laba min Rp5rb
    FLASH_HARI_LAMBAT: int = 30
    FLASH_HARI_MATI: int = 90
    # Ambang PULIH: stok mati yang laku >= sekian pcs dlm 30 hari dianggap hidup
    # lagi → margin kembali penuh. Kalau penjualan berhenti, turun lagi sendiri.
    # Dikalibrasi ke volume nyata (Sep 2026 sepi: qty30 tertinggi cuma 10 pcs,
    # >=3 pcs = 27 SKU). Naikkan ke 5-10 kalau penjualan sudah pulih.
    FLASH_QTY_PULIH: int = 3
    # Voucher TOKO didanai seller → potong laba. Disisihkan di harga minimum agar
    # laba target tetap tercapai walau pembeli klaim voucher terbesar.
    FLASH_VOUCHER_BUFFER: int = 4000

    # Auto Flash Sale TikTok (opt-in). Tiap MALAM (>= TIKTOK_FLASH_AUTO_HOUR)
    # duplikat flash sale terakhir → jendela BESOK [START:00 .. END:59] WIB
    # (default 06:00-23:59). Didaftarkan malam sebelumnya supaya tampil sebagai
    # "akan datang" ke audiens.
    TIKTOK_FLASH_AUTO: bool = False
    TIKTOK_FLASH_START_HOUR: int = 6
    TIKTOK_FLASH_END_HOUR: int = 23
    TIKTOK_FLASH_AUTO_HOUR: int = 20
    # Batas jumlah PRODUK yang diikutkan. Dinaikkan dari 30 ke 200 pada 11 Okt
    # 2026 atas permintaan user: seluruh katalog ikut flash sale, bukan hanya
    # 30 terlaris. Angka ini kini praktis "semua" (katalog ~53 produk) dan
    # berfungsi sebagai pagar, bukan kuota.
    #
    # Aman dinaikkan karena penyaringan berlapis sudah berjalan: produk yang
    # sedang dipegang promo lain disaring di muka, produk tanpa data harga
    # dilewati, dan harga tidak pernah turun di bawah floor HPP per tier.
    TIKTOK_FLASH_TOPN: int = 200

    # Harga flash sale TIDAK perlu diisi di sini: otomasi membawa harga dari
    # flash sale terbaru yang diatur seller (`_harga_flash_terakhir`). Setelan
    # ini hanya untuk memaksa angka tertentu yang MENIMPA itu — kosongkan.
    #
    # Format: `Nama=harga` dipisah koma, mis.
    # `Aster=109900,Kana=150000`. Nama dicocokkan ke awalan seller_sku
    # (huruf besar-kecil diabaikan) sehingga mengenai seluruh variannya.
    #
    # TETAP dijepit ke floor HPP — harga manual tidak boleh menembus batas
    # modal, karena salah ketik satu nol berarti menjual rugi sepanjang sesi.
    FLASH_HARGA_MANUAL: str = ""

    # Auto Voucher toko Shopee (opt-in). Kalau True, scheduler pastikan selalu ada
    # voucher aktif — bikin voucher baru kalau tak ada yg ongoing/upcoming.
    # Boost = 5 produk naik ke atas pencarian, gratis, 4 jam sekali pakai.
    # 30 slot/hari yang sebelumnya tidak pernah dipakai sama sekali.
    SHOPEE_BOOST_AUTO: bool = False
    SHOPEE_VOUCHER_AUTO: bool = False
    SHOPEE_VOUCHER_DAYS: int = 30

settings = Settings()

# Tolak nilai placeholder lama agar instance yang masih pakai default tidak silent-pass.
_JWT_PLACEHOLDER = "ganti-ini-di-env-production-dengan-string-panjang-acak"
if settings.JWT_SECRET == _JWT_PLACEHOLDER or len(settings.JWT_SECRET) < 32:
    raise RuntimeError(
        "JWT_SECRET tidak aman: kosong / masih placeholder / kurang dari 32 karakter. "
        "Set di .env dengan string acak panjang (mis. `python -c \"import secrets;print(secrets.token_urlsafe(64))\"`)."
    )

settings.UPLOAD_DIR.mkdir(exist_ok=True)
settings.ASSETS_DIR.mkdir(exist_ok=True)