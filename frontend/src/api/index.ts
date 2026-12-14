import axios from 'axios'
import type {
  ProfitRow, ProfitSummary, PendingRow, SKURow, HPPRow,
  PipelineResult, ReturnRow, FakeAccountRow,
  RecurringExpenseRow, ExpenseLogRow, CodRiskSummary,
  CodRiskBuyer, CodRiskAddress, CodRiskOrder, BusinessAnalysis,
  PipelineRunListResponse, PipelineRunDetail, FakeOrderSummary,
  FakeOrderListResponse, PaginatedList, SKUFromSalesRow,
  PromoRow, PromoExpiringResponse, PromoProductsResponse, PromoProduct,
} from '@/types'
import type { AuthUser } from '@/store/authStore'

const API_BASE = import.meta.env.VITE_API_BASE ?? '/api'
export const api = axios.create({ baseURL: API_BASE })

api.interceptors.request.use(config => {
  try {
    const raw = localStorage.getItem('auth')
    if (raw) {
      const parsed = JSON.parse(raw)
      const token: string | null = parsed?.state?.token ?? null
      if (token) {
        config.headers = config.headers ?? {}
        config.headers['Authorization'] = `Bearer ${token}`
      }
    }
  } catch {}
  return config
})

// Response: kalau 401 (sesi berakhir), hapus auth dan redirect ke /login.
// Satu halaman bisa menembakkan banyak request sekaligus — hanya tangani 401 pertama,
// dan abaikan 401 dari /auth/login (itu password salah, bukan sesi berakhir).
let sesiBerakhirDitangani = false
api.interceptors.response.use(
  res => {
    if (res.config?.url?.includes('/auth/login')) sesiBerakhirDitangani = false
    return res
  },
  err => {
    const url: string = err?.config?.url ?? ''
    if (err?.response?.status === 401 && !url.includes('/auth/login') && !sesiBerakhirDitangani) {
      sesiBerakhirDitangani = true
      try {
        localStorage.removeItem('auth')
      } catch {}
      if (!window.location.pathname.startsWith('/login')) {
        window.location.href = '/login'
      }
    }
    return Promise.reject(err)
  },
)

export interface LoginResponse {
  access_token: string
  token_type: string
  expires_in: number
  user: AuthUser
}

export const login = (username: string, password: string) =>
  api.post<LoginResponse>('/auth/login', { username, password })

export const changePassword = (old_password: string, new_password: string) =>
  api.post('/auth/change-password', { old_password, new_password })

export const getUsers = () => api.get<AuthUser[]>('/users')
export const getMe = () => api.get<AuthUser>('/auth/me').then(r => r.data)

export const createUser = (data: {
  username: string; email?: string; password: string; role: string; akses?: string[]
}) => api.post<AuthUser>('/users', data)

export const updateUser = (id: number, data: {
  email?: string; role?: string; is_active?: boolean; akses?: string[]
}) => api.patch<AuthUser>(`/users/${id}`, data)

export const resetUserPassword = (id: number, new_password: string) =>
  api.post(`/users/${id}/reset-password`, { new_password })

export const deleteUser = (id: number) => api.delete(`/users/${id}`)

export type LevelIzin = 'tidak' | 'baca' | 'ubah'
export interface GrupIzin {
  kode: string
  label: string
  endpoint: number
  lihat: string
  ubah: string | null   // null = reports only, nobody can change anything here
  peran: Record<'superadmin' | 'staff' | 'viewer', LevelIzin>
}
export const getMatriksIzin = () =>
  api.get<{ grup: GrupIzin[] }>('/users/izin/matriks').then(r => r.data)
export const ubahIzinUser = (id: number, izin: Record<string, LevelIzin>) =>
  api.put<AuthUser>(`/users/${id}/izin`, { izin })

export interface AuditLog {
  id: number
  user_id: number | null
  username_snapshot: string | null
  action: string
  resource_type: string | null
  resource_id: string | null
  detail: Record<string, unknown> | null
  ip_address: string | null
  created_at: string
}
export const getAuditLogs = (params?: {
  page?: number; page_size?: number; action?: string; resource_type?: string; username?: string
}) => api.get<{ total: number; page: number; page_size: number; items: AuditLog[] }>('/audit-logs', { params })

export const uploadPesanan = (file: File, marketplace = 'tiktok') => {
  const fd = new FormData()
  fd.append('file', file)
  fd.append('marketplace', marketplace)
  return api.post('/upload/pesanan', fd)
}

export const uploadIncome = (file: File, marketplace = 'tiktok') => {
  const fd = new FormData()
  fd.append('file', file)
  fd.append('marketplace', marketplace)
  return api.post('/upload/income', fd)
}

export const uploadHPP = (file: File) => {
  const fd = new FormData()
  fd.append('file', file)
  return api.post('/master/hpp/upload', fd)
}

export const uploadSKU = (file: File) => {
  const fd = new FormData()
  fd.append('file', file)
  return api.post('/master/sku/upload', fd)
}

export const downloadTemplateHPP = () =>
  window.open(`${API_BASE}/upload/template/hpp`, '_blank')

export const downloadTemplateSKU = () =>
  window.open(`${API_BASE}/master/sku/template`, '_blank')

const downloadBlob = async (url: string, filename: string) => {
  const res = await api.get(url, { responseType: 'blob' })
  const href = URL.createObjectURL(res.data)
  const a = document.createElement('a')
  a.href = href
  a.download = filename
  a.click()
  URL.revokeObjectURL(href)
}

export const exportSKU = () => downloadBlob('/master/sku/export', 'master_sku_export.xlsx')
export const exportHPP = () => downloadBlob('/master/hpp/export', 'master_hpp_export.xlsx')

export const exportProfitReport = async (params: { bulan: string; marketplace?: string }) => {
  const qs = new URLSearchParams()
  qs.set('bulan', params.bulan)
  if (params.marketplace) qs.set('marketplace', params.marketplace)
  const fname = params.marketplace
    ? `profit_report_${params.bulan}_${params.marketplace}.xlsx`
    : `profit_report_${params.bulan}.xlsx`
  await downloadBlob(`/report/profit/export?${qs.toString()}`, fname)
}

export const runPipelineAsync = (
  pesanan_filepath: string,
  income_filepath: string,
  marketplace: string,
  periode: string,
) =>
  api.post('/pipeline/run-async', {
    pesanan_filepath,
    income_filepath,
    marketplace,
    periode,
  })

export const runReconcile = (
  incomeFilepath: string,
  marketplace: string,
): Promise<{
  data: {
    success: boolean
    steps: PipelineResult['steps']
    errors: string[]
    summary: Record<string, unknown>
  }
}> =>
  api.post('/pipeline/reconcile', {
    income_filepath: incomeFilepath,
    marketplace,
  })

export const recalculateProfit = (
  bulan?: string,
  marketplace?: string,
): Promise<{
  data: {
    success: boolean
    run_id: number
    job_id: string
    steps: PipelineResult['steps']
    errors: string[]
    summary: Record<string, unknown>
  }
}> =>
  api.post('/pipeline/recalculate-profit', {
    ...(bulan ? { bulan } : {}),
    ...(marketplace ? { marketplace } : {}),
  })

export const getProfitList = (
  bulan?: string,
  marketplace?: string,
  includeFake = false,
): Promise<{ data: ProfitRow[] }> =>
  api.get('/report/profit', {
    params: {
      ...(bulan ? { bulan } : {}),
      ...(marketplace ? { marketplace } : {}),
      include_fake: includeFake,
    },
  })

export const getProfitSummary = (
  bulan?: string,
  marketplace?: string,
  includeFake = false,
): Promise<{ data: ProfitSummary }> =>
  api.get('/report/profit/summary', {
    params: {
      ...(bulan ? { bulan } : {}),
      ...(marketplace ? { marketplace } : {}),
      include_fake: includeFake,
    },
  })

export const getPending = (
  bulan?: string,
  marketplace?: string,
): Promise<{ data: PendingRow[] }> =>
  api.get('/report/pending', {
    params: {
      ...(bulan ? { bulan } : {}),
      ...(marketplace ? { marketplace } : {}),
    },
  })

export const getReturns = (
  bulan?: string,
  marketplace?: string,
): Promise<{ data: ReturnRow[] }> =>
  api.get('/report/returns', {
    params: {
      ...(bulan ? { bulan } : {}),
      ...(marketplace ? { marketplace } : {}),
    },
  })

export interface PenjualanKanal {
  marketplace: string
  order: number
  item: number
  omzet: number
  sudah_lunas_order: number
  settlement_masuk: number
  order_batal: number
  nilai_batal: number
  pesanan_terakhir: string | null
  sync_terakhir: string | null
}

export interface PenjualanHariIniResp {
  tanggal: string
  hari: number
  total: { order: number; item: number; omzet: number; order_batal: number }
  per_marketplace: PenjualanKanal[]
  produk_teratas: { sku: string | null; produk: string | null; qty: number; omzet: number; marketplace: string[] }[]
  catatan?: string
}

export const getPenjualanHariIni = (hari = 1): Promise<{ data: PenjualanHariIniResp }> =>
  api.get('/report/penjualan-hari-ini', { params: { hari } })

export type SaringanStok = 'semua' | 'selisih' | 'habis' | 'satu_kanal' | 'rencana'

export interface StokListing {
  produk_id: string
  varian_id: string
  stok: number
  /** Total listing termasuk yang terkunci promo — angka yang ditulis saat stok dikirim. */
  stok_total: number
  terkunci: number
  aktif: boolean
  status: string | null
  dilihat: string | null
  /** TikTok saja: stok per gudang — alamat tulis update_inventory. */
  gudang?: { warehouse_id: string; quantity: number }[] | null
}

export interface StokKanal {
  /** TOTAL listing AKTIF, termasuk unit terkunci promo (satuan yang dibanding
   *  dengan saran & gudang); bila kanal tanpa listing aktif = stok nonaktifnya. */
  stok: number
  /** Bagian dari `stok` yang terkunci promo. */
  terkunci: number
  aktif: boolean
  listing: number
  /** Stok di listing nonaktif/diblokir yang ber-SKU sama (tidak dijumlah ke `stok`). */
  stok_nonaktif: number
  detail: StokListing[]
}

export interface StokSku {
  seller_sku: string
  kanal: Record<string, StokKanal>
  saran: number | null
  /** gudang = tersedia Stok Gudang; kanal = stok tertinggi antar kanal aktif (SKU belum dihitung). */
  sumber_saran: 'gudang' | 'kanal'
  gudang: { fisik: number; dipesan: number; tersedia: number } | null
  selisih: boolean
  habis_palsu: boolean
  satu_kanal: boolean
  rencana: number | null
}

export interface StokProduk {
  kunci: string
  nama: string | null
  sku: StokSku[]
  total: Record<string, number>
  n_selisih: number
  n_habis?: number
  n_rencana: number
}

export interface StokProdukResp {
  status?: string
  catatan?: string
  ringkasan: { produk: number; sku: number; selisih: number; habis: number; satu_kanal: number; rencana: number; gudang: number }
  kanal: string[]
  kanal_label: Record<string, string>
  total: number
  page: number
  per_page: number
  produk: StokProduk[]
}

export interface PratinjauRencanaResp {
  terapkan_aktif: boolean
  jumlah_rencana: number
  akan_dikirim: number
  ditolak: number
  basi: number
  panggilan_api: Record<string, number>
  prasyarat?: string[]
  kanal_label: Record<string, string>
  catatan: string
  rencana: {
    seller_sku: string
    stok_target: number
    diubah_oleh: string | null
    diubah_at: string | null
    berubah_sejak_rencana: Record<string, { saat_rencana: number; sekarang: number }>
    hilang: boolean
    perubahan: {
      kanal: string
      dari: number
      menjadi: number
      status: 'akan_dikirim' | 'tetap' | 'ditolak' | 'dilewati'
      alasan: string | null
      aktif: boolean
      listing: number
      listing_nonaktif: number
    }[]
  }[]
}

export const getStokProduk = (params: { q?: string; saring?: SaringanStok; page?: number }):
  Promise<{ data: StokProdukResp }> =>
  api.get('/report/sinkron-stok/produk', {
    params: Object.fromEntries(Object.entries(params).filter(([, v]) => v !== '' && v != null)),
  })

export const getPratinjauRencanaStok = (): Promise<{ data: PratinjauRencanaResp }> =>
  api.get('/report/sinkron-stok/rencana/pratinjau')

export const simpanRencanaStok = (items: { seller_sku: string; stok_target: number }[]) =>
  api.put('/report/sinkron-stok/rencana', { items })

export const hapusRencanaStok = (seller_skus?: string[]) =>
  api.delete('/report/sinkron-stok/rencana', { data: { seller_skus: seller_skus ?? null } })

export type SaringanGudang = 'semua' | 'belum_dihitung' | 'beda_kanal' | 'beda_tiktok' | 'minus'
export type JenisMutasi = 'opname' | 'masuk' | 'keluar'

export interface AngkaGudang {
  /** false = belum pernah dihitung (opname) — fisik & tersedia tidak diketahui. */
  dihitung: boolean
  fisik: number | null
  tersedia: number | null
  /** fisik < dipesan: ada pesanan yang tak bisa dipenuhi atau gerakan barang yang belum dicatat. */
  minus: boolean
  dipesan: number
  /** Pesanan terbuka > 30 hari — dianggap data basi, tidak dihitung dipesan. */
  basi: number
  opname?: number
  opname_at?: string
  opname_oleh?: string | null
  masuk?: number
  keluar?: number
  retur_masuk?: number
  terjual?: number
}

export interface SkuGudang {
  seller_sku: string
  gudang: AngkaGudang
  /** stok = total listing aktif termasuk `terkunci` promo. */
  kanal: Record<string, { stok: number; terkunci: number; aktif: boolean }>
  /** kanal aktif yang berbeda dari tersedia gudang: stok kanal − tersedia. */
  beda_kanal: Record<string, number>
}

export interface ProdukGudang {
  kunci: string
  nama: string | null
  sku: SkuGudang[]
  total: { fisik: number | null; tersedia: number | null; dipesan: number }
  n_belum: number
  n_beda: number
  foto?: number | null
  terjual_30h?: number
}

export interface StokGudangResp {
  kirim: { aktif: boolean; otomatis: boolean }
  ringkasan: {
    sku: number; dihitung: number; belum_dihitung: number; beda_kanal: number; beda_tiktok: number; minus: number
    fisik: number; dipesan: number; tersedia: number; basi: number; retur_menunggu: number
  }
  kanal: string[]
  kanal_label: Record<string, string>
  total: number
  page: number
  per_page: number
  produk: ProdukGudang[]
}

export interface KesiapanGudangResp {
  siap?: boolean
  periksa?: { kunci?: string; judul?: string; status?: 'ok' | 'peringatan' | 'blok'; nilai?: number | boolean; saran?: string | null }[]
  perubahan_menunggu?: number
  kirim_pertama_manual?: boolean
  saklar?: { STOK_KIRIM_AKTIF?: boolean; STOK_CERMIN_OTOMATIS?: boolean; SYNC_PESANAN_MENIT?: number }
}

export const getKesiapanGudang = (): Promise<{ data: KesiapanGudangResp }> =>
  api.get('/report/stok-gudang/kirim/kesiapan')

export interface PesananGudang {
  marketplace: string
  order_id: string
  qty: number
  status: string
  resi: string | null
  waktu: string | null
  keluar: string | null
}

export interface RincianGudangResp {
  seller_sku: string
  gudang: AngkaGudang
  riwayat: { id: number; jenis: JenisMutasi | 'retur_masuk'; qty: number; ref: string | null
             catatan: string | null; oleh: string | null; at: string | null }[]
  terjual: PesananGudang[]
  dipesan: PesananGudang[]
  retur_menunggu: PesananGudang[]
}

export interface StokAwalResp {
  kanal_label: Record<string, string>
  jumlah: number
  kanal_sama: number
  kanal_tersedia: string[]
  kanal_dipakai: string[] | null
  usul: { seller_sku: string; stok_kanal: Record<string, number>; dipesan: number
          fisik_awal: number; kanal_sama: boolean }[]
}

export interface ReturGudang {
  marketplace: string
  order_id: string
  resi: string | null
  status: string
  keluar: string | null
  batal: string | null
  sumber?: string
  resi_retur?: string | null
  items: { seller_sku: string; qty: number; nama: string | null }[]
}

export const getStokGudang = (params: { q?: string; saring?: SaringanGudang; page?: number }):
  Promise<{ data: StokGudangResp }> =>
  api.get('/report/stok-gudang/produk', {
    params: Object.fromEntries(Object.entries(params).filter(([, v]) => v !== '' && v != null)),
  })

export const getRincianGudang = (sku: string): Promise<{ data: RincianGudangResp }> =>
  api.get('/report/stok-gudang/rincian', { params: { sku } })

export const catatMutasiGudang = (jenis: JenisMutasi, items: { seller_sku: string; qty: number }[],
                                  catatan?: string) =>
  api.post('/report/stok-gudang/mutasi', { jenis, items, catatan: catatan || null })

export const getStokAwalGudang = (kanal?: string[]): Promise<{ data: StokAwalResp }> =>
  api.get('/report/stok-gudang/stok-awal/pratinjau',
          { params: kanal?.length ? { kanal: kanal.join(',') } : undefined })

/** seller_skus null = semua SKU yang diusulkan. `kanal` HARUS sama dengan pratinjau. */
export const terapkanStokAwalGudang = (seller_skus: string[] | null, kanal?: string[]) =>
  api.post('/report/stok-gudang/stok-awal',
           { seller_skus, kanal: kanal?.length ? kanal.join(',') : null })

export const getReturGudang = (): Promise<{ data: { retur: ReturGudang[] } }> =>
  api.get('/report/stok-gudang/retur')

export const terimaReturGudang = (body: {
  marketplace: string; order_id: string; items: { seller_sku: string; qty: number }[]; catatan?: string
}) => api.post('/report/stok-gudang/retur/terima', body)

export interface PerubahanKirim {
  seller_sku: string
  kanal: string
  marketplace: string
  shop_id: string
  produk_id: string
  varian_id: string
  dari: number
  menjadi: number
  gudang_id: string | null
}

export interface PratinjauKirimResp {
  aktif: boolean
  alasan_mati: string | null
  otomatis: boolean
  kanal_label: Record<string, string>
  perubahan: PerubahanKirim[]
  dilewati: { seller_sku: string; kanal: string; varian_id: string; dari: number; menjadi: number; alasan: string }[]
  ganda: { seller_sku: string; kanal: string; listing: number }[]
  belum_dihitung: number
  panggilan_api: Record<string, number>
  sidik: string
  /** Hanya untuk superadmin saat aktif: wajib dikirim balik ke POST /kirim. */
  konfirmasi: string | null
}

export interface HasilKirim {
  ok: number
  gagal: number
  hasil: (PerubahanKirim & { status: 'ok' | 'gagal'; pesan: string | null })[]
}

export interface LogKirim {
  id: number
  at: string | null
  sumber: 'manual' | 'otomatis'
  oleh: string | null
  seller_sku: string
  kanal: string
  dari: number | null
  menjadi: number
  status: 'ok' | 'gagal'
  pesan: string | null
}

/** skus kosong = semua SKU. Parameter diulang (sku=a&sku=b) sesuai FastAPI. */
export const getPratinjauKirim = (skus?: string[]): Promise<{ data: PratinjauKirimResp }> => {
  const qs = new URLSearchParams()
  for (const s of skus ?? []) qs.append('sku', s)
  const q = qs.toString()
  return api.get(`/report/stok-gudang/kirim/pratinjau${q ? `?${q}` : ''}`)
}

/** MENULIS KE MARKETPLACE — superadmin, hanya saat pengiriman dinyalakan. */
export const kirimStok = (konfirmasi: string): Promise<{ data: HasilKirim }> =>
  api.post('/report/stok-gudang/kirim', { konfirmasi })

export const getLogKirim = (limit = 50): Promise<{ data: { log: LogKirim[] } }> =>
  api.get('/report/stok-gudang/kirim/log', { params: { limit } })

export interface CakupanMarketplaceResp {
  kanal: Record<string, { status: string; baris?: number; varian_aktif?: number; per_status?: Record<string, number>; snapshot_terbaru?: string | null }>
  produk_terdeteksi: number
  produk_belum_lengkap: number
  celah: { produk: string | null; kunci: string; ada_di: string[]; belum_di: string[]; stok_tersedia: number }[]
  status_tak_dikenal?: string[]
  lazada_kandidat?: {
    data_tersedia: boolean; snapshot_lama: string[]
    items: { produk: string | null; kunci: string; sku_tiktok: string[]; id_tiktok: string[]; sku_lazada: string[]; status_lazada: string[]; id_lazada: string[]; indikasi: string; sumber_ambigu: boolean }[]
  }
}

export const getCakupanMarketplace = (): Promise<{ data: CakupanMarketplaceResp }> =>
  api.get('/report/cakupan-marketplace')

export type StatusPesanan =
  | 'belum_bayar' | 'diproses' | 'dikirim' | 'selesai' | 'retur' | 'dibatalkan' | 'lainnya'

export interface PesananItem {
  order_id: string
  marketplace: string
  shop_id: string | null
  toko: string | null
  waktu: string | null
  status: StatusPesanan
  status_asli: string | null
  settlement_status: string | null
  qty: number
  jumlah_produk: number
  produk: string | null
  sku: string | null
  net_sales: number
  resi: string | null
  kurir: string | null
  penerima: string | null
  kota: string | null
  pembayaran: string | null
  dikirim_at: string | null
  sampai_at: string | null
  /** Tenggat kirim (ship-by). Null untuk pesanan yang belum/ tidak punya. */
  batas_kirim?: string | null
  fake: boolean
  foto?: number | null
  resi_retur?: string | null
  pre_order?: boolean
  laba?: number | null
  laba_dasar?: 'settlement' | 'estimasi' | 'retur' | null
}

export interface PesananResp {
  opsi?: { kurir: string[] }
  per_tahap?: { belum_diatur: number; menunggu_pickup: number }
  per_batal?: { gagal_kirim: number; telat_bayar: number; penjual?: number; pembeli: number; lainnya: number }
  total: number
  page: number
  page_size: number
  per_status: Record<StatusPesanan, number>
  nilai_per_status?: Record<StatusPesanan, number>
  qty_per_status?: Record<StatusPesanan, number>
  ringkas?: {
    order_aktif: number
    nilai_aktif: number
    qty_aktif: number
    order_batal: number
    nilai_batal: number
  }
  tertunda_luar_rentang?: {
    per_status: Partial<Record<StatusPesanan, number>>
    total: number
    paling_lama: string | null
  }
  items: PesananItem[]
}

export const getPesanan = (params: {
  marketplace?: string
  status?: string
  q?: string
  dari?: string
  sampai?: string
  kurir?: string
  pembayaran?: string
  tahap?: string
  batal?: string
  jenis?: string
  page?: number
}): Promise<{ data: PesananResp }> =>
  api.get('/report/pesanan', {
    // Kosongkan param bernilai '' supaya backend tidak memfilter.
    params: Object.fromEntries(Object.entries(params).filter(([, v]) => v !== '' && v != null)),
  })

export type MarketplaceResi = 'tiktok' | 'shopee' | 'lazada'

export interface ResiItem {
  marketplace: MarketplaceResi
  order_id: string
  package_id: string | null
  cetak?: { jumlah: number; terakhir_at: string | null; oleh: string | null } | null
  shop_id?: string
  toko?: string
  penerima: string | null
  kota: string | null
  kurir: string | null
  resi: string | null
  batas_kirim?: number | null
}

export interface ResiSiapCetakResp {
  status?: string
  siap_cetak: number
  belum_diatur: number
  sudah_dijemput: number
  sudah_dijemput_terpotong?: boolean
  sudah_dicetak?: number
  per_marketplace?: Record<MarketplaceResi, { siap_cetak: number; belum_diatur: number }>
  daftar: ResiItem[]
  daftar_belum_diatur?: ResiItem[]
  jumlah_toko?: number
  toko_gagal?: { shop_id: string; toko: string; galat: string }[]
  catatan?: string
}

export const getResiSiapCetak = (hari = 14): Promise<{ data: ResiSiapCetakResp }> =>
  api.get('/api/resi/siap-cetak', { params: { hari } })

export type PaketResi = { marketplace: MarketplaceResi; package_id: string; shop_id?: string; order_id?: string }

export const cetakResi = (paket: PaketResi[]): Promise<{ data: Blob }> =>
  api.post('/api/resi/cetak', { paket }, { responseType: 'blob', timeout: 180_000 })

export const batalCetakResi = (marketplace: MarketplaceResi, package_id: string) =>
  api.post('/api/resi/cetak/batal', { marketplace, package_id })

export interface ReturBukti {
  fraud?: boolean
  return_sn: string
  order_id: string
  marketplace: string
  status: string | null
  alasan_kode: string | null
  alasan_label: string | null
  tanda: string[]
  jumlah_tanda: number
  alasan_tulisan: string | null
  refund_amount: number
  kerugian_tercatat: number | null
  buyer_username: string | null
  produk: string | null
  foto_pembeli: string[]
  video_pembeli: string[]
  foto_produk_asli: string[]
  barang_sudah_sampai: boolean
  diterima_oleh: string | null
  kota: string | null
  riwayat: { event: string | null; role: string | null; keterangan: string | null; alasan: string | null; waktu: number | null }[]
  delivered_time: string | null
  status_sanggahan: string | null
  tenggat_sanggah: string | null
  sisa_hari_sanggah: number | null
  create_time: string | null
}

export interface ReturBuktiResp {
  total: number
  tanpa_foto_bukti?: number
  sudah_sampai_lalu_diretur?: number
  masih_bisa_disanggah?: number
  ditandai_fraud?: number
  bertanda_2_plus?: number
  bertanda_3_plus?: number
  per_marketplace?: Record<string, number>
  pembeli_berulang?: { pembeli: string; kasus: number; barang_sampai: number; klaim_barang: number; fraud?: number; rugi: number; kota: string | null; marketplace: string[]; terakhir: string | null }[]
  alamat_teratas?: { alamat_key: string; kasus: number; akun_berbeda: number; rugi: number; kota: string | null; marketplace: string[]; terakhir: string | null }[]
  retur: ReturBukti[]
  catatan?: string
}

export type MasalahListing = { bagian: string | null; kode: string | null; cara: string | null; saran: string[] }
export type ProdukOptimasi = { product_id: string; nama: string | null; stok: number; terjual_30h: number; masalah: MasalahListing[] | null }
export type OptimasiListing = { status: string; diperiksa_pada?: number; produk: ProdukOptimasi[]; galat?: string[]; perlu_perbaikan?: number; tanpa_data?: number }
export type KanalAsal = { hari: number; kanal: Record<string, { pesanan: number; pcs: number; omzet: number }> }
export const getKanalAsal = (hari = 30) => api.get<KanalAsal>('/report/kanal-asal', { params: { hari } }).then(r => r.data)
export const getOptimasiListing = (segar = false) =>
  api.get<OptimasiListing>('/report/optimasi-listing', { params: { segar } }).then(r => r.data)

export type UsulanAsisten = {
  marketplace: string; jenis: string; seller_sku: string; nama: string | null; ringkasan: string; sidik: string
  model: { seller_sku: string; dari: number; ke: number; hpp: number }[]
}
export type JawabanAsisten = { jawaban: string | null; topik: string[]; fakta?: unknown; pesan?: string; usulan?: UsulanAsisten[] | null }
export type HasilSetujui = { status: string; pesan?: string; usulan_id?: number; hasil?: Record<string, unknown> }
export const setujuiUsulanAsisten = (u: UsulanAsisten) =>
  api.post<HasilSetujui>('/asisten/setujui', { marketplace: u.marketplace, seller_sku: u.seller_sku, sidik: u.sidik }).then(r => r.data)
export const tanyaAsisten = (pertanyaan: string) =>
  api.post<JawabanAsisten>('/asisten/tanya', { pertanyaan }).then(r => r.data)

export type BarisTemplateCampaign = { sku: string; hpp: number | null; batas_tiktok: number | null; harga_normal: number | null; harga: number | null; status: string; laba: number | null; harga_semua: number | null; status_semua: string; laba_semua: number | null; alasan: string; laku_30h: number | null; laku_sku?: number | null; potongan_pct: number }
export type FeeTemplateCampaign = { baru: number | null; lama: number | null; dipakai: number; afiliasi: number; potongan: number }
export type HasilTemplateCampaign = { baris: BarisTemplateCampaign[]; fee: FeeTemplateCampaign; file_b64: string; file_semua_b64: string }
export type ItemCampaignTercatat = { seller_sku: string; harga_normal: number | null; harga_promo: number; hpp: number | null }
export const simpanCampaignTemplate = (b: { nama: string; tipe: 'campaign' | 'flash_sale'; mulai_at: string; berakhir_at: string; komisi_pct: number; items: ItemCampaignTercatat[] }) =>
  api.post<{ id: number; nama: string; sku: number }>('/promotions/dari-template', b).then(r => r.data)
export const isiTemplateCampaign = (file: File, naik = 10000, tanpa_naik = 'Aster,Begonia', afiliasi_pct = 12.5,
  jenis: 'voucher' | 'flash' = 'voucher', kecualikan = '', ketat = false) => {
  const fd = new FormData()
  fd.append('file', file)
  return api.post<HasilTemplateCampaign>('/report/campaign-isi-template', fd,
    { params: { naik, tanpa_naik, afiliasi_pct, jenis, kecualikan, ketat }, headers: { 'Content-Type': 'multipart/form-data' } }).then(r => r.data)
}

export type PilihanRetur = { status: string | null; bisa: boolean; tenggat: number | null; alasan: { kode: string; teks: string; wajib_foto?: boolean }[]; perlu_email: boolean; galat_alasan?: string | null }
export const getPilihanRetur = (marketplace: string, return_sn: string) =>
  api.get<PilihanRetur>('/report/retur-aksi/pilihan', { params: { marketplace, return_sn } }).then(r => r.data)
export type FotoBukti = { url?: string | null; image_id?: string; mime_type?: string; width?: number; height?: number }
export const unggahBuktiRetur = (return_sn: string, file: File, marketplace = 'tiktok') => {
  const fd = new FormData()
  fd.append('return_sn', return_sn)
  fd.append('marketplace', marketplace)
  fd.append('file', file)
  return api.post<FotoBukti>('/report/retur-aksi/unggah-bukti', fd, { headers: { 'Content-Type': 'multipart/form-data' } }).then(r => r.data)
}
export const jalankanAksiRetur = (b: { marketplace: string; return_sn: string; setuju: boolean; alasan?: string; catatan?: string; email?: string; gambar?: FotoBukti[] }) =>
  api.post<{ status: string | null }>('/report/retur-aksi/jalankan', b).then(r => r.data)

export type AffiliateShopee = {
  terhubung: boolean; pesan?: string; data_sampai?: string | null; galat?: Record<string, string>
  kinerja?: { penjualan: number | null; pesanan: number | null; terjual: number | null; klik: number | null; komisi: number | null; roi: number | null; pembeli: number | null; pembeli_baru: number | null; rentang: string | null }
  kreator?: KreatorShopee[]
  produk?: { item_id: number; nama: string | null; komisi_pct: number | null; status: string | null; campaign_id: number | null }[]
}
export const getAffiliateShopee = () => api.get<AffiliateShopee>('/api/shopee/write/ams/ringkasan').then(r => r.data)

export const tandaiReturFraud = (marketplace: string, return_sn: string, fraud: boolean) =>
  api.post('/report/retur-bukti/fraud', { marketplace, return_sn, fraud })

export const getReturBukti = (params?: {
  hanya_sudah_sampai?: boolean
  hanya_perlu_sanggah?: boolean
  min_tanda?: number
  marketplace?: string
  order_id?: string
}): Promise<{ data: ReturBuktiResp }> =>
  api.get('/report/retur-bukti', { params })

export const syncReturShopee = (hari = 90): Promise<{ data: unknown }> =>
  api.post('/api/shopee/write/retur/sync', null, { params: { hari } })

export const syncReturLazada = (hari = 180): Promise<{ data: unknown }> =>
  api.post('/api/lazada/retur/sync', null, { params: { hari } })
export const syncReturTiktok = (hari = 180): Promise<{ data: unknown }> =>
  api.post('/api/tiktok/retur/sync', null, { params: { hari } })

export interface ReturSetelahSampai {
  ringkas: { kasus: number; kerugian_total: number; alamat_berulang: number }
  sebaran_jam: {
    kasus_jam_00_03: number
    kasus_total: number
    persen_kasus: number
    semua_order_jam_00_03: number
    semua_order_total: number
    persen_baseline: number
    pengayaan_kali: number | null
  }
  alamat_berulang: { address_key: string; kasus: number; rugi: number; kota: string | null; akun: number }[]
  kasus: {
    order_id: string
    bulan: string
    marketplace: string
    produk: string | null
    kerugian_total: number
    buyer_username: string | null
    kota: string | null
    jam_pesan_wib: number | null
    delivered_time: string | null
    alamat_dipakai_order: number
    alamat_dipakai_akun_berbeda: number
  }[]
}

export const getReturSetelahSampai = (
  bulan?: string,
): Promise<{ data: ReturSetelahSampai }> =>
  api.get('/report/retur-setelah-sampai', { params: bulan ? { bulan } : {} })

export interface ActionItemDetail {
  seller_sku: string
  product_name: string | null
  qty?: number
  stock?: number
  velocity?: number
  marketplace?: string | null
  catatan?: string | null
}
export interface ActionItem {
  id: string
  severity: 'high' | 'medium' | 'low'
  icon: string
  title: string
  subtitle: string
  action: string
  link: string
  details?: ActionItemDetail[]
}

export interface ActionItemsResponse {
  total: number
  high_count: number
  items: ActionItem[]
  checked_at: string
}

export const getActionItems = (): Promise<{ data: ActionItemsResponse }> =>
  api.get('/report/action-items')

export interface PriceUpdateSuggestion {
  kind: 'price_update'
  changes: Array<{ seller_sku: string; new_price: number }>
}

export interface PromoCreateSuggestion {
  kind: 'promo_create'
  discount_pct: number
  duration_days: number
  nama_prefix: string
}

export interface ActionProposal {
  id: string
  marketplace?: 'tiktok' | 'shopee' | 'lazada'
  severity: 'high' | 'medium' | 'low'
  type: 'price_increase' | 'price_decrease' | 'promo_create'
  title: string
  rationale: string
  target_skus: string[]
  suggested_action: PriceUpdateSuggestion | PromoCreateSuggestion
  preview_table: Array<Record<string, unknown>>
}

export interface ActionProposalsResponse {
  bulan: string
  total: number
  proposals: ActionProposal[]
}

export const getActionProposals = () =>
  api.get<ActionProposalsResponse>('/report/action-proposals')

export interface PriceOutlier {
  order_id: string
  order_item_key: string
  seller_sku: string
  product_name: string | null
  marketplace: string
  buyer_username: string | null
  quantity: number
  unit_price: number
  median_price: number
  ratio: number
  paid_time: string | null
  severity: 'high' | 'medium'
}

export interface BuyerBurst {
  buyer_username: string
  order_count: number
  first_paid: string
  last_paid: string
  duration_hours: number
  severity: 'high' | 'medium'
}

export interface NegativeSale {
  order_id: string
  order_item_key: string
  seller_sku: string
  product_name: string | null
  marketplace: string
  quantity: number
  net_sales: number
  paid_time: string | null
  severity: 'high'
}

export interface AnomaliesResponse {
  window_start: string
  total: number
  price_outliers: PriceOutlier[]
  buyer_bursts: BuyerBurst[]
  negative_sales: NegativeSale[]
}

export const getAnomalies = (bulan?: string) =>
  api.get<AnomaliesResponse>('/report/anomalies', { params: bulan ? { bulan } : {} })

export type PromoLiftVerdict = 'effective' | 'no_impact' | 'harmful' | 'cannibalize' | 'mixed' | 'no_baseline'
export type PromoEffectivenessStatus = 'upcoming' | 'running' | 'ended' | 'inactive'

export interface PromoEffectivenessItem {
  promo_id: number
  nama: string
  tipe: string
  source: string
  marketplace: string | null
  mulai_at: string
  berakhir_at: string
  status: PromoEffectivenessStatus
  target_skus_count: number
  note?: string
  lift?: {
    qty_lift_pct: number | null
    sales_lift_pct: number | null
    laba_lift_pct: number | null
    net_incremental_sales: number
    verdict: PromoLiftVerdict
  } | null
  baseline?: {
    qty: number; sales: number; laba: number
    skus_active: number; window_days: number
    qty_per_day: number; sales_per_day: number
  }
  during?: {
    qty: number; sales: number; laba: number
    skus_active: number; window_days: number
    qty_per_day: number; sales_per_day: number
  }
}

export interface PromoEffectivenessResponse {
  items: PromoEffectivenessItem[]
  total: number
}

export const getPromoEffectiveness = (params?: { limit?: number; promo_id?: number }) =>
  api.get<PromoEffectivenessResponse>('/report/promo-effectiveness', { params })

/** stockout = stok efektif 0 · timpang = barang ada tapi ≥1 kanal aktif kosong ·
 *  low = < 5 · mismatched = ada kanal beda > 2 dari stok efektif. */
export type InventoryStatusBand = 'stockout' | 'timpang' | 'low' | 'mismatched' | 'healthy'
export type InventoryRemark = 'restock_urgent' | 'restock' | 'pre_order' | 'sehat' | 'overstock' | 'cairkan' | 'habis'

export interface InventoryStatusItem {
  seller_sku: string
  product_name: string | null
  /** Total listing aktif per marketplace (termasuk terkunci promo); null = tidak dipajang aktif. */
  tiktok_stock: number | null
  shopee_stock: number | null
  lazada_stock: number | null
  /** Stok efektif: tersedia Stok Gudang bila sudah dihitung, selain itu kanal aktif terbanyak. */
  stok: number
  sumber_stok: 'gudang' | 'kanal'
  gudang: { fisik: number; dipesan: number; tersedia: number } | null
  /** Unit terkunci promo di kanal aktif (bagian dari stok kanal). */
  terkunci: number
  kanal_kosong: string[]
  diff: number | null
  status: InventoryStatusBand
  qty_mo: number
  cover_hari: number | null
  remark: InventoryRemark
  remark_text: string
  tt_fetched: string | null
  sh_fetched: string | null
  lz_fetched: string | null
}

export interface InventoryProductGroup {
  produk: string
  product_name: string | null
  tiktok_stock: number | null
  shopee_stock: number | null
  lazada_stock: number | null
  stok: number
  qty_mo: number
  cover_hari: number | null
  sku_count: number
  perlu_restock: number
  timpang: number
  remark: InventoryRemark
  remark_text: string
  skus: InventoryStatusItem[]
}

export interface InventoryStatusResponse {
  total: number
  items: InventoryStatusItem[] | InventoryProductGroup[]
  group_by?: string
  limit: number
  offset: number
  counts_by_status: Record<string, number>
  counts_remark: Record<string, number>
  meta: {
    tiktok_last_fetched: string | null
    shopee_last_fetched: string | null
    lazada_last_fetched: string | null
    shopee_synced: boolean
    gudang_dihitung: number
    segar_terjual_menit?: number
    segar_penuh_jam?: number
  }
}

export const getInventoryStatus = (params?: {
  q?: string
  filter_status?: string
  filter_remark?: string
  group_by?: 'sku' | 'product'
  limit?: number
  offset?: number
}) =>
  api.get<InventoryStatusResponse>('/report/inventory-status', { params: params ?? {} })

export const triggerShopeeInventorySync = () =>
  api.post('/api/shopee/inventory/sync')

export const triggerLazadaInventorySync = () =>
  api.post('/api/lazada/inventory/sync')

export interface SKUAliasCandidate {
  canonical_sku: string
  nama_produk: string
  variasi: string
  confidence: number
}

export interface SKUAliasSuggestion {
  alias_sku: string
  marketplace: string
  product_name: string
  variation: string
  qty_sold: number
  asal?: 'penjualan' | 'listing' | 'keduanya'
  pasti?: string | null
  /** pasti | kandidat (pilih manual) | belum_terdaftar (varian belum ada di Master SKU — bukan alias). */
  kelompok?: 'pasti' | 'kandidat' | 'belum_terdaftar'
  candidates: SKUAliasCandidate[]
}

export interface SKUAliasSuggestionsResponse {
  unmatched_count: number
  dari_listing?: number
  per_kelompok?: { pasti: number; kandidat: number; belum_terdaftar: number }
  suggestions: SKUAliasSuggestion[]
}

export interface SKUAliasRow {
  id: number
  alias_sku: string
  canonical_sku: string
  marketplace: string
  source: string
  confidence: number | null
  created_at: string | null
  created_by: string | null
}

export const getSKUAliasSuggestions = (params?: { marketplace?: string; min_confidence?: number }) =>
  api.get<SKUAliasSuggestionsResponse>('/master/sku-alias/suggestions', { params: params ?? {} })

export const terapkanAliasPasti = (marketplace: string, cek_saja = false) =>
  api.post<{ jumlah: number; disimpan: number; pasangan: { alias_sku: string; canonical_sku: string }[] }>(
    '/master/sku-alias/terapkan-pasti', { marketplace, cek_saja })

export const listSKUAliases = (marketplace?: string) =>
  api.get<SKUAliasRow[]>('/master/sku-alias', { params: marketplace ? { marketplace } : {} })

export const createSKUAlias = (body: {
  alias_sku: string
  canonical_sku: string
  marketplace: string
  confidence?: number
  source?: string
}) => api.post('/master/sku-alias', body)

export const deleteSKUAlias = (id: number) =>
  api.delete(`/master/sku-alias/${id}`)

export interface ForecastHistoryPoint {
  bulan: string
  label: string
  month_index: number
  net_sales: number
  laba_bersih: number
  qty: number
  orders: number
}

export interface ForecastPrediction {
  bulan: string
  label: string
  net_sales: { mid: number; low: number; high: number }
  laba_bersih: { mid: number; low: number; high: number }
  confidence: 'high' | 'medium' | 'low'
  r_squared: number
  degenerate?: boolean
  caveat?: string | null
  galat_pct?: number | null
  margin_pct?: number
  nyata_sejauh_ini?: number
  model?: { nama: string; bobot: number; galat_pct: number }[]
}

export interface ProfitForecastResponse {
  history: ForecastHistoryPoint[]
  forecast: ForecastPrediction | null
  trend: { direction: 'up' | 'down' | 'flat'; strength_pct: number } | null
  message?: string
}

export const getProfitForecast = (): Promise<{ data: ProfitForecastResponse }> =>
  api.get('/report/profit-forecast')

export interface ProfitComparisonResponse {
  bulan: string
  prev_bulan: string
  banding_sampai: string | null   // bulan berjalan: bulan lalu hanya s.d. tanggal ini
  current: {
    net_sales: number
    hpp: number
    fees: number
    laba_bersih: number
    qty: number
    orders: number
    margin_pct: number
  }
  previous: {
    net_sales: number
    hpp: number
    fees: number
    laba_bersih: number
    qty: number
    orders: number
    margin_pct: number
  }
  delta_pct: {
    omzet:       number | null
    net_sales:   number | null
    hpp:         number | null
    fees:        number | null
    laba_bersih: number | null
    qty:         number | null
    orders:      number | null
    margin_pct:  number | null
  }
}

export const getProfitComparison = (params: { bulan?: string; marketplace?: string }) =>
  api.get<ProfitComparisonResponse>('/report/profit/comparison', { params })

export interface ShopSyncInfo {
  marketplace: string
  shop_id: string
  last_sync_at: string | null
  last_sync_status: 'success' | 'error' | 'running' | null
  last_error?: string | null
  last_periode: string | null
  minutes_ago: number | null
}

export interface SyncOverviewResponse {
  shops: (ShopSyncInfo & { sedang_sync_periode?: string | null })[]
  oldest_sync_at: string | null
  minutes_since_oldest: number | null
  /** SYNC_PESANAN_MENIT di backend — jeda sinkron pesanan otomatis. */
  interval_menit?: number
}

export const getSyncOverview = () =>
  api.get<SyncOverviewResponse>('/report/sync-overview')

export interface PricePreviewItem {
  seller_sku: string
  tiktok_sku_id: string | null
  tiktok_product_id: string | null
  current_price: number | null
  new_price: number
  delta_pct: number | null
  hpp: number | null
  issues: string[]
}

export interface PricePreviewResponse {
  action: string
  items: PricePreviewItem[]
  confirmation_token: string
  valid_until_seconds: number
  warnings: string[]
  errors: string[]
  ready_to_execute: boolean
}

export interface PriceExecuteResult {
  action: string
  executed_at: string
  results: Array<{
    tiktok_product_id: string
    skus: Array<{ seller_sku: string; tiktok_sku_id: string; new_price: number; current_price: number | null }>
    status: 'ok' | 'error'
    tiktok_response: Record<string, unknown>
    error: string | null
  }>
}

export const previewPriceUpdate = (shop_id: string, changes: Array<{ seller_sku: string; new_price: number }>) =>
  api.post<PricePreviewResponse>('/api/tiktok/write/price/preview', { shop_id, changes })

export const executePriceUpdate = (shop_id: string, confirmation_token: string) =>
  api.post<PriceExecuteResult>('/api/tiktok/write/price/execute', { shop_id, confirmation_token })

export type MpTulis = 'tiktok' | 'shopee' | 'lazada'
export async function previewHargaMp(mp: MpTulis, shop_id: string, changes: Array<{ seller_sku: string; new_price: number }>) {
  if (mp === 'tiktok') return (await previewPriceUpdate(shop_id, changes)).data
  const r = await api.post<PricePreviewResponse>(`/api/${mp}/write/price/preview`, {
    shop_id, changes: changes.map((c) => ({ seller_sku: c.seller_sku, price: c.new_price })),
  })
  return r.data
}
export async function executeHargaMp(mp: MpTulis, shop_id: string, confirmation_token: string): Promise<{ ok: number; gagal: number }> {
  if (mp === 'tiktok') {
    const d = (await executePriceUpdate(shop_id, confirmation_token)).data
    return { ok: d.results.filter((r) => r.status === 'ok').length, gagal: d.results.filter((r) => r.status === 'error').length }
  }
  const d = (await api.post<{ status: string; updated?: number; errors?: string[]; error?: string }>(
    `/api/${mp}/write/price/execute`, { shop_id, confirmation_token })).data
  if (d.status === 'error' && !d.updated) throw new Error(d.error || d.errors?.[0] || 'Gagal mengubah harga')
  return { ok: d.updated ?? 0, gagal: d.errors?.length ?? 0 }
}

export interface PromoPriceUpdateItem {
  seller_sku: string
  tiktok_sku_id: string | null
  tiktok_product_id: string | null
  current_price: number | null
  new_price: number
  hpp: number | null
  issues: string[]
}
export interface PromoPriceUpdatePreviewResponse {
  action: string
  items: PromoPriceUpdateItem[]
  confirmation_token: string
  valid_until_seconds: number
  warnings: string[]
  errors: string[]
  meta: { activity_id: string; promo_nama: string | null; total: number; valid: number } | null
  ready_to_execute: boolean
}
export const previewPromoPriceUpdate = (
  shop_id: string, activity_id: string,
  changes: Array<{ seller_sku: string; new_price: number }>,
) => api.post<PromoPriceUpdatePreviewResponse>(
  '/api/tiktok/write/promo/update-price/preview', { shop_id, activity_id, changes })

export const executePromoPriceUpdate = (shop_id: string, confirmation_token: string) =>
  api.post('/api/tiktok/write/promo/update-price/execute', { shop_id, confirmation_token })

export interface PromoPreviewItem {
  seller_sku: string
  tiktok_sku_id: string | null
  tiktok_product_id: string | null
  product_name: string | null
  current_price: number | null
  discounted_price: number | null
  issues: string[]
}

export interface PromoPreviewResponse {
  action: string
  items: PromoPreviewItem[]
  confirmation_token: string
  valid_until_seconds: number
  warnings: string[]
  errors: string[]
  meta: {
    nama: string
    discount_pct: number
    begin_time: number
    end_time: number
    duration_hours: number
    total_skus: number
    valid_skus: number
  }
  ready_to_execute: boolean
}

export interface PromoExecuteResult {
  action: string
  executed_at: string
  status: 'ok' | 'error'
  activity_id: string | null
  tiktok_response: Record<string, unknown>
  error: string | null
}

export const previewPromoCreate = (body: {
  shop_id: string
  nama: string
  seller_skus: string[]
  discount_pct: number
  begin_time: number
  end_time: number
  whole_product?: boolean
}) => api.post<PromoPreviewResponse>('/api/tiktok/write/promo/preview', body)

export const executePromoCreate = (shop_id: string, confirmation_token: string) =>
  api.post<PromoExecuteResult>('/api/tiktok/write/promo/execute', { shop_id, confirmation_token })

export const previewPromoCreateShopee = (body: Parameters<typeof previewPromoCreate>[0]) =>
  api.post<PromoPreviewResponse>('/api/shopee/write/promo/preview', body)
export const executePromoCreateShopee = (shop_id: string, confirmation_token: string) =>
  api.post<PromoExecuteResult>('/api/shopee/write/promo/execute', { shop_id, confirmation_token })

export const expandPromoSkus = (seller_skus: string[]) =>
  api.post<{ seller_skus: string[]; items: Array<{ seller_sku: string; nama_produk: string | null }>; count: number }>(
    '/api/tiktok/write/promo/expand', { seller_skus },
  )

export const getFakeOrderSummary = (
  bulan?: string,
  marketplace?: string,
): Promise<{ data: FakeOrderSummary }> =>
  api.get('/report/fake-orders/summary', {
    params: {
      ...(bulan ? { bulan } : {}),
      ...(marketplace ? { marketplace } : {}),
    },
  })

export const getFakeOrders = (params?: {
  bulan?: string
  marketplace?: string
  q?: string
  limit?: number
  offset?: number
}): Promise<{ data: FakeOrderListResponse }> =>
  api.get('/report/fake-orders', {
    params: {
      ...(params?.bulan ? { bulan: params.bulan } : {}),
      ...(params?.marketplace ? { marketplace: params.marketplace } : {}),
      ...(params?.q ? { q: params.q } : {}),
      limit: params?.limit ?? 50,
      offset: params?.offset ?? 0,
    },
  })

export const getSKUList = (params?: {
  limit?: number
  offset?: number
  q?: string
}): Promise<{ data: PaginatedList<SKURow> }> =>
  api.get('/master/sku', {
    params: {
      limit: params?.limit ?? 500,
      offset: params?.offset ?? 0,
      ...(params?.q ? { q: params.q } : {}),
    },
  })

export const upsertSKU = (body: Partial<SKURow>) =>
  api.post('/master/sku', body)

export const editSKU = (
  oldSku: string,
  body: {
    new_seller_sku: string
    nama_produk: string
    variasi?: string | null
    kategori?: string | null
    marketplace?: string | null
  },
) => api.put(`/master/sku/${encodeURIComponent(oldSku)}`, body)

export const deleteSKU = (seller_sku: string) =>
  api.delete(`/master/sku/${encodeURIComponent(seller_sku)}`)

export const getSKUFromSales = (params?: {
  q?: string
  marketplace?: string
  limit?: number
}): Promise<{ data: { items: SKUFromSalesRow[]; total: number } }> =>
  api.get('/master/sku/from-sales', {
    params: {
      ...(params?.q ? { q: params.q } : {}),
      ...(params?.marketplace ? { marketplace: params.marketplace } : {}),
      limit: params?.limit ?? 30,
    },
  })

export const getHPPList = (params?: {
  limit?: number
  offset?: number
  q?: string
}): Promise<{ data: PaginatedList<HPPRow> }> =>
  api.get('/master/hpp', {
    params: {
      limit: params?.limit ?? 500,
      offset: params?.offset ?? 0,
      ...(params?.q ? { q: params.q } : {}),
    },
  })

export const upsertHPP = (body: Partial<HPPRow> & { hpp: number }) =>
  api.post('/master/hpp', body)

export const deleteHPP = (
  seller_sku: string,
  berlaku_dari: string,
) =>
  api.delete(
    `/master/hpp/${encodeURIComponent(seller_sku)}/${berlaku_dari}`,
  )

export const batchUpdateHPP = (
  items: { seller_sku: string; berlaku_dari: string }[],
  set: { berlaku_dari?: string; hpp?: number; catatan?: string | null },
): Promise<{ data: { status: string; updated: number; errors: string[] } }> =>
  api.post('/master/hpp/batch', { items, set })

export const batchUpdateSKU = (
  seller_skus: string[],
  set: { kategori?: string | null; marketplace?: string | null; status_aktif?: boolean },
): Promise<{ data: { status: string; updated: number } }> =>
  api.post('/master/sku/batch', { seller_skus, set })

export const getFakeAccounts = (): Promise<{ data: FakeAccountRow[] }> =>
  api.get('/master/fake-accounts')

export const upsertFakeAccount = (body: {
  pola_username: string
  keterangan?: string
  marketplace: string
}) =>
  api.post('/master/fake-accounts', body)

export const toggleFakeAccount = (id: number) =>
  api.patch(`/master/fake-accounts/${id}/toggle`)

export const deleteFakeAccount = (id: number) =>
  api.delete(`/master/fake-accounts/${id}`)

export const rescanFakeOrders = (): Promise<{
  data: {
    status: string
    patterns_applied: number
    orders_marked_fake: number
    orders_reset: number
  }
}> =>
  api.post('/master/fake-accounts/rescan')

export const rehashKeys = (): Promise<{
  data: {
    status: string
    scanned: number
    updated: number
    message?: string
  }
}> =>
  api.post('/master/rehash-keys')

export const getRecurringExpenses = (): Promise<{
  data: RecurringExpenseRow[]
}> =>
  api.get('/expenses/recurring')

export const createRecurringExpense = (
  body: Omit<RecurringExpenseRow, 'id'>,
) =>
  api.post('/expenses/recurring', body)

export const updateRecurringExpense = (
  id: number,
  body: Omit<RecurringExpenseRow, 'id'>,
) =>
  api.put(`/expenses/recurring/${id}`, body)

export const toggleRecurringExpense = (id: number) =>
  api.patch(`/expenses/recurring/${id}/toggle`)

export const deleteRecurringExpense = (id: number) =>
  api.delete(`/expenses/recurring/${id}`)

export const generateExpensesForMonth = (bulan: string) =>
  api.post(`/expenses/recurring/generate/${bulan}`)

export const getExpenseLogs = (
  bulan?: string,
): Promise<{ data: ExpenseLogRow[] }> =>
  api.get('/expenses/logs', {
    params: {
      ...(bulan ? { bulan } : {}),
    },
  })

export const createExpenseLog = (
  body: Omit<ExpenseLogRow, 'id' | 'sumber' | 'recurring_expense_id'>,
) =>
  api.post('/expenses/logs', body)

export const updateExpenseLog = (
  id: number,
  body: Omit<ExpenseLogRow, 'id' | 'sumber' | 'recurring_expense_id'>,
) =>
  api.put(`/expenses/logs/${id}`, body)

export const deleteExpenseLog = (id: number) =>
  api.delete(`/expenses/logs/${id}`)

export const getCodRiskSummary = (
  bulan?: string,
  marketplace?: string,
  includeFake = false,
): Promise<{ data: CodRiskSummary }> =>
  api.get('/cod-risk/summary', {
    params: {
      ...(bulan ? { bulan } : {}),
      ...(marketplace ? { marketplace } : {}),
      include_fake: includeFake,
    },
  })

export const getCodRiskBuyers = (
  bulan?: string,
  marketplace?: string,
  includeFake = false,
  minScore = 30,
  limit = 50,
): Promise<{ data: CodRiskBuyer[] }> =>
  api.get('/cod-risk/buyers', {
    params: {
      ...(bulan ? { bulan } : {}),
      ...(marketplace ? { marketplace } : {}),
      include_fake: includeFake,
      min_score: minScore,
      limit,
    },
  })

export const getCodRiskAddresses = (
  bulan?: string,
  marketplace?: string,
  includeFake = false,
  minScore = 30,
  limit = 50,
): Promise<{ data: CodRiskAddress[] }> =>
  api.get('/cod-risk/addresses', {
    params: {
      ...(bulan ? { bulan } : {}),
      ...(marketplace ? { marketplace } : {}),
      include_fake: includeFake,
      min_score: minScore,
      limit,
    },
  })

export const getCodRiskOrders = (
  bulan?: string,
  marketplace?: string,
  includeFake = false,
  limit = 100,
  buyerUsername?: string,
  addressKey?: string,
): Promise<{ data: CodRiskOrder[] }> =>
  api.get('/cod-risk/orders', {
    params: {
      ...(bulan ? { bulan } : {}),
      ...(marketplace ? { marketplace } : {}),
      include_fake: includeFake,
      limit,
      ...(buyerUsername ? { buyer_username: buyerUsername } : {}),
      ...(addressKey ? { address_key: addressKey } : {}),
    },
  })

export const getBusinessAnalysis = (
  bulan?: string,
  marketplace?: string,
  includeFake = true,
): Promise<{ data: BusinessAnalysis }> =>
  api.get('/analysis/business-summary', {
    params: {
      ...(bulan ? { bulan } : {}),
      ...(marketplace ? { marketplace } : {}),
      include_fake: includeFake,
    },
  })

export interface FeeDefaults {
  bulan: string | null
  total_orders: number
  platform_commission_pct: number
  fee_platform_pct: number
  fee_dynamic_pct: number
  fee_cashback_pct: number
  fee_opf_avg: number
  has_fee_detail: boolean
  affiliate_commission_pct: number
  affiliate_order_count: number
  affiliate_order_rate: number
  disc_pct: number
  disc_order_count: number
  disc_order_rate: number
  // Opsional: backend bisa tertinggal di belakang frontend saat deploy,
  // jadi guard-nya dipaksakan oleh compiler lewat `?`.
  disc_pct_expected?: number
  bulan_window?: string[]
  settle_by_aff?: { aff: number; n: number; settle_pct: number }[]
  is_fallback: boolean
}

export const getFeeDefaults = (marketplace = 'tiktok'): Promise<{ data: FeeDefaults }> =>
  api.get('/analysis/fee-defaults', { params: { marketplace } })

export interface BiayaMarketplace {
  kode: string
  label: string
  keterangan: string | null
  jenis: 'persen' | 'tetap'
  persen: number   // % dari pendapatan saat biaya ini muncul; negatif = tambahan
  rp: number       // rata-rata Rupiah per baris saat muncul
  porsi: number    // 0–1, bagian pesanan yang terkena
  afiliasi: boolean
}

export interface BiayaProduk {
  marketplace: string
  sumber: 'produk' | 'toko' | 'ringkas' | 'kosong'
  produk?: string | null
  baris: number
  pesanan?: number
  hari: number
  biaya: BiayaMarketplace[]
  harga_median?: number
}

export const getBiayaProduk = (marketplace: string, sku?: string, hari?: number): Promise<{ data: BiayaProduk }> =>
  api.get('/analysis/biaya-produk', { params: { marketplace, ...(sku ? { sku } : {}), ...(hari ? { hari } : {}) } })

export const getPipelineRuns = (params?: {
  limit?: number
  offset?: number
  run_type?: string
  status?: string
  marketplace?: string
  periode?: string
}): Promise<{ data: PipelineRunListResponse }> =>
  api.get('/pipeline-runs', { params })

export const getPipelineRunDetail = (
  runId: number,
): Promise<{ data: PipelineRunDetail }> =>
  api.get(`/pipeline-runs/${runId}`)

export interface SKUWithHPP {
  seller_sku: string
  nama_produk: string
  variasi: string | null
  hpp: number | null
  hpp_berlaku: string | null
}

export const searchSKUWithHPP = (q: string): Promise<{ data: { items: SKUWithHPP[] } }> =>
  api.get('/master/sku/search-hpp', { params: { q, limit: 20 } })

export const searchProductNames = (q: string): Promise<{ data: { items: string[] } }> =>
  api.get('/master/sku/search-product', { params: { q, limit: 15 } })

export const getSkusByProduct = (namaProduk: string): Promise<{ data: { items: SKUWithHPP[] } }> =>
  api.get('/master/sku/by-product', { params: { nama_produk: namaProduk } })

export default api

export const getPromotions = (): Promise<{ data: PromoRow[] }> =>
  api.get('/promotions')

export const getExpiringPromotions = (): Promise<{ data: PromoExpiringResponse }> =>
  api.get('/promotions/expiring')

type PromoWritable = Omit<
  PromoRow,
  'id' | 'status' | 'sisa_hari' | 'created_at' | 'updated_at'
  | 'external_id' | 'source'
  | 'synced_products' | 'synced_products_count' | 'synced_products_at'
>

export const createPromotion = (body: PromoWritable) =>
  api.post<PromoRow>('/promotions', body)

export const updatePromotion = (id: number, body: Partial<PromoWritable>) =>
  api.put<PromoRow>(`/promotions/${id}`, body)

export const deletePromotion = (id: number) =>
  api.delete(`/promotions/${id}`)

export const getPromoProducts = (promoId: number): Promise<{ data: PromoProductsResponse }> =>
  api.get(`/promotions/${promoId}/products`)

export const addPromoProduct = (
  promoId: number,
  body: {
    seller_sku: string
    nama_produk?: string | null
    harga_normal: number
    harga_promo: number
    komisi_pct?: number | null
    hpp?: number | null
  },
) => api.post<PromoProduct>(`/promotions/${promoId}/products`, body)

export const updatePromoProduct = (
  promoId: number,
  productId: number,
  body: Partial<{
    harga_normal: number
    harga_promo: number
    komisi_pct: number | null
    hpp: number | null
    nama_produk: string | null
  }>,
) => api.put<PromoProduct>(`/promotions/${promoId}/products/${productId}`, body)

export const deletePromoProduct = (promoId: number, productId: number) =>
  api.delete(`/promotions/${promoId}/products/${productId}`)

export interface CampaignRow {
  tiktok_product_id: string | null
  tiktok_sku_id: string | null
  seller_sku: string | null
  product_name: string | null
  stock: number
  in_stock: boolean
  campaign_price: number | null
  hpp: number | null
  profit: number | null
}
export interface CampaignRowsResponse {
  promo_id: number
  nama: string
  synced_at: string | null
  rows: CampaignRow[]
}
export const getCampaignRows = (promoId: number): Promise<{ data: CampaignRowsResponse }> =>
  api.get(`/promotions/${promoId}/campaign-rows`)

export interface ListedPriceItem {
  marketplace: 'tiktok' | 'shopee' | 'lazada'
  seller_sku: string
  canonical_sku: string
  product_name: string
  price: number | null
  original_price: number | null
  hpp: number | null
  stock: number
  status: string | null
  is_active: boolean
  from_promo: boolean
  /** Flash sale habis dalam hitungan jam — beda sifat dari Diskon Tetap. */
  promo_sementara?: boolean
  promo_nama?: string
  promo_berakhir?: string | null
  normalized: boolean
  /** Median net_sales/qty pesanan nyata; null bila belum ada pesanan. */
  harga_transaksi?: number | null
  transaksi_dipakai?: number
  selisih_pct?: number | null
  listed_price: number | null
  fetched_at: string | null
}
export interface ListedPricesResponse {
  items: ListedPriceItem[]
  count: number
  tiktok_synced_at: string | null
  shopee_synced_at: string | null
  lazada_synced_at: string | null
  fee_rates: { tiktok?: number; shopee?: number; lazada?: number }
  affiliate_rates: { tiktok?: number; shopee?: number }
}
export const getListedPrices = (q?: string): Promise<{ data: ListedPricesResponse }> =>
  api.get('/report/listed-prices', { params: q ? { q } : {} })

export type KepastianHarga = 'terkonfirmasi' | 'perkiraan' | 'ada_lapisan_tersembunyi' | 'harga_belum_berlaku' | 'campur'
export interface LapisanHarga {
  nama: string
  jenis: 'diskon_tetap' | 'diskon_smart' | 'flash' | 'flash_smart' | 'voucher' | 'campaign' | 'campaign_smart'
  status: 'aktif' | 'akan_datang' | 'berakhir'
  harga_min: number | null
  harga_max: number | null
  mulai: string | null
  berakhir: string | null
  potongan?: number | null
  persen?: number | null
  min_belanja?: number | null
}
export interface HargaBerlakuItem {
  produk_id: string
  nama: string
  stok: number
  coret: number | null
  harga_dasar: number | null
  harga_min: number | null
  harga_max: number | null
  program: { nama: string; jenis: LapisanHarga['jenis']; berakhir: string | null } | null
  kepastian: KepastianHarga
  n_pesanan: number
  rincian_pesanan: Record<string, number>
  median_dibayar: number | null
  pesanan_terakhir: string | null
  lapisan: LapisanHarga[]
  catatan: string[]
}
export interface HargaBerlakuResponse {
  dihitung: string
  ringkas: Partial<Record<KepastianHarga, number>>
  produk: HargaBerlakuItem[]
  batasan: string[]
}
export const getHargaBerlaku = (): Promise<{ data: HargaBerlakuResponse }> =>
  api.get('/report/harga-berlaku')

export type OpportunityType = 'gap_listing' | 'price_uncompetitive' | 'no_promo' | 'stockout_fast' | 'sales_drop' | 'ads_below_breakeven' | 'below_breakeven' | 'campaign_upcoming' | 'voucher_terlalu_besar'
export interface Opportunity {
  type: OpportunityType
  severity: 'high' | 'medium' | 'low'
  marketplace: string
  canonical_sku: string
  product_name: string
  title: string
  detail: string
  action: string
  potensi_omzet_bulan: number
  metrics: Record<string, number>
  executable: boolean
  exec: {
    marketplace: string
    kind: 'set_sale_price' | 'discount' | 'set_price'
    seller_sku: string
    suggested_price: number
  } | null
}
export interface OpportunitiesResponse {
  opportunities: Opportunity[]
  total: number
  by_type: Record<string, number>
  by_severity: { high: number; medium: number; low: number }
  potensi_total_bulan: number
  connected: string[]
  generated_at: string
}
export type VerdictAksi = 'naik' | 'turun' | 'datar' | 'menunggu' | 'tidak_laku' | 'data_sedikit' | 'menjual' | 'belum_menjual'

export interface HasilAksiItem {
  jenis: 'harga' | 'undangan' | 'promo' | 'komisi' | 'judul'
  judul_lama?: string | null
  marketplace: string
  nama?: string
  tipe?: string
  berakhir?: string
  selesai?: boolean
  waktu: string
  verdict: VerdictAksi
  hari_sesudah: number
  produk?: string
  oleh?: string | null
  arah?: 'naik' | 'turun' | null
  harga_dari?: number[] | null
  harga_ke?: number[] | null
  lift?: number | null
  kreator?: string
  komisi_pct?: number | null
  sebelum?: { pcs: number; omzet: number; pcs_per_hari?: number | null }
  sesudah: { pcs: number; omzet: number; pcs_per_hari?: number | null; klik?: number }
  toko_pcs_per_hari?: { sebelum: number | null; sesudah: number | null }
}

export interface HasilAksiResponse {
  status: string
  diperiksa_pada: string
  jendela_hari: number
  ringkasan: Record<string, Record<string, number>>
  aksi: HasilAksiItem[]
  galat: Record<string, string>
}

export const getHasilAksi = (segar = false) =>
  api.get<HasilAksiResponse>('/report/hasil-aksi', { params: { segar } }).then((r) => r.data)

export interface RekamJejak { berhasil: number; gagal: number; skor: number }
export interface AgendaHarian {
  tanggal: string
  menunggu: { id: number; jenis: string; marketplace: string | null; ringkasan: string; kedaluwarsa_at: string }[]
  restock: { produk: string; sku: string; stok: number; hari_tersisa: number | null; pesan: number }[]
  rekam_jejak: Record<string, RekamJejak>
  baru_dinilai: { nama: string; jenis: string; marketplace: string; arah: string | null; verdict: VerdictAksi; sebelum: number | null; sesudah: number | null }[]
  undangan: { total: number; menjual: string[] }
  dipilih: { jenis: string; target: string; ringkasan: string; skor: number; rekam: RekamJejak }[]
  ditahan: ({ jenis: string; jumlah: number } & RekamJejak)[]
  listing?: { perlu: number; per_kode: Record<string, number>; selesai: { produk: string; masalah: string }[] } | null
  teks: string | null
  persetujuan_telegram: boolean
  galat: Record<string, string>
}

export const getAgendaHarian = () => api.get<AgendaHarian>('/report/agenda-harian').then((r) => r.data)

export interface HasilPutusan { status: string; terverifikasi?: boolean | null; galat?: string | null }
export const putuskanUsulan = (id: number, setuju: boolean) =>
  api.post<HasilPutusan>(`/report/aksi-usulan/${id}/putuskan`, { setuju }).then((r) => r.data)

export const getOpportunities = (limit = 60): Promise<{ data: OpportunitiesResponse }> =>
  api.get('/report/opportunities', { params: { limit } })

export interface OppAiBriefing {
  enabled: boolean
  briefing?: string
  model?: string
  total: number
  potensi_total_bulan: number
  generated_at?: string
}
export const getOpportunityAiBriefing = (): Promise<{ data: OppAiBriefing }> =>
  api.get('/report/opportunities/ai-briefing')

export interface RestockItem {
  canonical_sku: string
  product_name: string
  stock: number
  qty_mo: number
  vel_day: number
  days_left: number | null
  reorder_qty: number
  hpp: number | null
  reorder_value: number | null
  urgency: 'high' | 'medium' | 'low'
  needs_restock: boolean
  /** gudang = tersedia Stok Gudang; kanal = stok kanal aktif terbanyak (SKU belum dihitung). */
  stock_source: 'gudang' | 'kanal' | null
  stock_per_mp: Record<string, number>
  /** Mayoritas penjualan pre-order (dibuat setelah dipesan) — bukan untuk restock. */
  pre_order?: boolean
  pre_order_pct?: number
  menunggu_dibuat?: number
}
export interface RestockResponse {
  items: RestockItem[]
  total: number
  pre_order?: { sku: number; menunggu_dibuat: number }
  by_urgency: { high: number; medium: number; low: number }
  reorder_value_total: number
  params: { lead_time_days: number; coverage_days: number; safety_days: number }
  generated_at: string
}
export const getRestock = (params?: {
  lead_time_days?: number; coverage_days?: number; safety_days?: number; include_all?: boolean
}): Promise<{ data: RestockResponse }> =>
  api.get('/report/restock', { params })

export interface LazadaPriceRow {
  seller_sku: string
  product_name: string | null
  current_price: number | null
  current_sale_price: number | null
  hpp: number | null
  suggested_price: number | null
  stock: number
}
export interface LazadaPriceChange {
  seller_sku: string
  price?: number       // harga normal (coret)
  sale_price?: number  // harga diskon (tampil)
}
export const getLazadaPriceList = (): Promise<{ data: { items: LazadaPriceRow[]; count: number } }> =>
  api.get('/api/lazada/write/price-list')

export const previewLazadaPrice = (shop_id: string, changes: LazadaPriceChange[]) =>
  api.post('/api/lazada/write/price/preview', { shop_id, changes })

export const executeLazadaPrice = (shop_id: string, confirmation_token: string) =>
  api.post('/api/lazada/write/price/execute', { shop_id, confirmation_token })

export interface ShopeePriceRow {
  seller_sku: string
  product_name: string | null
  current_price: number | null
  hpp: number | null
  suggested_price: number | null
  stock: number
}
export const getShopeePriceList = (): Promise<{ data: { items: ShopeePriceRow[]; count: number } }> =>
  api.get('/api/shopee/write/price-list')

/** What a marketplace write preview returns (price, add-on, ...); execute with its confirmation token. */
export interface PratinjauTulis {
  confirmation_token?: string
  ready_to_execute?: boolean
  warnings?: string[]
  errors?: string[]
  meta?: { valid?: number }
  items?: Array<{ current_price?: number | null; hpp?: number | null; margin_pct?: number | null }>
}

export const previewShopeePrice = (shop_id: string, changes: Array<{ seller_sku: string; price: number }>) =>
  api.post('/api/shopee/write/price/preview', { shop_id, changes })

export const executeShopeePrice = (shop_id: string, confirmation_token: string) =>
  api.post('/api/shopee/write/price/execute', { shop_id, confirmation_token })

export const previewShopeeAddon = (shop_id: string, body: {
  name: string; main_seller_skus: string[]; sub_items: Array<{ seller_sku: string; price: number }>; days: number
}) => api.post('/api/shopee/write/addon/preview', { shop_id, ...body })

export const executeShopeeAddon = (shop_id: string, confirmation_token: string) =>
  api.post('/api/shopee/write/addon/execute', { shop_id, confirmation_token })

export const createShopeeFlash = (shop_id: string, opts: { top_n: number; slot: 'evening' | 'noon' | 'next' }) =>
  api.post('/api/shopee/write/flash/create', { shop_id, ...opts })

export const deleteShopeeFlash = (shop_id: string, flash_sale_id: number) =>
  api.post(`/api/shopee/write/flash/delete?shop_id=${shop_id}&flash_sale_id=${flash_sale_id}`)

export const createShopeeVoucher = (shop_id: string, v: {
  name: string; code: string; reward_type: 1 | 2; amount: number
  max_discount?: number; min_spend: number; quantity: number; days: number
}) => api.post('/api/shopee/write/voucher/create', { shop_id, ...v })

export interface SyncedResolvedSku {
  tiktok_sku_id: string | null
  activity_price: { amount: string; currency: string } | null
  quantity_limit: number | null
  quantity_per_user: number | null
  seller_sku: string | null
  product_name: string | null
  variation: string | null
  resolved: boolean
}

export interface SyncedResolvedItem {
  tiktok_product_id: string | null
  activity_price: { amount: string; currency: string } | null
  quantity_limit: number | null
  quantity_per_user: number | null
  product_name: string | null
  resolved: boolean
  skus: SyncedResolvedSku[]
}

export interface SyncedResolvedResponse {
  promo_id: number
  synced_at: string | null
  items: SyncedResolvedItem[]
  summary: {
    total_products: number
    resolved_products: number
    total_skus: number
    resolved_skus: number
  }
}

export const getPromoSyncedResolved = (promoId: number) =>
  api.get<SyncedResolvedResponse>(`/promotions/${promoId}/synced-resolved`)

export interface MarketplaceRecommendation {
  priority: 'high' | 'medium' | 'low'
  category: string
  title: string
  action: string
  metric?: { value: number; unit: string } | null
  skus?: { sku: string; name: string | null; qty?: number; margin_pct: number }[]
}

export interface MarketplaceRecResponse {
  marketplace: string
  periode: string
  months_analyzed: number
  summary: {
    net_sales: number
    hpp: number
    laba_sku: number
    orders: number
    sku_count: number
    total_orders_clean_sales: number
    cancelled_orders: number
    cancel_rate_pct: number
    fake_orders: number
    fake_fee_cost: number
    fake_rate_pct: number
    retur_loss: number
    retur_count: number
    retur_rate_pct: number
    ads_loss: number
    active_promo_count: number
  }
  top_profit_sku: { sku: string; name: string | null; qty: number; net_sales: number; profit: number; margin_pct: number }[]
  low_margin_sku: { sku: string; name: string | null; margin_pct: number }[]
  high_volume_low_margin_sku: { sku: string; name: string | null; qty: number; margin_pct: number }[]
  recommendations: MarketplaceRecommendation[]
}

export const getMarketplaceRecommendations = (marketplace: string, months = 3) =>
  api.get<MarketplaceRecResponse>('/report/marketplace-recommendations', {
    params: { marketplace, months },
  })

export interface FinancialStatement {
  bulan: string
  marketplace: string
  pencairan?: { pesanan: number; pesanan_cair: number; pesanan_menunggu_dana: number; sementara: boolean; omzet: number; omzet_belum_cair: number }
  laba_rugi: {
    pendapatan: number; hpp: number; laba_kotor: number
    biaya_marketplace: number; laba_setelah_fee: number
    biaya_iklan: number; kerugian_retur: number; beban_operasional: number
    laba_bersih: number
  }
  pajak: { pph_final_est: number; laba_setelah_pajak: number }
  neraca_parsial: { piutang_usaha: number; persediaan: number }
  arus_kas: { masuk: number; keluar: number; bersih: number }
  iklan_belum_tercatat?: { bulan: string; marketplace: string }[]
  catatan: string
}
export const getFinancialStatement = (params: { bulan?: string; marketplace?: string } = {}) =>
  api.get<FinancialStatement>('/report/financial', { params })

export interface PriceUpliftItem {
  seller_sku: string
  nama_produk: string | null
  qty: number
  avg_net: number
  current_set_est: number
  hpp: number | null
  fee_rate_pct: number
  margin_now_pct: number
  suggested_set_price: number | null
  uplift_rp: number | null
  uplift_pct: number | null
  feasible: boolean
  no_hpp: boolean
}
export interface PriceUpliftResponse {
  bulan: string
  target_margin_pct: number
  voucher_pct: number
  total_sku: number
  perlu_naik: number
  items: PriceUpliftItem[]
}
export const getPriceUplift = (params: {
  bulan?: string; marketplace?: string; target_margin_pct?: number; voucher_pct?: number
} = {}) => api.get<PriceUpliftResponse>('/report/price-uplift', { params })

export interface BroadcastPlanItem {
  tanggal: string
  hari: string
  jam_kirim: string
  jam_puncak: string
  order_hari_ini: number
  key: string
  template: string
  segmen: string
  catatan: string
  judul: string
  isi: string
}
export interface BroadcastPlan {
  rencana: BroadcastPlanItem[]
  histogram_jam: { jam: number; order: number }[]
  histogram_hari: { hari: string; order: number }[]
  konteks: {
    terlaris: string[]
    stok_lama: string[]
    /** Ditambahkan belakangan — absen kalau backend belum ter-deploy. */
    produk_baru?: string[]
    flash_besok: { nama: string; tanggal: string; mulai: string; n_produk: number } | null
  }
  hari_data: number
}
export const getBroadcastPlan = (hari_data = 180) =>
  api.get<BroadcastPlan>('/report/broadcast-plan', { params: { hari_data } })

export interface AdsCalendarDay {
  tanggal: string
  hari_ke: number
  dow: number
  skor: number
  order_hari: number
  omzet_hari: number
  aff_pct: number
  events: { jenis: string; label: string }[]
  lampau: boolean
  iklan: boolean
  budget: number
}
export interface AdsCalendarBlock {
  dari: string
  sampai: string
  hari: number
  budget: number
}
export interface AdsCalendar {
  bulan: string
  /** Ditambahkan belakangan — absen kalau backend belum ter-deploy. */
  blok?: AdsCalendarBlock[]
  hari: AdsCalendarDay[]
  jam: { mulai: string; selesai: string; alasan: string }
  per_jam: { jam: number; aff: number; organik: number }[]
  budget_bulanan: number
  hari_aktif: number
  budget_per_hari: number
  besok_iklan: boolean
  besok: string
  hari_data: number
  marketplace?: string
  data_tipis?: boolean
}
export const getAdsCalendar = (params: {
  bulan?: string; budget_bulanan?: number; hari_aktif?: number; marketplace?: string
} = {}) => api.get<AdsCalendar>('/report/ads-calendar', { params })

export interface ProdukStokMati {
  kunci?: string; nama?: string; unit?: number; modal?: number; sku?: number; terjual90?: number
  hari_terakhir_laku?: number | null; tier?: 'mati' | 'lambat'
  umur?: 'belum_pernah_laku' | '<90' | '90-180' | '180-365' | '>365'
  kanal?: Record<string, number>
  potong_rugi?: { unit?: number; modal?: number; kas_kembali?: number; rugi?: number } | null
  saran?: { shopee?: number; tiktok?: number; lazada?: number; impas_shopee?: number; impas_tiktok?: number; impas_lazada?: number; laba_min_pcs?: number; catatan?: string }
}
export interface StokMatiResp {
  jendela_hari?: number; total_produk?: number
  ringkasan?: {
    modal_tertahan?: number; produk?: number; unit?: number; sku_tanpa_hpp?: number
    per_tier?: { mati?: number; lambat?: number }
    potong_rugi?: { produk?: number; modal?: number; kas_kembali?: number; rugi?: number }
    per_umur?: Record<string, { produk?: number; modal?: number }>
  }
  produk?: ProdukStokMati[]
}
export const getStokMati = (): Promise<{ data: StokMatiResp }> =>
  api.get('/report/stok-mati', { params: { limit: 100 } })

export interface CodPesananTerbuka {
  order_id: string; marketplace?: string; buyer_username?: string; order_status?: string
  area_label?: string; order_amount?: number; shipping_due_time?: string | null
  risk_score?: number; risk_level?: string; skor_pembeli?: number; skor_alamat?: number
  cod_dibatalkan_pembeli?: number; total_cod_pembeli?: number
}
export const getCodPesananTerbuka = (marketplace?: string, minScore = 60): Promise<{ data: CodPesananTerbuka[] }> =>
  api.get('/cod-risk/open-orders', { params: { min_score: minScore, limit: 100, ...(marketplace ? { marketplace } : {}) } })

export interface ArusKas {
  minggu?: { mulai?: string; selesai?: string; masuk?: number; masuk_per_marketplace?: Record<string, number>; keluar_rutin?: number; arus_bersih?: number }[]
  terlambat_per_marketplace?: Record<string, number>
  macet_per_marketplace?: Record<string, number>
  di_luar_jangkauan?: Record<string, number>
  pengeluaran_tanpa_tanggal?: number
  data_lama_tanpa_cair?: Record<string, { n: number; net_sales: number; bulan: string[] }>
  asumsi?: {
    jeda_hari_dan_rasio?: Record<string, { n?: number; jeda_hari?: number; p90?: number; rasio?: number; sampel_kecil?: boolean }>
    peluang_cair?: Record<string, number>
    net_sales_tanpa_data?: Record<string, number>
  }
}
export const getArusKas = (): Promise<{ data: ArusKas }> => api.get('/report/arus-kas')

export type SegmenVoucher = 'baru' | 'berulang' | 'umum'
export interface VoucherSkema {
  tier: 'premium' | 'menengah' | 'hemat'; tier_label: string; segmen: SegmenVoucher; keterangan?: string
  pct: number; nominal?: number; min_belanja?: number; batas_per_pembeli?: number
  kuota_30hari?: number; biaya_maks?: number; porsi_laba_dipakai_pct?: number | null
  diikutkan: string[]; dikeluarkan: { produk: string; alasan: string }[]
}
export interface VoucherProduk {
  produk: string; unit: number; harga: number; hpp: number; rasio: number; kecepatan: number; stok?: number | null
  tier: string; peran: 'laris' | 'normal' | 'lambat' | 'rugi' | 'habis'; laba_unit: number; v_maks_pct: number
  segmen: Record<SegmenVoucher, { pct: number; nominal: number; laba_sisa_unit: number }>
}
export interface VoucherAktif {
  id: number; nama: string; diskon_pct?: number | null; diskon_nominal?: number | null; min_belanja?: number | null
  kuota_penggunaan?: number | null; batas_klaim_per_user?: number | null; berakhir_at: string; produk: string[]
  jenis: string; pct_efektif: number; batas_aman_pct?: number | null; status: 'ok' | 'terlalu_besar'; tanpa_batas: boolean
  alat?: string; smart?: boolean
  penilaian?: 'sesuai' | 'bisa_ditingkatkan' | 'perlu_diperbaiki'
  catatan?: { kode: string; tingkat: 'perbaiki' | 'saran'; pesan: string
              produk?: (string | { produk: string; alasan: string })[] }[]
}
export type StatusAlatVoucher = 'belum_ada' | 'perlu_diganti' | 'perlu_diperbaiki' | 'sesuai' | 'tidak_disarankan' | 'platform'
export interface AlatVoucher {
  kode: string; nama: string; sasaran: SegmenVoucher | 'pemicu' | 'platform'; untuk: string
  saran: VoucherSkema[]; aktif: VoucherAktif[]; status?: StatusAlatVoucher
}
export interface TindakanVoucher {
  jenis: 'matikan_smart' | 'akhiri' | 'kuota' | 'buat'; judul: string; kode?: string
  voucher?: { nama: string; pct: number; batas?: number | null }[]
  kuota?: number; alat?: string; untuk?: string; ganti?: boolean
  pengaturan?: { tier_label: string; pct: number; nominal?: number; min_belanja?: number; batas_per_pembeli?: number
                 kuota_30hari?: number; biaya_maks?: number; melebihi_anggaran?: boolean; diikutkan?: string[]
                 dikeluarkan?: { produk: string; alasan: string }[] }[]
}
export interface VoucherRekomendasi {
  marketplace?: string; alat?: AlatVoucher[]; tindakan?: TindakanVoucher[]
  ringkasan?: { alat: Record<Exclude<StatusAlatVoucher, 'platform'>, number>
                voucher: { sesuai: number; bisa_ditingkatkan: number; perlu_diperbaiki: number } }
  produk: VoucherProduk[]; skema: VoucherSkema[]; voucher_aktif: VoucherAktif[]; belum_ada: SegmenVoucher[]
  pelanggan: { pembeli_180hari: number; pembeli_berulang: number; tingkat_berulang_pct: number; rata_pesanan_per_pembeli: number }
  asumsi: { margin_min_pct: number; riwayat_hari: number; min_unit: number; anggaran_maks_laba_pct: number; pemakaian_pct: number }
}
export const getVoucherRekomendasi = (marketplace = 'tiktok'): Promise<{ data: VoucherRekomendasi }> =>
  api.get('/report/voucher-rekomendasi', { params: { marketplace } })

export interface VoucherTikTokPratinjau {
  body: {
    title: string; target_buyer_segment: 'NEW' | 'REPEAT_CUSTOMERS' | 'ALL'; product_ids: string[]
    discount: { type: 'PERCENT_OFF' | 'AMOUNT_OFF'; percentage?: string; max_discount?: { amount: string }; reduction_amount?: { amount: string } }
    threshold: { min_spend: { amount: string } }
    usage_limits: { total_claim_limit?: number; redemption_limit?: number; single_buyer_claim_limit: number }
  }
  alat: string; tier_label: string; produk: string[]; tidak_ditemukan: string[]
  mulai: string; selesai: string; biaya_maks: number; pct_saran: number; konfirmasi: string
}
export const getVoucherTikTokPratinjau = (kode: string, tier: string) =>
  api.get<VoucherTikTokPratinjau>('/api/tiktok/write/voucher/pratinjau', { params: { kode, tier } })
export const buatVoucherTikTok = (konfirmasi: string) =>
  api.post<{ status: string; judul: string; coupon_id: string }>('/api/tiktok/write/voucher/buat', { konfirmasi })

export type StatistikCampaign = Partial<Record<'registered' | 'approved' | 'scheduled' | 'under_review' | 'rejected' | 'expired' | 'suspended' | 'withdrawal_under_review', number>>
export interface CampaignTikTokItem {
  id: string; judul: string; tipe?: string; subtipe: string[]; status?: string
  daftar_mulai?: string; daftar_sampai?: string; mulai?: string; sampai?: string
  ikut: boolean; menunggu: number; blok?: string | null; statistik: StatistikCampaign; hidup: number; grup?: string
}
export interface NilaiPendaftaran {
  saran: 'setujui' | 'tolak' | 'cek'; alasan: string; fee: number
  harga_campaign: [number, number] | null; harga_normal: [number, number] | null; laba: [number, number] | null
  sku: { sku: string; varian: string; harga_campaign: number | null; harga_normal: number | null; hpp: number | null
         laba: number | null; impas: number | null; stok_dikunci?: number | null; batas_terjual?: number | null }[]
}
export interface RegistrasiCampaign {
  registration_id: string; campaign_id: string; campaign: string; product_id: string; produk: string
  judul_produk?: string; status?: string; sumber?: string; sejak?: string; daftar_sampai?: string | null
  nilai?: NilaiPendaftaran
}
export interface CampaignTikTok {
  menunggu: RegistrasiCampaign[]; berjalan: CampaignTikTokItem[]; terbuka: CampaignTikTokItem[]
  jumlah: { aktif?: number | null; semua?: number | null; selesai?: number | null; akan_datang?: number | null }
  dibaca_pada: string
}
export interface VoucherPerpanjangPratinjau {
  promotion_id: number; marketplace: 'tiktok' | 'shopee' | 'lazada'; shop_id: string; jenis: string
  nama_lama: string; berakhir_lama: string; konfirmasi: string
  baru: { nama: string; kode?: string; potongan: string; min_belanja?: number | null; kuota?: number | null
          per_pembeli?: number | null; produk?: number | null; mulai: string; selesai: string }
}
export const getVoucherPerpanjang = (promotion_id: number) =>
  api.get<VoucherPerpanjangPratinjau>('/api/voucher-perpanjang/pratinjau', { params: { promotion_id } })
export const jalankanVoucherPerpanjang = (shop_id: string, konfirmasi: string) =>
  api.post<{ status: 'ok' | 'periksa'; id: string }>('/api/voucher-perpanjang/jalankan', { shop_id, konfirmasi })

export const getCampaignTikTok = () => api.get<CampaignTikTok>('/api/tiktok/sync/campaign')
export const getCampaignTikTokProduk = (id: string) =>
  api.get<{ campaign_id: string; produk: RegistrasiCampaign[]; per_status: Record<string, number>; terpotong: boolean }>(
    `/api/tiktok/sync/campaign/${id}/produk`)

export interface AturKirimPratinjau {
  marketplace: MarketplaceResi
  alamat_jemput?: string | null
  package_id: string
  shop_id: string
  status_paket: string | null
  sub_status: string | null
  kurir: string | null
  opsi: string | null
  pesanan: string[]
  berat_gram: string | null
  batas_kirim: number | null
  metode: string
  dapat_diatur: boolean
  alasan_tolak: string | null
  preorder_dugaan: boolean
  hari_ke_batas_kirim: number | null
  konfirmasi: string | null
}

export const pratinjauAturKirim = (marketplace: MarketplaceResi, package_id: string, shop_id?: string): Promise<{ data: AturKirimPratinjau }> =>
  api.get('/api/resi/atur/pratinjau', { params: { marketplace, package_id, shop_id } })

export const aturKirim = (body: { marketplace: MarketplaceResi; package_id: string; shop_id?: string; konfirmasi: string; paksa_preorder: boolean }) =>
  api.post('/api/resi/atur/execute', body)

export type SkuPolos = { seller_sku: string; qty: number; net_sales: number; tanpa_variation: number; variation: Record<string, number> }
export const getSkuTanpaVarian = () =>
  api.get<{ jumlah_sku_polos: number; items: SkuPolos[] }>('/report/sku-tanpa-varian')

export const urlFotoSku = (id: number) => `${API_BASE}/catalog/image/${id}`

export interface DetailPesanan {
  penerima: string | null
  telepon: string | null
  kota: string | null
  pembayaran: string | null
  kurir: string | null
  resi: string | null
  items: { sku: string; produk: string | null; variasi: string | null; qty: number; net_sales: number; foto: number | null }[]
}
export const getDetailPesanan = (marketplace: string, order_id: string) =>
  api.get<DetailPesanan>('/report/pesanan/detail', { params: { marketplace, order_id } }).then((r) => r.data)

export interface BarisRincianUang { label: string; nilai: number; keterangan?: string | null; jenis?: 'subtotal' | 'biaya' | 'total' }
export interface RincianUangPesanan {
  order_id: string
  cair: boolean
  rincian: BarisRincianUang[]
  diskon_platform: number
  hpp: number | null
  laba: number | null
  keuangan_error: string | null
}
export const getRincianUangPesanan = (order_id: string) =>
  api.get<RincianUangPesanan>('/report/rincian-uang/pesanan', { params: { order_id } }).then((r) => r.data)

export const getPesananBaru = (sejak: string) =>
  api.get<{ sekarang: string; jumlah: number; nilai: number; contoh: { marketplace: string; order_id: string; produk: string | null; qty: number; nilai: number }[] }>(
    '/report/pesanan/baru', { params: { sejak } })

export const getKunciPush = () => api.get<{ aktif: boolean; kunci: string | null }>('/push/kunci')
export const simpanLanggananPush = (sub: PushSubscriptionJSON) => api.post('/push/langganan', sub)
export const hapusLanggananPush = (endpoint: string) => api.delete('/push/langganan', { data: { endpoint } })
export const ujiPush = () => api.post('/push/uji')

export interface FiturApi {
  marketplace: string; area: string; fitur: string; status: string; status_label: string
  bisa_otomasi: boolean; saklar?: string | null; dipakai?: string | null; bukti?: string | null; catatan?: string | null
}
export const getKemampuanApi = () =>
  api.get<{ fitur: FiturApi[]; saklar: Record<string, boolean>; status_label: Record<string, string> }>('/report/kemampuan-api')

export interface AffiliateKolaborasi {
  id?: string; status?: string; content_creator_count?: number; showcase_creator_count?: number
  current_commission?: { rate?: number; start_time?: number; end_time?: number }
  product?: { id?: string; title?: string; status?: string; inventory?: number; main_image_url?: string; original_price?: { currency?: string; minimum_amount?: string; maximum_amount?: string } }
}
export interface AffiliateSampel {
  id?: string; status?: string; order_id?: string; commission_rate?: string; available_quantity?: number; approve_expiration_time?: number; is_approvable?: boolean
  creator?: { nickname?: string; username?: string; avatar_url?: string; follower_count?: number; content_count?: number; ec_video_view?: number; fulfillment_percentage?: string; gmv?: { amount?: string; currency?: string } }
  product?: { id?: string; sku_id?: string; sku_name?: string; title?: string; sku_image_url?: string }
  saran?: { keputusan: 'beri' | 'pertimbangkan' | 'tolak'; alasan: string[] }
  konteks?: { terjual_kita: number; live_pct: number | null; live_sumber: string | null; produk_pcs_30: number | null; stok: number | null; hpp: number | null; harga: number | null; impas_pcs: number | null }
}
export interface AffiliateResponse<T> {
  diambil_pada?: string; status?: string; kode_api?: string | number; request_id?: string; total_count?: number; halaman_berikutnya?: string; search_key?: string; data?: T[]
}
export const getAffiliateKolaborasi = (page_token: string) => api.get<AffiliateResponse<AffiliateKolaborasi>>('/api/tiktok/affiliate/kolaborasi', { params: { page_token, page_size: 12 } })
export const getAffiliateSampel = (page_token: string, status = '') => api.get<AffiliateResponse<AffiliateSampel>>('/api/tiktok/affiliate/sampel', { params: { page_token, page_size: 12, status } })

export interface KandidatKreator {
  username: string; nickname: string | null; avatar_url: string | null; follower_count: number; creator_level: number
  kategori: string[]; gender_pct: number; usia: (string | number)[]; avg_video_view: number | null; avg_live_uv: number | null
  gmv: number; gmv_video: number; gmv_live: number; mata_uang: string | null; minggu_tercatat: number; konsisten: number | null
  skor: number; alasan: string[]; terakhir_dilihat: string
}
export interface KandidatResponse {
  status: 'sukses' | 'migrasi_belum'; total_dipindai: number; lolos: number; items: KandidatKreator[]; berikutnya?: number | null
  putaran?: { putaran_mulai: string | null; halaman: number; terakhir: string | null; pesan: string | null }
}
export interface KreatorTerbukti {
  username: string
  pesanan: number
  qty: number
  omzet: number
  komisi: number
  retur: number
  jenis: Record<string, number>
  produk: Record<string, number>
  pertama: number | null
  terakhir: number | null
  undangan: 'siap' | 'mencari_id' | 'sudah_diundang' | 'kurang_bukti'
  laba: LabaKreator | null
}

export interface LabaKreator {
  pcs_cair: number
  omzet_cair: number
  komisi_cair: number
  laba_seller: number
  tanpa_hpp: number
  pcs_belum_cair: number
}

export interface PenjualanKreatorResponse {
  status: string
  hari?: number
  pesanan_dibaca?: number
  lengkap?: boolean
  diperiksa_pada?: number
  kreator: KreatorTerbukti[]
}

export interface PesananKreator {
  order_id: string
  waktu: string | null
  sku: string | null
  qty: number
  bayar: number
  komisi: number | null
  komisi_pct: number | null
  cair: number | null
  hpp: number | null
  laba: number | null
  tanpa_hpp: boolean
  status: string | null
  jenis: string | null
}

export const getAffiliatePesananKreator = (username: string, hari = 60) =>
  api.get<{ username: string; pesanan: PesananKreator[] }>('/api/tiktok/affiliate/penjualan-kreator/pesanan', { params: { username, hari } }).then((r) => r.data)

export const getAffiliatePenjualanKreator = (hari = 60) =>
  api.get<PenjualanKreatorResponse>('/api/tiktok/affiliate/penjualan-kreator', { params: { hari } }).then((r) => r.data)

export const getAffiliateKandidat = (offset: number) =>
  api.get<KandidatResponse>('/api/tiktok/affiliate/kandidat', { params: { offset, limit: 12 } }).then((r) => r.data)
export type PenilaianIklan = 'belum_cukup_data' | 'tidak_layak' | 'rugi' | 'impas' | 'untung'
export interface IklanKampanye {
  campaign_id?: number; nama?: string; seller_sku?: string | null; item_id?: number | null
  biaya?: number; gmv?: number; roas?: number | null; roas_impas?: number | null
  laba_setelah_iklan?: number | null; klik?: number; impresi?: number; order?: number
  status?: string; budget?: number | null; penilaian?: PenilaianIklan; alasan?: string
  berjalan?: boolean; stok?: number | null
}
export interface IklanAksi {
  aksi: 'jeda' | 'pertahankan' | 'nyalakan'
  campaign_id?: number; item_id?: number; nama?: string; alasan?: string
  budget?: number; roas_impas?: number
}
export interface IklanKandidat {
  item_id?: number; nama?: string; stok?: number; harga?: number | null; hpp?: number | null
  unit_30hari?: number; roas_impas?: number | null; margin_unit?: number | null
  punya_kampanye_berjalan?: boolean
}
export interface IklanRencana {
  status?: string; simulasi?: boolean; periode?: string; pesan?: string; error?: string
  asumsi?: { biaya_marketplace_pct?: number; hari?: number }
  kampanye?: IklanKampanye[]
  rencana?: {
    budget_harian?: number; budget_terpakai?: number; aksi?: IklanAksi[]
    ringkas?: { pertahankan?: number; jeda?: number; nyalakan?: number }
  }
  kandidat_teratas?: IklanKandidat[]
}
export const getIklanRencana = (shop_id: string, days = 7, budget_harian = 100000): Promise<{ data: IklanRencana }> =>
  api.get('/api/shopee/write/ads/rencana', { params: { shop_id, days, budget_harian } })
export type LazadaAlatJenis = 'voucher' | 'flexi' | 'stok'
export const getLazadaShops = () => api.get<{ shop_ids: string[]; count: number }>('/api/lazada/sync/shops')
export interface LazadaPromoBaris {
  id: number | string
  status: string
  voucher_name?: string
  name?: string
  period_end_time?: number
  end_time?: number
  issued?: number
  order_numbers?: number
  order_used_numbers?: number
}
export const getLazadaPromoDaftar = (shop_id: string) =>
  api.get<{ voucher: LazadaPromoBaris[]; flexi: LazadaPromoBaris[] }>('/api/lazada/write/promo/daftar', { params: { shop_id } })
export const previewLazadaAkhiri = (shop_id: string, jenis: 'voucher' | 'flexi', id: string) =>
  api.post('/api/lazada/write/promo/akhiri/preview', { shop_id, jenis, id })
export const executeLazadaAkhiri = (shop_id: string, confirmation_token: string) =>
  api.post('/api/lazada/write/promo/akhiri/execute', { shop_id, confirmation_token })
export const previewLazadaAlat = (jenis: LazadaAlatJenis, body: Record<string, unknown>) =>
  api.post(`/api/lazada/write/${jenis}/preview`, body)
export const executeLazadaAlat = (jenis: LazadaAlatJenis, shop_id: string, confirmation_token: string) =>
  api.post(`/api/lazada/write/${jenis}/execute`, { shop_id, confirmation_token })
export const previewLazadaKategori = (params: { item_id: string; kategori: string; atribut?: string }) =>
  api.get('/api/lazada/pindah-kategori/pratinjau', { params })
export const executeLazadaKategori = (params: { item_id: string; kategori: string; atribut?: string }) =>
  api.post('/api/lazada/pindah-kategori/eksekusi', null, { params: { ...params, konfirmasi: true } })
export const previewLazadaNonaktif = (item_id: string) =>
  api.get('/api/lazada/probe-produk-detail', { params: { item_id } })
export const executeLazadaNonaktif = (item_id: string) =>
  api.post('/api/lazada/nonaktifkan', null, { params: { item_id, konfirmasi: true } })
export interface UndanganBatas {
  maks_pengikut?: number
  maks_gmv_usd?: number | null
  per_hari?: number
  biaya_marketplace_pct?: number
  sumber_biaya?: string
}

export interface UndanganKreator {
  username?: string
  nickname?: string | null
  follower_count?: number
  creator_level?: number
  gmv?: number | string | { amount?: string; currency?: string } | null
  skor?: number | null
  sumber?: 'terbukti' | 'pencarian'
  pesanan?: number
  qty?: number
  omzet?: number
  live_pct?: number
}

export interface UndanganProduk {
  product_id?: string
  nama?: string
  stok?: number | null
  harga?: number | null
  hpp?: number | null
  komisi_terbuka_pct?: number | null
  komisi_undangan_pct?: number | null
  layak?: boolean
}

export interface UndanganRencanaResponse {
  status: 'ok' | 'migrasi_belum' | string
  simulasi?: boolean
  pesan?: string
  batas?: UndanganBatas
  kandidat_lolos_syarat?: number
  dilewati?: {
    terlalu_besar?: number
    sudah_diundang?: number
    tanpa_id?: number
  }
  kreator?: UndanganKreator[]
  produk?: UndanganProduk[]
  produk_status?: string
}

export const getAffiliateUndanganRencana = () =>
  api.get<UndanganRencanaResponse>('/api/tiktok/affiliate/undangan/rencana').then((r) => r.data)

export interface UndanganStatusKreator {
  username?: string | null
  nama?: string | null
  status: string
  produk_efektif?: string | null
  produk_dipajang?: number | null
  produk_konten?: number | null
}

export interface UndanganStatusKolaborasi {
  id: string
  dikirim: string
  diundang?: number | null
  membuat_konten?: number | null
  galat?: string
  kreator?: UndanganStatusKreator[]
}

export interface UndanganStatusResponse {
  status: string
  kolaborasi?: UndanganStatusKolaborasi[]
  ringkas?: Record<string, number>
}

export const getAffiliateUndanganStatus = () =>
  api.get<UndanganStatusResponse>('/api/tiktok/affiliate/undangan/status').then((r) => r.data)

export type WaktuRamai = {
  marketplace: string; hari_data: number; total: number; hari: string[]
  grid: number[][]; per_jam: number[]; grid_organik: number[][]; per_jam_organik: number[]; per_jam_afiliasi: number[]; total_cair: number
  per_hari: { hari: string; pesanan: number; omzet: number; rata_rata: number }[]
}
export const getWaktuRamai = (marketplace: string, hari = 60) =>
  api.get<WaktuRamai>('/report/waktu-ramai', { params: { marketplace, hari } }).then(r => r.data)

export type KreatorShopee = {
  id: number; nama: string | null; username: string | null; foto?: string | null; platform: string | null; pengikut: number | null
  klik?: number | null; pesanan?: number[] | null; gmv?: number[] | null; centang_oranye?: boolean; pengiriman_baik?: boolean
  konten?: { cover: string; tayang: number | null; platform: string | null }[]
  medsos: { platform: string | null; pengikut: number | null }[]
}
export type UndanganShopee = {
  fee_shopee_pct: number; produk_layak: number; campaign_ada: number; kreator_dilewati_sudah_diundang: number
  kreator: KreatorShopee[]
  produk: { item_id: number; nama?: string; harga?: number; harga_etalase?: number; stok: number; terjual: number; hpp?: number; komisi_pct?: number | null; layak: boolean }[]
}
export const getUndanganShopee = (maks = 1) =>
  api.get<UndanganShopee>('/api/shopee/write/ams/undangan/rencana', { params: { maks } }).then(r => r.data)
export const kirimUndanganShopee = (kreator_ids: number[], item_ids: number[]) =>
  api.post<{ status: string; galat?: string; cocok?: boolean | null; pesan?: string }>(
    '/api/shopee/write/ams/undangan/kirim', { kreator_ids, item_ids }, { params: { konfirmasi: true } }).then(r => r.data)

export interface PembeliBerulangBulan {
  bulan: string
  marketplace: string
  pesanan: number
  omzet: number
  tanpa_identitas: number
  pesanan_lama: number
  omzet_lama: number
  pembeli_baru: number
  pembeli_lama: number
  pesanan_lama_pct: number | null
}
export const getPembeliBerulang = (bulan = 12) =>
  api.get<{ bulan: PembeliBerulangBulan[] }>('/report/pembeli-berulang', { params: { bulan } }).then(r => r.data)
