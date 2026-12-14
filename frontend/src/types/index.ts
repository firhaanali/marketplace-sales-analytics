export interface ProfitRow {
  bulan: string
  seller_sku: string
  marketplace: string
  nama_produk: string | null
  qty: number
  net_sales: number
  total_fees: number
  hpp_total: number
  laba_kotor: number
  laba_bersih: number
  margin_pct: number
  jumlah_order: number
  jumlah_pending: number
}

export interface ProfitSummary {
  bulan: string
  include_fake: boolean
  omzet: number                    // semua pesanan sah, cair maupun belum
  pesanan: number
  pesanan_cair: number
  pesanan_menunggu_dana: number    // selesai, dana belum turun (= /report/pending)
  sementara: boolean               // >10% pesanan belum cair
  total_net_sales: number
  total_laba_bersih: number
  total_hpp: number
  total_order: number
  total_pending: number
  margin_avg: number
  total_gmv_ads: number
  total_kerugian_retur: number
  total_kerugian_komisi: number
  jumlah_retur: number
  jumlah_retur_fisik?: number
  cod_total?: number
  cod_batal?: number
  cod_bounce_pct?: number
  harga_bocor_count?: number
  harga_bocor_loss?: number
  total_expense: number
  jumlah_expense: number
  expense_by_kategori: Record<string, number>
  expense_excluded: boolean
  laba_bisnis: number
  margin_bisnis: number
  jumlah_fake_order: number
  net_sales_fake: number
  fake_order_fee_cost: number
  fake_order_fee_applied: number
  fake_order_total_fees_raw: number
  fake_order_settlement_amount: number
  fake_order_platform_discounts: number
  fake_order_handling_fee: number
  jumlah_fake_item: number
}

export interface PendingRow {
  order_item_key: string
  order_id: string
  seller_sku: string
  net_sales: number
  paid_time: string | null
  bulan: string
  marketplace?: string
}

export interface ReturnRow {
  order_id: string
  bulan: string
  marketplace: string
  tipe_retur: 'full_return' | 'partial_return'
  refund_subtotal: number
  fees_tetap: number
  settlement_retur: number
  kerugian_komisi: number
  kerugian_total: number
}

export interface FakeAccountRow {
  id: number
  pola_username: string
  keterangan: string | null
  marketplace: string
  aktif: boolean
}

export interface RecurringExpenseRow {
  id: number
  nama: string
  kategori: string
  nominal: number
  tanggal_potong: number | null
  catatan: string | null
  aktif: boolean
  dasar?: 'bulanan' | 'per_paket'
  harga_pak?: number | null
  isi_pak?: number | null
  rusak_pct?: number
  qty_min?: number | null
  qty_max?: number | null
}

export interface ExpenseLogRow {
  id: number
  bulan: string
  nama: string
  kategori: string
  nominal: number
  tanggal: string | null
  catatan: string | null
  sumber: 'manual' | 'recurring'
  recurring_expense_id: number | null
}

export interface SKURow {
  seller_sku: string
  nama_produk: string
  kategori: string | null
  marketplace: string | null   // null = semua; 'tiktok' | 'shopee'
  status_aktif: boolean
}

export interface SKUFromSalesRow {
  seller_sku: string
  marketplace: string
}

export interface HPPRow {
  seller_sku: string
  nama_produk?: string | null
  hpp: number
  berlaku_dari: string
  catatan: string | null
}

export interface PaginatedList<T> {
  total: number
  limit: number
  offset: number
  items: T[]
}

export interface PipelineStep {
  nama: string
  status: 'ok' | 'warning' | 'error' | 'running'
  detail?: string
  progress?: number
  meta?: {
    elapsed_seconds?: number
    eta_seconds?: number | null
  }
}

export interface NewSkuItem {
  seller_sku: string
  product_name: string | null
  total_qty: number
}

export interface PipelineResult {
  success: boolean
  steps: PipelineStep[]
  errors: string[]
  summary: {
    total_transaksi: number
    profit_terhitung: number
    pending_settlement: number
    total_laba_bersih: number
    periode: string
    marketplace: string
    new_sku_count?: number
    new_skus?: NewSkuItem[]
  } | null
}

export interface CodRiskSummary {
  bulan: string | null
  marketplace: string | null
  include_fake: boolean

  total_orders: number
  cod_orders: number
  cod_cancelled_orders: number
  cod_cancel_rate: number

  package_failed_orders: number
  cancel_after_shipped_orders: number
  cancel_after_delivered_orders: number

  estimated_shipping_loss: number

  high_risk_buyers: number
  suspect_buyers: number
  warning_buyers: number

  high_risk_addresses: number
  suspect_addresses: number
  warning_addresses: number
}

export interface CodRiskBuyer {
  buyer_username: string
  buyer_user_id: string
  recipient_name: string
  marketplace?: string
  top_cancel_reason: string
  top_cancel_by: string         // User / System / Seller
  top_payment_method: string
  top_delivery_option: string
  risk_score: number
  risk_level: 'aman' | 'waspada' | 'mencurigakan' | 'high_risk'

  total_orders: number
  total_cod_orders: number
  cod_cancelled_orders: number
  cod_cancel_rate: number

  package_failed_orders: number
  cancel_after_shipped_orders: number
  cancel_after_delivered_orders: number

  unique_address_count: number
  unique_phone_count: number
  unique_recipient_count: number

  sample_areas: string[]

  total_order_amount: number
  estimated_shipping_loss: number
  latest_order_time: string | null
}

export interface CodRiskAddress {
  address_key: string
  area_label: string
  risk_score: number
  risk_level: 'aman' | 'waspada' | 'mencurigakan' | 'high_risk'

  total_orders: number
  total_cod_orders: number
  cod_cancelled_orders: number
  cod_cancel_rate: number

  package_failed_orders: number
  cancel_after_shipped_orders: number
  cancel_after_delivered_orders: number

  unique_buyer_count: number
  unique_phone_count: number
  unique_recipient_count: number

  sample_buyers: string[]

  estimated_shipping_loss: number
  latest_order_time: string | null
}

export interface CodRiskOrder {
  order_id: string
  buyer_username: string
  bulan: string
  marketplace: string

  payment_method: string
  order_status: string
  order_substatus: string
  cancel_by: string
  cancel_reason: string

  tracking_id: string
  shipping_provider_name: string
  delivery_option: string

  area_label: string
  address_key: string
  phone_key: string
  // Raw fields untuk investigation drilldown (mask di manual upload TikTok,
  // un-masked di data API sync)
  detail_address?: string
  recipient_name?: string
  recipient_phone?: string

  quantity: number
  item_count: number
  order_amount: number
  estimated_shipping_loss: number

  paid_time: string | null
  shipped_time: string | null
  delivered_time: string | null
  cancelled_time: string | null

  is_package_failed: boolean
  is_cancel_after_shipped: boolean
  is_cancel_after_delivered: boolean
  is_fake_order: boolean
}

export type AnalysisSeverity = 'none' | 'low' | 'medium' | 'high'
export type InsightType = 'success' | 'info' | 'warning' | 'danger'
export type RecommendationPriority = 'low' | 'medium' | 'high'

export interface BusinessAnalysis {
  bulan: string | null
  marketplace: string | null
  include_fake: boolean

  business_status: 'sehat' | 'cukup' | 'waspada' | 'bahaya' | 'tidak_ada_data' | 'belum_ada_penjualan'
  business_health_score: number | null

  summary: {
    net_sales: number
    hpp_total: number
    laba_bersih_sku: number
    laba_bisnis: number
    margin_sku_pct: number
    margin_bisnis_pct: number
    jumlah_order: number
    jumlah_pending: number
    jumlah_sku: number
  }

  costs: {
    total_gmv_ads: number
    total_retur: number
    total_komisi_retur: number
    jumlah_retur: number
    fake_order_fee_cost: number
    fake_order_fee_applied: number
    total_expense: number
    jumlah_expense: number
    expense_by_category: Record<string, number>
  }

  fake_order: {
    jumlah_fake_order: number
    jumlah_fake_item: number
    net_sales_fake: number
    total_fees_fake_raw: number
    settlement_fake: number
    fee_cost: number
    fee_applied: number
  }

  ratios: {
    ads_to_laba_sku_pct: number
    retur_to_laba_sku_pct: number
    fake_fee_to_laba_sku_pct: number
    expense_to_laba_sku_pct: number
  }

  profit_bridge: {
    label: string
    type: 'positive' | 'negative' | 'result'
    amount: number
    description: string
  }[]

  loss_drivers: {
    key: string
    label: string
    amount: number
    ratio_to_laba_sku_pct: number
    severity: AnalysisSeverity
    description: string
  }[]

  product_health: {
    total_products: number
    healthy_count: number
    danger_count: number
    top_profit_products: ProductHealthItem[]
    danger_products: ProductHealthItem[]
  }

  insights: {
    type: InsightType
    title: string
    message: string
  }[]

  recommendations: {
    priority: RecommendationPriority
    title: string
    action: string
  }[]
}

export interface ProductHealthItem {
  bulan: string
  seller_sku: string
  nama_produk: string | null
  qty: number
  net_sales: number
  hpp_total: number
  total_fees: number
  laba_bersih: number
  margin_pct: number
  jumlah_order: number
  jumlah_pending: number
  status: 'rugi' | 'bahaya' | 'tipis' | 'cukup' | 'sehat' | 'sangat_sehat'
}

export interface PipelineRunHistory {
  id: number
  job_id: string | null
  run_type: 'upload' | 'reconcile' | 'api_sync' | string
  source: 'manual_upload' | 'tiktok_api' | string
  marketplace: string
  periode: string | null
  status: 'queued' | 'running' | 'success' | 'error' | string

  pesanan_filename: string | null
  income_filename: string | null

  total_transaksi: number
  profit_terhitung: number
  pending_settlement: number
  jumlah_fake_order: number
  jumlah_fake_item: number
  total_gmv_ads: number
  total_return_loss: number

  summary: Record<string, unknown>
  errors: string[]

  started_at: string | null
  finished_at: string | null
  created_at: string | null
  updated_at: string | null
}

export interface PipelineRunStepHistory {
  id: number
  run_id: number
  nama: string
  status: 'ok' | 'warning' | 'error' | 'running' | string
  detail: string | null
  progress: number | null
  meta: Record<string, unknown>
  created_at: string | null
}

export interface PipelineRunDetail extends PipelineRunHistory {
  steps: PipelineRunStepHistory[]
}

export interface PipelineRunListResponse {
  total: number
  limit: number
  offset: number
  items: PipelineRunHistory[]
}

export interface FakeOrderTopSku {
  seller_sku: string
  product_name: string
  jumlah_order: number
  jumlah_item: number
  net_sales_fake: number
  total_fees_fake: number
  fee_cost: number
}

export interface FakeOrderTopBuyer {
  buyer_username: string
  jumlah_order: number
  jumlah_item: number
  net_sales_fake: number
  total_fees_fake: number
  fee_cost: number
}

export interface FakeOrderTrend {
  bulan: string
  jumlah_order: number
  jumlah_item: number
  net_sales_fake: number
  total_fees_fake: number
  fee_cost: number
}

export interface FakeOrderSummary {
  bulan: string | null
  marketplace: string | null
  jumlah_fake_order: number
  jumlah_fake_item: number
  jumlah_fake_completed: number
  net_sales_fake: number
  order_amount_fake: number
  total_fees_fake: number
  fake_order_fee_cost: number
  platform_commission_fake: number
  affiliate_commission_fake: number
  platform_discounts_fake: number
  settlement_fake: number
  handling_fee_fake: number
  top_sku: FakeOrderTopSku[]
  top_buyer: FakeOrderTopBuyer[]
  trend: FakeOrderTrend[]
}

export interface FakeOrderDetailRow {
  order_item_key: string
  order_id: string
  seller_sku: string
  variation: string | null
  product_name: string | null
  quantity: number
  marketplace: string

  buyer_username: string | null
  order_status: string | null
  order_substatus: string | null
  payment_method: string | null

  net_sales: number
  order_amount: number
  total_fees: number
  fee_cost: number
  platform_commission: number
  affiliate_commission: number
  platform_discounts: number
  settlement_amount: number

  paid_time: string | null
  settled_time: string | null
  bulan: string | null

  recipient_name: string | null
  recipient_phone: string | null
  province: string | null
  city: string | null
  district: string | null
  village: string | null
  detail_address: string | null

  tracking_id: string | null
  shipping_provider_name: string | null
  delivery_option: string | null
}

export interface FakeOrderListResponse {
  total: number
  limit: number
  offset: number
  items: FakeOrderDetailRow[]
}

export type PromoTipe = 'diskon' | 'flash_sale' | 'campaign' | 'voucher'
export type PromoStatus = 'aktif' | 'akan_datang' | 'berakhir'

export interface PromoRow {
  id: number
  nama: string
  tipe: PromoTipe
  marketplace: string | null
  diskon_pct: number | null
  diskon_pct_max: number | null
  diskon_nominal: number | null
  diskon_nominal_max: number | null
  komisi_pct: number
  mulai_at: string
  berakhir_at: string
  notif_hari_sebelum: number
  keterangan: string | null
  min_belanja: number | null
  kuota_penggunaan: number | null
  batas_klaim_per_user: number | null
  is_active: boolean
  external_id: string | null
  source: 'manual' | 'tiktok' | 'shopee'
  // Synced product list dari TikTok activity detail endpoint (raw, belum
  // di-map ke seller_sku lokal). Setiap item:
  //   { tiktok_product_id, activity_price, quantity_limit, quantity_per_user }
  synced_products: Array<{
    tiktok_product_id: string
    activity_price: { amount?: string; currency: string } | null
    quantity_limit: number | null
    quantity_per_user: number | null
    skus: Array<{
      tiktok_sku_id: string
      activity_price: { amount?: string; currency: string } | null
      quantity_limit: number | null
      quantity_per_user: number | null
    }>
  }>
  synced_products_count: number
  synced_products_at: string | null
  created_at: string
  updated_at: string | null
  status: PromoStatus
  sisa_hari: number | null
}

export interface PromoExpiringResponse {
  expiring: PromoRow[]
  expired: PromoRow[]
  count: number
}

export type PromoProductStatus = 'untung' | 'impas' | 'rugi' | 'no_hpp'

export interface PromoProduct {
  id: number
  promotion_id: number
  seller_sku: string
  nama_produk: string | null
  harga_normal: number
  harga_promo: number
  diskon_pct: number
  komisi_pct: number
  komisi_override: boolean
  hpp: number | null
  net_setelah_komisi: number
  laba_per_unit: number | null
  margin_pct: number | null
  status: PromoProductStatus
  created_at: string
  updated_at: string | null
}

export interface PromoCampaignSummary {
  total: number
  untung: number
  impas: number
  rugi: number
  no_hpp: number
  avg_margin: number | null
}

export interface PromoProductsResponse {
  products: PromoProduct[]
  summary: PromoCampaignSummary
}

