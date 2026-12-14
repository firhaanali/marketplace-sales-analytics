import { ChevronRight as IkonChevronRight } from 'lucide-react'
import { kunciProduk, namaPendek } from '@/utils/produk'
import { useState, useMemo, useRef, type ReactNode } from 'react'
import { useSettingsStore } from '@/store/settingsStore'
import { usePagination } from '@/hooks/usePagination'
import Pagination from '@/components/Pagination'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { AlertTriangle, ChevronDown, FileSpreadsheet, Info, LineChart, ListChecks, TrendingDown, TrendingUp, XCircle } from 'lucide-react'
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  Cell,
  LabelList,
} from 'recharts'
import StatCard from '@/components/StatCard'
import TandaDana from '@/components/TandaDana'
import LipatHP from '@/components/LipatHP'
import { Skeleton, SkeletonCard, SkeletonRow, SkeletonHalaman } from '@/components/ui'
import Badge from '@/components/ui/Badge'
import MarketplaceSwitcher from '@/components/MarketplaceSwitcher'
import {
  getProfitList,
  getProfitSummary,
  getPending,
  getReturns,
  exportProfitReport,
  getActionItems,
  getActionProposals,
  getAnomalies,
  getProfitForecast,
  getProfitComparison,
  getSkuTanpaVarian,
} from '@/api'
import type { ActionItem } from '@/api'
import ActionProposalsWidget from '@/components/ActionProposalsWidget'
import AnomaliesWidget from '@/components/AnomaliesWidget'
import PengingatIklan from '@/components/PengingatIklan'
import {
  fmtRp,
  fmtPct,
  fmtNum,
  bulanLabel,
  getLast6Months,
} from '@/utils/formatters'
import { exportToXlsx, fmtExcelRp, fmtExcelPct, makeFilename } from '@/utils/export'
import type { ProfitRow, ReturnRow } from '@/types'

import { useBulanAwal } from '@/hooks/useBulanAwal'
import { LABEL_MP_PENDEK } from '@/config/marketplace'

const MONTHS = getLast6Months()

type SortDir = 'asc' | 'desc'
type SortCol = keyof ProfitRow

type ProductGroup = {
  key: string
  name: string
  names: string[]
  rows: ProfitRow[]
  qty: number
  net_sales: number
  total_fees: number
  hpp_total: number
  laba_bersih: number
  jumlah_order: number
  jumlah_pending: number
  margin_pct: number
}

export default function Dashboard() {
  const [bulan, setBulan, bulanOtomatis] = useBulanAwal()
  const [marketplace, setMarketplace] = useState<string>('')
  const [viewMode, setViewMode] = useState<'sku' | 'produk'>('sku')
  const [expandedProducts, setExpandedProducts] = useState<Set<string>>(new Set())
  const [sortCol, setSortCol] = useState<SortCol>('laba_bersih')
  const [sortDir, setSortDir] = useState<SortDir>('desc')
  const [showReturDetail, setShowReturDetail] = useState(false)
  const includeFake = useSettingsStore(s => s.includeFake)
  const showFakeOrderMenu = useSettingsStore(s => s.showFakeOrderMenu)

  const periodeParam = bulan === 'all' ? undefined : bulan
  const marketplaceParam = marketplace || undefined

  const { data: rows = [], isLoading: l1, isError: e1 } = useQuery({
    queryKey: ['profit', bulan, marketplace, includeFake],
    queryFn: () =>
      getProfitList(
        periodeParam,
        marketplaceParam,
        includeFake,
      ).then(r => r.data),
    retry: 1,
  })

  const { data: summary, isLoading: l2, isError: e2 } = useQuery({
    queryKey: ['summary', bulan, marketplace, includeFake],
    queryFn: () =>
      getProfitSummary(
        periodeParam,
        marketplaceParam,
        includeFake,
      ).then(r => r.data),
    retry: 1,
  })

  const { data: pendingSemua = [] } = useQuery({
    queryKey: ['pending', bulan, marketplace],
    queryFn: () => getPending(periodeParam, marketplaceParam).then(r => r.data),
    retry: 1,
  })

  const { data: returns = [] } = useQuery({
    queryKey: ['returns', bulan, marketplace],
    queryFn: () =>
      getReturns(
        periodeParam,
        marketplaceParam,
      ).then(r => r.data),
    retry: 1,
  })

  const { data: actionItems, isPending: l3 } = useQuery({
    queryKey: ['action-items'],
    queryFn: () => getActionItems().then(r => r.data),
    retry: 1,
    staleTime: 5 * 60 * 1000,
  })
  // Kunci & opsi sama dengan widgetnya (cache dibagi) — hanya untuk tahu kapan siap.
  const { isPending: l4 } = useQuery({
    queryKey: ['action-proposals'],
    queryFn: () => getActionProposals().then(r => r.data),
    retry: 1,
    staleTime: 10 * 60 * 1000,
  })
  const { isPending: l5 } = useQuery({
    queryKey: ['anomalies'],
    queryFn: () => getAnomalies().then(r => r.data),
    retry: 1,
    staleTime: 10 * 60 * 1000,
  })
  // Muat pertama: tampilkan kerangka sampai bagian atas siap semua, supaya panel tidak
  // muncul satu per satu dan mendorong isi ke bawah. Ganti filter sesudahnya memakai
  // kerangka per bagian (kartu/tabel), bukan kerangka seluruh halaman.
  const pernahSiap = useRef(false)
  if (!l1 && !l2 && !l3 && !l4 && !l5) pernahSiap.current = true

  const { data: comparison } = useQuery({
    queryKey: ['profit-comparison', bulan, marketplace],
    queryFn: () => getProfitComparison({
      bulan: bulan === 'all' ? undefined : bulan,
      marketplace: marketplaceParam,
    }).then(r => r.data),
    retry: 1,
    staleTime: 5 * 60 * 1000,
    enabled: bulan !== 'all',
  })

  // Semua periode: pesanan lama tanpa data settlement (mis. Des 2023 tanpa file income)
  // bukan antrean pencairan; yang ditampilkan hanya 90 hari terakhir.
  const batasPending = Date.now() - 90 * 86_400_000
  const pending = bulan === 'all'
    ? pendingSemua.filter(p => p.paid_time && new Date(p.paid_time).getTime() >= batasPending)
    : pendingSemua
  const pesananPending = new Set(pending.map(p => p.order_id)).size
  const sementara = summary?.sementara ?? false
  const bandingLabel = comparison?.banding_sampai
    ? `vs 1–${Number(comparison.banding_sampai.slice(8, 10))} ${bulanLabel(comparison.prev_bulan).split(' ')[0]}`
    : undefined

  const apiError = e1 || e2

  const loading = l1 || l2

  // API mengirim satu baris per (bulan, SKU, marketplace): tanpa digabung, SKU yang
  // sama muncul berulang di "semua periode" tanpa pembeda. Tabel & grafik: satu baris per SKU.
  const rowsSku = useMemo(() => {
    const map = new Map<string, typeof rows[number]>()
    for (const r of rows) {
      const g = map.get(r.seller_sku)
      if (!g) { map.set(r.seller_sku, { ...r }); continue }
      g.qty += r.qty; g.net_sales += r.net_sales; g.total_fees += r.total_fees
      g.hpp_total += r.hpp_total; g.laba_kotor += r.laba_kotor; g.laba_bersih += r.laba_bersih
      g.jumlah_order += r.jumlah_order; g.jumlah_pending += r.jumlah_pending
      g.nama_produk = g.nama_produk || r.nama_produk
    }
    for (const g of map.values()) g.margin_pct = g.net_sales ? (g.laba_bersih / g.net_sales) * 100 : 0
    return [...map.values()]
  }, [rows])

  const sorted = useMemo(() => [...rowsSku].sort((a, b) => {
    const av = Number(a[sortCol] ?? 0)
    const bv = Number(b[sortCol] ?? 0)
    return sortDir === 'asc' ? av - bv : bv - av
  }), [rowsSku, sortCol, sortDir])

  const skuPagination = usePagination(sorted)

  // SKU polos tanpa warna: sebaran warna dari variation pesanan, ditampilkan di bawah barisnya.
  const { data: skuPolos } = useQuery({
    queryKey: ['sku-tanpa-varian'],
    queryFn: () => getSkuTanpaVarian().then(r => r.data),
    staleTime: 10 * 60 * 1000,
  })
  // Listing TikTok tanpa SKU penjual memakai ID produk (angka) sebagai SKU: tampilkan nama produknya.
  const labelSku = (sku: string, nama?: string | null) =>
    /^\d{10,}$/.test(sku) && nama?.trim()
      ? <><span title={nama}>{namaPendek(nama)}</span></>
      : sku

  const sebaranWarna = (sku: string): string | null => {
    const g = skuPolos?.items.find(i => i.seller_sku === sku)
    if (!g) return null
    const warna = new Map<string, number>()
    for (const [v, q] of Object.entries(g.variation)) {
      const w = v.split(',')[0].replace(/^set\s*-\s*/i, '').trim()
      warna.set(w, (warna.get(w) ?? 0) + q)
    }
    const total = [...warna.values()].reduce((a, b) => a + b, 0) || 1
    return [...warna.entries()].sort((a, b) => b[1] - a[1]).slice(0, 6)
      .map(([w, q]) => `${w} ${Math.round((q / total) * 100)}%`).join(' · ')
  }

  const productGroups = useMemo<ProductGroup[]>(() => {
    const map = new Map<string, ProductGroup>()
    for (const r of sorted) {
      const key = kunciProduk(r.seller_sku, r.nama_produk)
      let g = map.get(key)
      if (!g) {
        g = { key, name: '', names: [], rows: [], qty: 0, net_sales: 0, total_fees: 0, hpp_total: 0,
              laba_bersih: 0, jumlah_order: 0, jumlah_pending: 0, margin_pct: 0 }
        map.set(key, g)
      }
      g.rows.push(r)
      const nm = r.nama_produk?.trim()
      if (nm && !g.names.includes(nm)) g.names.push(nm)
      g.qty += r.qty; g.net_sales += r.net_sales; g.total_fees += r.total_fees
      g.hpp_total += r.hpp_total; g.laba_bersih += r.laba_bersih
      g.jumlah_order += r.jumlah_order; g.jumlah_pending += r.jumlah_pending
    }
    const arr = Array.from(map.values())
    for (const g of arr) {
      g.margin_pct = g.net_sales ? (g.laba_bersih / g.net_sales) * 100 : 0
      // nama tampil = judul yang menghasilkan omzet terbesar di grup
      const omzet = new Map<string, number>()
      for (const r of g.rows) { const n = r.nama_produk?.trim() || r.seller_sku; omzet.set(n, (omzet.get(n) ?? 0) + r.net_sales) }
      g.name = [...omzet.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? g.key
    }
    arr.sort((a, b) => {
      if (sortCol === 'seller_sku') return sortDir === 'asc' ? a.name.localeCompare(b.name) : b.name.localeCompare(a.name)
      const av = Number((a as never)[sortCol] ?? 0)
      const bv = Number((b as never)[sortCol] ?? 0)
      return sortDir === 'asc' ? av - bv : bv - av
    })
    return arr
  }, [sorted, sortCol, sortDir])

  const productPagination = usePagination(productGroups)
  const toggleProduct = (name: string) => setExpandedProducts(prev => {
    const next = new Set(prev)
    next.has(name) ? next.delete(name) : next.add(name)
    return next
  })

  const toggleSort = (col: SortCol) => {
    if (sortCol === col) {
      setSortDir(d => (d === 'asc' ? 'desc' : 'asc'))
    } else {
      setSortCol(col)
      setSortDir('desc')
    }
  }

  const chartData = viewMode === 'produk'
    ? [...productGroups].sort((a, b) => b.laba_bersih - a.laba_bersih).slice(0, 8)
        .map(g => ({ name: namaPendek(g.name), laba: g.laba_bersih }))
    : [...sorted].sort((a, b) => b.laba_bersih - a.laba_bersih).slice(0, 8).map(r => ({
        name: /^\d{10,}$/.test(r.seller_sku) && r.nama_produk ? namaPendek(r.nama_produk) : r.seller_sku.split('-').slice(0, 2).join('-'),
        laba: r.laba_bersih,
      }))

  const bulanAda = Array.from(new Set(rows.map(r => r.bulan).filter(Boolean))).sort()
  const rentangLabel = bulan === 'all' && bulanAda.length > 0
    ? `${bulanLabel(bulanAda[0])} – ${bulanLabel(bulanAda[bulanAda.length - 1])} (${bulanAda.length} bulan)`
    : null
  const periodeLabel = bulan === 'all' ? (rentangLabel ? `Semua periode: ${rentangLabel}` : 'Semua Periode') : bulanLabel(bulan)

  const handleExport = () => {
    exportToXlsx(
      [...rows].sort((x, y) => y.laba_bersih - x.laba_bersih),
      [
        { key: 'seller_sku',    label: 'Seller SKU' },
        { key: 'nama_produk',   label: 'Nama Produk',  fmt: v => v ?? '-' },
        { key: 'marketplace',   label: 'Marketplace' },
        { key: 'bulan',         label: 'Bulan' },
        { key: 'qty',           label: 'Qty',          fmt: v => Number(v) },
        { key: 'jumlah_order',  label: 'Jumlah Order', fmt: v => Number(v) },
        { key: 'net_sales',     label: 'Net Sales (Rp)',      fmt: fmtExcelRp },
        { key: 'total_fees',    label: 'Total Fee (Rp)',      fmt: fmtExcelRp },
        { key: 'hpp_total',     label: 'HPP Total (Rp)',      fmt: fmtExcelRp },
        { key: 'laba_kotor',    label: 'Laba Kotor (Rp)',     fmt: fmtExcelRp },
        { key: 'laba_bersih',   label: 'Laba Bersih (Rp)',    fmt: fmtExcelRp },
        { key: 'margin_pct',    label: 'Margin (%)',          fmt: fmtExcelPct },
      ],
      makeFilename('laporan-profit', bulan),
      `Profit ${periodeLabel}`,
    )
  }

  const expenseByKategori = summary?.expense_by_kategori ?? {}

  const hasGmvData = summary && (summary.total_gmv_ads ?? 0) > 0
  const hasRetur = summary && (summary.jumlah_retur ?? 0) > 0
  const hasExpense = summary && !summary.expense_excluded && (summary.total_expense ?? 0) > 0
  const hasAnyDeduct = hasGmvData || hasRetur || hasExpense

  if (!pernahSiap.current) return <SkeletonHalaman />

  return (
    <div className="w-full px-4 py-4 sm:px-6 sm:py-6 lg:px-8 space-y-4 sm:space-y-6">
      <PengingatIklan />

      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between fade-up">
        <div>
          <h1 className="font-display text-3xl text-ink">
            Laporan Profit
          </h1>
          <p className="mt-1.5 text-sm text-ink-3">
            <span className="hidden sm:inline">Laba bersih per SKU setelah fee & HPP</span>
            <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
              <span className="inline-flex items-center gap-1.5"><TandaDana dana="cair" /> sudah cair</span>
              <span className="inline-flex items-center gap-1.5"><TandaDana dana="menunggu" /> termasuk menunggu dana</span>
            </span>
            {bulanOtomatis && <span className="block text-xs text-warning mt-1">Bulan ini belum ada data settlement, menampilkan bulan lalu.</span>}
          </p>
        </div>

        <div className="grid grid-cols-2 gap-2.5 sm:flex sm:flex-wrap sm:items-center">
          <MarketplaceSwitcher
            value={marketplace}
            onChange={setMarketplace}
            className="w-full sm:w-auto"
          />

          <select
            value={bulan}
            onChange={e => setBulan(e.target.value)}
            className="w-full sm:w-auto bg-bg-2 border border-border-2 text-ink text-sm rounded-[10px] px-3.5 py-2 cursor-pointer"
          >
            <option value="all">All Data</option>
            {MONTHS.map(m => (
              <option key={m} value={m}>
                {bulanLabel(m)}
              </option>
            ))}
          </select>

          <button
            onClick={handleExport}
            disabled={sorted.length === 0}
            className="hidden sm:flex items-center justify-center gap-2 px-3.5 py-2 rounded-[10px] text-sm border border-border bg-bg-2 text-ink-2 hover:border-border-2 hover:text-ink transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
            title="Export ke Excel, detail SKU saja"
          >
            <span>↓</span>
            <span>Export SKU</span>
          </button>

          <button
            onClick={() => {
              if (bulan === 'all') return
              exportProfitReport({
                bulan,
                marketplace: marketplaceParam,
              })
            }}
            disabled={bulan === 'all'}
            className="col-span-2 flex items-center justify-center gap-2 px-3.5 py-2 rounded-[10px] text-sm bg-accent text-white sm:col-span-1 hover:opacity-90 transition-opacity disabled:opacity-40 disabled:cursor-not-allowed"
            title={bulan === 'all' ? 'Pilih bulan spesifik untuk export laporan' : 'Export laporan multi-sheet (Ringkasan, Detail SKU, Retur, Pending) untuk akuntan/pajak'}
          >
            <FileSpreadsheet size={15} />
            <span>Export Laporan</span>
          </button>
        </div>
      </div>

      {apiError && (
        <div className="px-4 py-3 bg-danger-bg border border-danger/30 rounded-[10px] text-sm text-danger flex items-center gap-2.5">
          <XCircle size={16} strokeWidth={1.5} className="shrink-0" />
          <div>
            <span className="font-medium">Gagal memuat data.</span>{' '}
            Pastikan server backend sudah berjalan dan coba{' '}
            <button
              onClick={() => window.location.reload()}
              className="underline underline-offset-2 hover:opacity-80"
            >
              reload halaman
            </button>
            .
          </div>
        </div>
      )}

      {includeFake && (
        <div className="px-4 py-2.5 bg-warning-bg border border-warning/30 rounded-[10px] text-xs text-warning flex items-center gap-2">
          <AlertTriangle size={16} strokeWidth={1.5} className="shrink-0" />
          <span>
            Mode <strong>dengan fake order</strong> aktif, omzet & laba <strong>tidak</strong> termasuk
            order fake; hanya <strong>fee fake order</strong> yang dikurangi dari laba bisnis.
          </span>
        </div>
      )}

      {(summary?.harga_bocor_count ?? 0) > 0 && (
        <div className="px-4 py-2.5 bg-danger-bg border border-danger/30 rounded-[10px] text-xs text-danger flex items-center gap-2">
          <TrendingDown size={16} strokeWidth={1.5} className="shrink-0" />
          <span>
            <strong>{summary!.harga_bocor_count} order terjual di bawah modal</strong> (harga bocor) —
            rugi settlement <strong>−{fmtRp(summary!.harga_bocor_loss ?? 0)}</strong>. Cek Smart Growth / harga otomatis.
          </span>
        </div>
      )}

      <div className="grid grid-cols-2 xl:grid-cols-4 gap-2.5 sm:gap-3.5 fade-up-1">
        {l2 ? (
          Array.from({ length: 4 }).map((_, i) => <SkeletonCard key={i} />)
        ) : summary ? (
          <>
            <StatCard
              label="Net Sales"
              dana="menunggu"
              value={fmtRp(summary.omzet)}
              sub={[`${fmtNum(summary.pesanan)} pesanan`, bandingLabel].filter(Boolean).join(' · ')}
              delta={comparison?.delta_pct.omzet}
            />
            <StatCard
              label="Total HPP"
              dana="cair"
              value={fmtRp(summary.total_hpp)}
              sub={sementara ? `${fmtNum(summary.pesanan_cair)} pesanan cair` : undefined}
              delta={sementara ? null : comparison?.delta_pct.hpp}
              inverseColor
            />
            <StatCard
              label="Laba bersih (per SKU)"
              dana="cair"
              value={fmtRp(summary.total_laba_bersih)}
              sub={sementara ? `${fmtNum(summary.pesanan_cair)} pesanan cair · sementara` : 'Sebelum GMV, retur & pengeluaran'}
              delta={sementara ? null : comparison?.delta_pct.laba_bersih}
            />
            <StatCard
              label="Margin rata-rata"
              dana="cair"
              value={fmtPct(summary.margin_avg)}
              sub={bulan === 'all'
                ? `${fmtNum(summary.pesanan_cair)} pesanan cair`
                : `${fmtNum(summary.pesanan_cair)} cair · ${fmtNum(summary.pesanan_menunggu_dana)} menunggu dana`}
              delta={comparison?.delta_pct.margin_pct}
            />
          </>
        ) : null}
      </div>

      {actionItems && actionItems.total > 0 && (
        <ActionItemsPanel items={actionItems.items} highCount={actionItems.high_count} />
      )}

      <ActionProposalsWidget />

      <AnomaliesWidget />

      <LipatHP judul="Prediksi bulan ini"><ProfitForecastWidget /></LipatHP>

      {!l2 && summary && (
        <div className="rounded-[10px] border border-border overflow-hidden fade-up-1">
          <div className="px-5 py-3 border-b border-border bg-bg-2 flex items-center gap-2">
            <LineChart size={15} className="text-ink-3" />
            <span className="text-sm font-medium text-ink">
              Ringkasan Pengeluaran & Laba Bisnis
            </span>
            <span className="ml-auto text-xs text-ink-3">{periodeLabel}</span>
          </div>
          <div className="px-5 py-4 bg-bg-2">
            <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
              <div className="p-3.5 bg-bg-3 rounded-[10px]">
                <div className="text-xs text-ink-3 mb-1 flex items-center gap-1.5">
                  <TandaDana dana="cair" />
                  Laba bersih SKU
                </div>
                <div className="text-base font-medium tabular-nums text-success">
                  {fmtRp(summary.total_laba_bersih)}
                </div>
                <div className="text-[11px] text-ink-3 mt-0.5">
                  Setelah fee & HPP
                </div>
              </div>

              <div className="p-3.5 bg-bg-3 rounded-[10px]">
                <div className="text-xs text-ink-3 mb-1">
                  Biaya iklan
                </div>
                <div
                  className={`text-base font-medium tabular-nums ${
                    hasGmvData ? 'text-danger' : 'text-ink-3'
                  }`}
                >
                  {hasGmvData ? `− ${fmtRp(summary.total_gmv_ads)}` : '—'}
                </div>
                <div className="text-[11px] text-ink-3 mt-0.5">
                  {marketplace === 'shopee' ? 'Shopee Ads (CPC)'
                    : marketplace === 'tiktok' ? 'GMV Payment TikTok Ads'
                    : marketplace === 'lazada' ? 'Iklan Lazada belum tersinkron'
                    : 'TikTok GMV + Shopee Ads'}
                </div>
              </div>

              <div className="p-3.5 bg-bg-3 rounded-[10px]">
                <div className="text-xs text-ink-3 mb-1 flex items-center gap-1.5">
                  <TandaDana dana="cair" />
                  Kerugian retur
                  {hasRetur && (
                    <button
                      onClick={() => setShowReturDetail(v => !v)}
                      aria-label={showReturDetail ? 'Tutup detail retur' : 'Lihat detail retur'}
                      className="text-accent hover:opacity-80"
                    >
                      <ChevronDown size={14} strokeWidth={1.5} className={`transition-transform ${showReturDetail ? 'rotate-180' : ''}`} />
                    </button>
                  )}
                </div>
                <div
                  className={`text-base font-medium tabular-nums ${
                    hasRetur ? 'text-danger' : 'text-ink-3'
                  }`}
                >
                  {hasRetur
                    ? `− ${fmtRp(summary.total_kerugian_retur)}`
                    : '—'}
                </div>
                <div className="text-[11px] text-ink-3 mt-0.5">
                  {hasRetur
                    ? `${summary.jumlah_retur} retur ter-settle`
                    : 'Belum ada retur ter-settle'}
                </div>
                {(summary.jumlah_retur_fisik ?? 0) > (summary.jumlah_retur ?? 0) && (
                  <div className="text-[11px] text-warning mt-0.5">
                    {summary.jumlah_retur_fisik} retur fisik · {(summary.jumlah_retur_fisik ?? 0) - (summary.jumlah_retur ?? 0)} belum settle
                  </div>
                )}
                {(summary.cod_total ?? 0) > 0 && (
                  <div className="mt-2 pt-2 border-t border-border/60 text-[11px] text-ink-3">
                    COD bounce <span className={(summary.cod_bounce_pct ?? 0) >= 30 ? 'text-warning font-medium' : 'text-ink-2'}>{summary.cod_bounce_pct}%</span>
                    {' '}<span className="text-ink-3/70">({summary.cod_batal}/{summary.cod_total})</span>
                  </div>
                )}
              </div>

              {summary.expense_excluded ? (
                <div className="p-3.5 bg-bg-3 rounded-[10px] col-span-1">
                  <div className="text-xs text-ink-3 mb-1">
                    Pengeluaran operasional
                  </div>
                  <div className="text-base font-medium tabular-nums text-ink-3">—</div>
                  <div className="text-[11px] text-ink-3 mt-0.5">
                    Pilih marketplace <em>Semua</em> untuk melihat
                  </div>
                </div>
              ) : (
                <div className="p-3.5 bg-bg-3 rounded-[10px]">
                  <div className="text-xs text-ink-3 mb-1">
                    Pengeluaran operasional
                  </div>
                  <div
                    className={`text-base font-medium tabular-nums ${
                      hasExpense ? 'text-danger' : 'text-ink-3'
                    }`}
                  >
                    {hasExpense ? `− ${fmtRp(summary.total_expense)}` : '—'}
                  </div>
                  <div className="text-[11px] text-ink-3 mt-0.5">
                    {hasExpense
                      ? `${summary.jumlah_expense} item · ${Object.keys(
                          expenseByKategori,
                        ).join(', ')}`
                      : 'Belum ada data'}
                  </div>
                </div>
              )}

              <div
                className={`col-span-2 lg:col-span-1 p-3.5 rounded-[10px] border-2 ${
                  summary
                    ? summary.laba_bisnis >= 0
                      ? 'bg-success-bg border-success/30'
                      : 'bg-danger-bg border-danger/30'
                    : 'bg-bg-3 border-border'
                }`}
              >
                <div className="text-xs text-ink-3 mb-1 flex items-center gap-1.5">
                  <TandaDana dana="cair" />
                  Laba bisnis bersih
                  {sementara && (
                    <span className="text-[11px] px-1.5 py-0.5 rounded-[6px] bg-warning-bg text-warning border border-warning/30">
                      sementara
                    </span>
                  )}
                </div>
                <div
                  className={`text-base font-medium tabular-nums ${
                    !summary
                      ? 'text-ink-3'
                      : summary.laba_bisnis >= 0
                        ? 'text-success'
                        : 'text-danger'
                  }`}
                >
                  {summary ? fmtRp(summary.laba_bisnis) : '—'}
                </div>
                <div className="text-[11px] text-ink-3 mt-0.5">
                  {summary
                    ? hasAnyDeduct
                      ? summary.expense_excluded
                        ? `Margin ${fmtPct(summary.margin_bisnis)} · tanpa pengeluaran`
                        : `Margin bisnis ${fmtPct(summary.margin_bisnis)}`
                      : `Margin ${fmtPct(summary.margin_bisnis)} · belum ada GMV/retur/biaya`
                    : 'Setelah semua pengeluaran'}
                </div>
              </div>
            </div>

            {showReturDetail && returns.length > 0 && (
              <div className="mt-4 border-t border-border pt-4">
                <div className="text-xs font-medium text-ink-3 mb-2">
                  Detail retur ({returns.length} order)
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full min-w-[500px] text-sm border-collapse">
                    <thead>
                      <tr>
                        {[
                          'Order ID',
                          'Tipe',
                          'Refund subtotal',
                          'Komisi hangus',
                          'Total kerugian',
                        ].map(h => (
                          <th
                            key={h}
                            className="px-3 py-2 text-left text-xs font-medium text-ink-3 border-b border-border"
                          >
                            {h}
                          </th>
                        ))}
                      </tr>
                    </thead>

                    <tbody>
                      {returns.map((r: ReturnRow, i: number) => (
                        <tr
                          key={r.order_id}
                          className={`border-b border-border ${
                            i % 2 ? 'bg-bg/50' : ''
                          }`}
                        >
                          <td className="px-3 py-2 font-mono text-xs text-ink-2">
                            ...{r.order_id.slice(-10)}
                          </td>
                          <td className="px-3 py-2">
                            <span
                              className={`text-[11px] px-2 py-0.5 rounded-[6px] font-medium ${
                                r.tipe_retur === 'full_return'
                                  ? 'bg-danger-bg text-danger'
                                  : 'bg-warning-bg text-warning'
                              }`}
                            >
                              {r.tipe_retur === 'full_return'
                                ? 'Retur Penuh'
                                : 'Retur Sebagian'}
                            </span>
                          </td>
                          <td className="px-3 py-2 text-right text-ink-2">
                            {r.refund_subtotal
                              ? fmtRp(Math.abs(r.refund_subtotal))
                              : '—'}
                          </td>
                          <td className="px-3 py-2 text-right text-danger">
                            {r.kerugian_komisi > 0
                              ? fmtRp(r.kerugian_komisi)
                              : '—'}
                          </td>
                          <td className="px-3 py-2 text-right font-medium text-danger">
                            {fmtRp(r.kerugian_total)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {showFakeOrderMenu && summary && (summary.jumlah_fake_order ?? 0) > 0 && (
        <div className="rounded-[10px] border border-warning/30 bg-warning-bg px-5 py-3">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <div className="text-sm font-medium text-warning">
                Fake order terdeteksi: {fmtNum(summary.jumlah_fake_order)} order
              </div>
              <div className="mt-1 text-xs text-warning">
                Estimasi fee fake order {fmtRp(summary.fake_order_fee_cost)}. Buka halaman Fake Order untuk melihat SKU, buyer, dan detail order.
              </div>
            </div>
            <Link to="/fake-order" className="inline-flex items-center justify-center rounded-[10px] border border-warning/40 bg-bg-2 px-3.5 py-2 text-xs font-medium text-warning hover:bg-bg-3">
              Lihat analisis fake order →
            </Link>
          </div>
        </div>
      )}

      <LipatHP judul="Grafik Top SKU & komposisi">
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 fade-up-2">
        <div className="lg:col-span-2 bg-bg-2 border border-border rounded-[10px] p-5">
          <div className="text-sm font-medium text-ink mb-4">
            {viewMode === 'produk' ? 'Top produk' : 'Top SKU'}, laba bersih
          </div>

          {chartData.length ? (
            <ResponsiveContainer width="100%" height={chartData.length * 32 + 8}>
              <BarChart data={chartData} layout="vertical" margin={{ left: 0, right: 48, top: 0, bottom: 0 }} barSize={16}>
                <XAxis type="number" hide />
                <YAxis
                  type="category"
                  dataKey="name"
                  width={136}
                  tick={{ fontSize: 11, fill: 'rgb(var(--ink-3))' }}
                  tickFormatter={(n: string) => (n.length > 20 ? n.slice(0, 19) + '…' : n)}
                  axisLine={false}
                  tickLine={false}
                  interval={0}
                />
                <Tooltip
                  cursor={{ fill: 'rgb(var(--ink-3) / 0.08)' }}
                  contentStyle={{
                    background: 'rgb(var(--bg-2))',
                    border: '1px solid rgb(var(--border))',
                    borderRadius: 8,
                    fontSize: 12,
                  }}
                  formatter={(v: number) => [fmtRp(v), 'Laba bersih']}
                />
                <Bar dataKey="laba" radius={[0, 4, 4, 0]}>
                  {chartData.map((entry, index) => (
                    <Cell key={`m-${index}`} fill={entry.laba >= 0 ? 'rgb(var(--accent))' : 'rgb(var(--danger))'} />
                  ))}
                  <LabelList dataKey="laba" position="right" formatter={(v: number) => rpSingkat(v)} style={{ fontSize: 11, fill: 'rgb(var(--ink-3))' }} />
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <EmptyState label="Belum ada data profit" />
          )}
        </div>

        <div className="bg-bg-2 border border-border rounded-[10px] p-5">
          <div className="text-sm font-medium text-ink mb-3.5 flex items-center gap-1.5">
            <TandaDana dana="menunggu" />
            Menunggu dana ({fmtNum(pesananPending)} pesanan)
          </div>

          {pending.length === 0 ? (
            <EmptyState label="Semua order sudah settle" small />
          ) : (
            <div className="space-y-2 max-h-[260px] overflow-y-auto">
              {pending.slice(0, 15).map(p => (
                <div
                  key={p.order_item_key}
                  className="flex items-center justify-between gap-3 px-2.5 py-2 bg-bg-3 rounded-lg"
                >
                  <div className="min-w-0">
                    <div className="text-xs font-medium text-ink truncate">
                      {p.seller_sku}
                    </div>
                    <div className="text-[11px] text-ink-3">
                      {[
                        p.paid_time && new Date(p.paid_time).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: bulan === 'all' ? '2-digit' : undefined }),
                        p.marketplace && LABEL_MP_PENDEK[p.marketplace],
                      ].filter(Boolean).join(' · ')}
                    </div>
                  </div>
                  <div className="text-xs text-warning font-medium shrink-0">
                    {fmtRp(p.net_sales)}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
      </LipatHP>

      <div className="bg-bg-2 border border-border rounded-[10px] fade-up-3">
        <div className="px-5 py-3.5 border-b border-border flex items-center justify-between gap-3">
          <div className="text-sm font-medium text-ink">
            Detail {viewMode === 'produk' ? 'per produk' : 'per SKU'}, {periodeLabel}
          </div>
          <div className="flex items-center gap-1 bg-bg-3 rounded-[8px] p-0.5">
            {(['sku', 'produk'] as const).map(m => (
              <button
                key={m}
                onClick={() => setViewMode(m)}
                className={`px-3 py-1 text-[11px] font-medium rounded-[6px] transition-colors ${
                  viewMode === m ? 'bg-bg-2 text-ink ring-1 ring-border-2' : 'text-ink-3 hover:text-ink'
                }`}
              >
                {m === 'sku' ? 'Per SKU' : 'Per produk'}
              </button>
            ))}
          </div>
        </div>

        <div className="md:hidden">
          <div className="flex items-center gap-2 border-b border-border px-4 py-2.5 text-xs text-ink-3">
            Urutkan
            <select
              value={sortCol}
              onChange={e => toggleSort(e.target.value as SortCol)}
              className="rounded-[8px] border border-border bg-bg-3 px-2 py-1 text-xs text-ink"
            >
              {URUTAN_HP.map(([col, label]) => <option key={col} value={col}>{label}</option>)}
            </select>
            <button
              onClick={() => toggleSort(sortCol)}
              className="rounded-[8px] border border-border bg-bg-3 px-2 py-1 text-xs text-ink"
              aria-label="Balik urutan"
            >
              {sortDir === 'asc' ? '↑ kecil dulu' : '↓ besar dulu'}
            </button>
          </div>
          {loading ? (
            <div className="px-4 py-6 text-sm text-ink-3">Memuat…</div>
          ) : sorted.length === 0 ? (
            <EmptyState label="Belum ada data" />
          ) : viewMode === 'produk' ? (
            productPagination.paged.map(g => {
              const open = expandedProducts.has(g.key)
              return (
                <div key={`m_prod__${g.key}`} className="border-b border-border">
                  <button onClick={() => toggleProduct(g.key)} className="w-full text-left">
                    <KartuLaba
                      judul={<><IkonChevronRight size={14} strokeWidth={1.5} className={`inline-block text-ink-3 transition-transform ${open ? 'rotate-90' : ''}`} /> <span title={g.name}>{namaPendek(g.name)}</span> <span className="text-[11px] font-normal text-ink-3">{g.rows.length} SKU</span></>}
                      d={g}
                    />
                  </button>
                  {open && g.rows.map(row => (
                    <div key={`m_sub__${row.bulan}__${row.seller_sku}__${row.marketplace}`} className="bg-bg/30 pl-4">
                      <KartuLaba judul={row.seller_sku} d={row} kecil />
                    </div>
                  ))}
                </div>
              )
            })
          ) : (
            skuPagination.paged.map(row => (
              <div key={`m_${row.bulan}__${row.seller_sku}__${row.marketplace}`} className="border-b border-border">
                <KartuLaba judul={row.seller_sku} d={row} />
              </div>
            ))
          )}
        </div>

        <div className="hidden overflow-x-auto md:block">
          <table className="w-full min-w-[800px] text-sm border-collapse [font-size:clamp(0.75rem,0.7vw,0.875rem)]">
            <thead>
              <tr>
                {([
                  ['seller_sku', viewMode === 'produk' ? 'Produk' : 'SKU', 'text-left'],
                  ['qty', 'Qty', 'text-right'],
                  ['net_sales', 'Net sales', 'text-right'],
                  ['total_fees', 'Total fee', 'text-right'],
                  ['hpp_total', 'HPP', 'text-right'],
                  ['laba_bersih', 'Laba bersih', 'text-right'],
                  ['margin_pct', 'Margin', 'text-right'],
                  ['jumlah_order', 'Order', 'text-right'],
                ] as [SortCol, string, string][]).map(([col, label, align]) => (
                  <th
                    key={col}
                    onClick={() => toggleSort(col)}
                    className={`px-4 py-2.5 text-xs font-medium border-b border-border cursor-pointer select-none ${align} ${
                      sortCol === col ? 'text-accent' : 'text-ink-3'
                    }`}
                  >
                    {label}{' '}
                    {sortCol === col ? (sortDir === 'asc' ? '↑' : '↓') : ''}
                  </th>
                ))}
              </tr>
            </thead>

            <tbody>
              {loading ? (
                Array.from({ length: 6 }).map((_, i) => (
                  <SkeletonRow key={i} />
                ))
              ) : sorted.length === 0 ? (
                <tr>
                  <td colSpan={8}>
                    <EmptyState label="Belum ada data" />
                  </td>
                </tr>
              ) : viewMode === 'produk' ? (
                productPagination.paged.flatMap((g) => {
                  const open = expandedProducts.has(g.key)
                  const head = (
                    <tr key={`prod__${g.key}`} onClick={() => toggleProduct(g.key)}
                      className="border-b border-border bg-bg-3/40 cursor-pointer hover:bg-bg-3/70">
                      <td className="px-4 py-3 font-medium text-ink">
                        <IkonChevronRight size={14} strokeWidth={1.5} className={`inline-block text-ink-3 transition-transform ${open ? 'rotate-90' : ''}`} />
                        <span title={g.name}>{namaPendek(g.name)}</span>
                        <span className="ml-2 text-[11px] text-ink-3 font-normal">{g.rows.length} SKU</span>
                        {g.names.length > 1 && <span title={g.names.join('\n')} className="ml-1.5 text-[11px] text-ink-3 font-normal">· {g.names.length} judul</span>}
                        {g.jumlah_pending > 0 && <Badge variant="warning" size="sm" className="ml-1.5">+{g.jumlah_pending}</Badge>}
                      </td>
                      <td className="px-4 py-3 text-right text-ink-2">{fmtNum(g.qty)}</td>
                      <td className="px-4 py-3 text-right text-ink-2">{fmtRp(g.net_sales)}</td>
                      <td className="px-4 py-3 text-right text-danger">{fmtRp(g.total_fees)}</td>
                      <td className="px-4 py-3 text-right text-ink-2">{fmtRp(g.hpp_total)}</td>
                      <td className={`px-4 py-3 text-right font-medium ${g.laba_bersih >= 0 ? 'text-success' : 'text-danger'}`}>{fmtRp(g.laba_bersih)}</td>
                      <td className="px-4 py-3 text-right"><MarginBadge val={g.margin_pct} /></td>
                      <td className="px-4 py-3 text-right text-ink-2">{g.jumlah_order}</td>
                    </tr>
                  )
                  if (!open) return [head]
                  const subs = g.rows.map((row) => (
                    <tr key={`sub__${row.bulan}__${row.seller_sku}__${row.marketplace}`} className="border-b border-border bg-bg/20">
                      <td className="px-4 py-2 pl-10 text-ink-2 [font-size:0.9em]">
                        {labelSku(row.seller_sku, row.nama_produk)}
                        {row.jumlah_pending > 0 && <Badge variant="warning" size="sm" className="ml-1.5">+{row.jumlah_pending}</Badge>}
                        {sebaranWarna(row.seller_sku) && (
                          <div className="text-[11px] text-ink-3" title="Sebaran warna dari pesanan (semua periode). SKU ini tercatat tanpa warna di marketplace.">
                            warna: {sebaranWarna(row.seller_sku)}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-2 text-right text-ink-3">{fmtNum(row.qty)}</td>
                      <td className="px-4 py-2 text-right text-ink-3">{fmtRp(row.net_sales)}</td>
                      <td className="px-4 py-2 text-right text-danger/80">{fmtRp(row.total_fees)}</td>
                      <td className="px-4 py-2 text-right text-ink-3">{fmtRp(row.hpp_total)}</td>
                      <td className={`px-4 py-2 text-right ${row.laba_bersih >= 0 ? 'text-success/90' : 'text-danger/90'}`}>{fmtRp(row.laba_bersih)}</td>
                      <td className="px-4 py-2 text-right"><MarginBadge val={row.margin_pct} /></td>
                      <td className="px-4 py-2 text-right text-ink-3">{row.jumlah_order}</td>
                    </tr>
                  ))
                  return [head, ...subs]
                })
              ) : (
                skuPagination.paged.map((row, i) => (
                  <tr
                    key={`${row.bulan}__${row.seller_sku}__${row.marketplace}`}
                    className={`border-b border-border ${
                      i % 2 ? 'bg-bg/40' : ''
                    }`}
                  >
                    <td className="px-4 py-3 font-medium text-ink">
                      {labelSku(row.seller_sku, row.nama_produk)}
                      {row.jumlah_pending > 0 && (
                        <Badge
                          variant="warning"
                          size="sm"
                          className="ml-1.5"
                        >
                          +{row.jumlah_pending}
                        </Badge>
                      )}
                      {sebaranWarna(row.seller_sku) && (
                        <div className="text-[11px] font-normal text-ink-3" title="Sebaran warna dari pesanan (semua periode). SKU ini tercatat tanpa warna di marketplace.">
                          warna: {sebaranWarna(row.seller_sku)}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right text-ink-2">
                      {fmtNum(row.qty)}
                    </td>
                    <td className="px-4 py-3 text-right text-ink-2">
                      {fmtRp(row.net_sales)}
                    </td>
                    <td className="px-4 py-3 text-right text-danger">
                      {fmtRp(row.total_fees)}
                    </td>
                    <td className="px-4 py-3 text-right text-ink-2">
                      {fmtRp(row.hpp_total)}
                    </td>
                    <td
                      className={`px-4 py-3 text-right font-medium ${
                        row.laba_bersih >= 0
                          ? 'text-success'
                          : 'text-danger'
                      }`}
                    >
                      {fmtRp(row.laba_bersih)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <MarginBadge val={row.margin_pct} />
                    </td>
                    <td className="px-4 py-3 text-right text-ink-2">
                      {row.jumlah_order}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        {(() => {
          const p = viewMode === 'produk' ? productPagination : skuPagination
          return (
            <Pagination
              page={p.page}
              totalPages={p.totalPages}
              pageSize={p.pageSize}
              totalItems={p.totalItems}
              startIdx={p.startIdx}
              endIdx={p.endIdx}
              onPageChange={p.goTo}
              onPageSizeChange={p.changePageSize}
            />
          )
        })()}
      </div>
    </div>
  )
}

function ProfitForecastWidget() {
  const { data, isLoading } = useQuery({
    queryKey: ['profit-forecast'],
    queryFn:  () => getProfitForecast().then(r => r.data),
    retry:    1,
    staleTime: 30 * 60 * 1000,
  })

  if (isLoading) return <Skeleton className="h-[188px] rounded-[10px]" />
  if (!data) return null
  if (!data.forecast || !data.trend) {
    return null
  }

  const f = data.forecast
  const t = data.trend
  // Omzet, bukan laba: laba bulan terbaru selalu kurang karena pesanan belum cair.
  const chartData = data.history
    .filter(h => h.net_sales > 0)
    .map(h => ({ name: h.label, omzet: h.net_sales }))
  if (f.net_sales?.mid) chartData.push({ name: f.label + ' (prediksi)', omzet: f.net_sales.mid })

  const confColor: Record<string, string> = {
    high: 'bg-success-bg/50 text-success border-success/30',
    medium: 'bg-warning-bg/50 text-warning border-warning/30',
    low: 'bg-bg-3 text-ink-3 border-border',
  }
  const confLabel: Record<string, string> = {
    high: 'Akurasi tinggi',
    medium: 'Akurasi sedang',
    low: 'Akurasi rendah',
  }
  const trendIcon = t.direction === 'up' ? '↗' : t.direction === 'down' ? '↘' : '→'
  const trendCls = t.direction === 'up' ? 'text-success' : t.direction === 'down' ? 'text-danger' : 'text-ink-3'

  return (
    <div className="rounded-[10px] border border-border bg-bg-2 overflow-hidden fade-up-1">
      <div className="px-5 py-3 border-b border-border bg-bg-3/50 flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <div className="flex items-center gap-2">
          <TrendingUp size={16} strokeWidth={1.5} className="text-ink-3" />
          <span className="text-sm font-medium text-ink whitespace-nowrap">
            Prediksi {f.label}
          </span>
          <span className={`text-[11px] px-1.5 py-0.5 rounded-[6px] border font-medium whitespace-nowrap ${confColor[f.confidence]}`}>
            {f.galat_pct != null ? `Akurasi ±${f.galat_pct.toLocaleString('id-ID')}%` : confLabel[f.confidence]}
          </span>
        </div>
        <span className={`text-xs font-medium whitespace-nowrap ${trendCls}`}>
          {trendIcon} {t.strength_pct > 0 ? '+' : ''}{t.strength_pct.toLocaleString('id-ID')}% vs rata-rata 3 bln
        </span>
      </div>

      <div className="p-5 grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="bg-bg-3/40 rounded-[10px] border border-border p-3">
          <div className="text-xs text-ink-3 mb-1">Prediksi net sales</div>
          <div className={`text-xl font-medium tabular-nums ${f.degenerate ? 'text-ink-3' : 'text-ink'}`}>
            {f.degenerate ? 'Tak dapat diprediksi' : fmtRp(f.net_sales.mid)}
          </div>
          <div className="text-[11px] text-ink-3 mt-1">
            Range: {fmtRp(f.net_sales.low)} – {fmtRp(f.net_sales.high)}
          </div>
        </div>

        <div className="bg-bg-3/40 rounded-[10px] border border-border p-3">
          <div className="text-xs text-ink-3 mb-1">Prediksi laba bersih</div>
          <div className={`text-xl font-medium tabular-nums ${f.degenerate ? 'text-ink-3' : f.laba_bersih.mid >= 0 ? 'text-success' : 'text-danger'}`}>
            {f.degenerate ? 'Tak dapat diprediksi' : fmtRp(f.laba_bersih.mid)}
          </div>
          <div className="text-[11px] text-ink-3 mt-1">
            Range: {fmtRp(f.laba_bersih.low)} – {fmtRp(f.laba_bersih.high)}
          </div>
        </div>

        <div className="bg-bg-3/40 rounded-[10px] border border-border p-3 min-h-[100px]">
          <div className="text-xs text-ink-3 mb-1">Omzet 6 bulan</div>
          <ResponsiveContainer width="100%" height={86}>
            <BarChart data={chartData}>
              <XAxis
                dataKey="name"
                tickFormatter={(n: string) => n.slice(0, 3)}
                tick={{ fontSize: 11, fill: 'rgb(var(--ink-3))' }}
                axisLine={false}
                tickLine={false}
                interval={0}
              />
              <Bar dataKey="omzet" radius={[3, 3, 0, 0]}>
                {chartData.map((_, i) => (
                  <Cell key={i} fill={i === chartData.length - 1 ? 'rgb(var(--accent))' : 'rgb(var(--ink-3) / 0.35)'} />
                ))}
              </Bar>
              <Tooltip
                cursor={{ fill: 'rgba(0,0,0,0.05)' }}
                contentStyle={{ fontSize: 11, padding: '4px 8px' }}
                formatter={(v: number) => [fmtRp(v), 'Omzet']}
              />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

    </div>
  )
}

function rpSingkat(v: number) {
  const a = Math.abs(v)
  if (a >= 1e6) return `${(v / 1e6).toLocaleString('id-ID', { maximumFractionDigits: 1 })}jt`
  if (a >= 1e3) return `${Math.round(v / 1e3)}rb`
  return String(Math.round(v))
}

function ActionItemsPanel({ items, highCount }: { items: ActionItem[]; highCount: number }) {
  const [collapsed, setCollapsed] = useState(false)
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  const toggle = (id: string) => setExpanded(p => { const n = new Set(p); n.has(id) ? n.delete(id) : n.add(id); return n })
  if (!items.length) return null

  return (
    <div className="rounded-[10px] border border-border bg-bg-2 overflow-hidden">
      <button
        type="button"
        onClick={() => setCollapsed(c => !c)}
        className="w-full px-4 py-2.5 flex items-center justify-between hover:bg-bg-3/40 transition-colors"
      >
        <div className="flex items-center gap-2.5">
          <ListChecks size={16} strokeWidth={1.5} className="text-ink-3" />
          <span className="text-sm font-medium text-ink">Perlu tindakan</span>
          <span className="text-[11px] text-ink-3 tabular-nums">
            {items.length}
          </span>
          {highCount > 0 && (
            <span className="text-[11px] text-danger tabular-nums">
              {highCount} urgent
            </span>
          )}
        </div>
        <span className="text-[11px] text-ink-3">{collapsed ? 'Lihat' : 'Sembunyikan'}</span>
      </button>

      {!collapsed && (
        <div className="border-t border-border divide-y divide-border">
          {items.map(item => {
            const isHigh = item.severity === 'high'
            const hasDetails = !!item.details?.length
            const isOpen = expanded.has(item.id)
            return (
              <div key={item.id} className={isHigh ? 'bg-danger-bg/30' : ''}>
                <div className="px-4 py-2.5 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between sm:gap-3">
                  <button
                    type="button"
                    onClick={() => hasDetails && toggle(item.id)}
                    className={`flex items-start gap-2.5 min-w-0 text-left ${hasDetails ? 'cursor-pointer' : 'cursor-default'}`}
                  >
                    <span className={`shrink-0 mt-0.5 w-4 ${isHigh ? 'text-danger' : 'text-warning'}`}>
                      {isHigh ? <AlertTriangle size={16} strokeWidth={1.5} /> : <Info size={16} strokeWidth={1.5} />}
                    </span>
                    <div className="min-w-0">
                      <div className={`text-xs font-medium flex flex-wrap items-center gap-x-1.5 ${isHigh ? 'text-danger' : 'text-ink'}`}>
                        {item.title}
                        {hasDetails && <span className="whitespace-nowrap text-[11px] text-ink-3"><span className="inline-flex items-center gap-0.5"><IkonChevronRight size={14} strokeWidth={1.5} className={`inline-block text-ink-3 transition-transform ${isOpen ? 'rotate-90' : ''}`} />lihat SKU</span></span>}
                      </div>
                      <div className="text-[11px] text-ink-3 sm:truncate mt-0.5">{item.subtitle}</div>
                    </div>
                  </button>
                  <Link
                    to={item.link}
                    className={`shrink-0 self-start ml-[26px] sm:self-auto sm:ml-0 min-w-[150px] text-center px-3 py-1.5 text-[11px] font-medium rounded-[6px] transition-opacity hover:opacity-90 ${
                      isHigh ? 'bg-danger text-white' : 'bg-bg-3 text-ink-2 border border-border hover:text-ink hover:border-border-2'
                    }`}
                  >
                    {item.action} →
                  </Link>
                </div>
                {hasDetails && isOpen && (
                  <div className="px-4 pb-2.5 -mt-1">
                    <div className="rounded-[8px] border border-border bg-bg-3/40 divide-y divide-border/60 max-h-[240px] overflow-y-auto">
                      {item.details!.map((d, i) => (
                        <div key={i} className="px-3 py-1.5 flex items-center justify-between gap-2 text-[11px]">
                          <div className="min-w-0">
                            <span className="text-ink font-medium">{d.seller_sku}</span>
                            {d.product_name && d.product_name !== d.seller_sku && (
                              <span className="text-ink-3 truncate"> · {d.product_name}</span>
                            )}
                          </div>
                          <div className="shrink-0 text-ink-3 flex gap-2">
                            {d.velocity != null && d.velocity > 0 && <span className="text-danger font-medium">{d.velocity}/bln</span>}
                            {d.stock != null && <span>stok {d.stock}</span>}
                            {d.qty != null && <span>{d.qty} terjual</span>}
                            {d.marketplace && <span className="text-ink-3">{d.marketplace}</span>}
                            {d.catatan && <span className="text-danger">{d.catatan}</span>}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}

const URUTAN_HP: [SortCol, string][] = [
  ['laba_bersih', 'Laba bersih'],
  ['net_sales', 'Net sales'],
  ['margin_pct', 'Margin'],
  ['qty', 'Qty'],
  ['jumlah_order', 'Order'],
  ['total_fees', 'Total fee'],
  ['hpp_total', 'HPP'],
  ['seller_sku', 'Nama'],
]

type AngkaLaba = {
  qty: number; net_sales: number; total_fees: number; hpp_total: number
  laba_bersih: number; margin_pct: number; jumlah_order: number; jumlah_pending: number
}

function KartuLaba({ judul, d, kecil }: { judul: ReactNode; d: AngkaLaba; kecil?: boolean }) {
  return (
    <div className={`px-4 ${kecil ? 'py-2' : 'py-3'}`}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className={`truncate ${kecil ? 'text-xs text-ink-2' : 'text-sm font-medium text-ink'}`}>
            {judul}
            {d.jumlah_pending > 0 && <Badge variant="warning" size="sm" className="ml-1.5">+{d.jumlah_pending}</Badge>}
          </div>
          <div className="text-[11px] text-ink-3">{fmtNum(d.qty)} pcs · {d.jumlah_order} order</div>
        </div>
        <div className="shrink-0 text-right">
          <div className={`text-sm font-medium tabular-nums ${d.laba_bersih >= 0 ? 'text-success' : 'text-danger'}`}>
            {fmtRp(d.laba_bersih)}
          </div>
          <MarginBadge val={d.margin_pct} />
        </div>
      </div>
      <div className="mt-1 flex flex-wrap gap-x-3 text-[11px] tabular-nums text-ink-3">
        <span>Net {fmtRp(d.net_sales)}</span>
        <span className="text-danger/80">Fee {fmtRp(d.total_fees)}</span>
        <span>HPP {fmtRp(d.hpp_total)}</span>
      </div>
    </div>
  )
}

function MarginBadge({ val }: { val: number }) {
  return (
    <span className={`text-xs tabular-nums ${val < 0 ? 'text-danger font-medium' : val < 10 ? 'text-warning' : 'text-ink-2'}`}>
      {fmtPct(val)}
    </span>
  )
}

function EmptyState({ label, small }: { label: string; small?: boolean }) {
  return (
    <div
      className={`text-center text-ink-3 text-sm ${
        small ? 'py-5' : 'py-10'
      }`}
    >
      {label}
    </div>
  )
}