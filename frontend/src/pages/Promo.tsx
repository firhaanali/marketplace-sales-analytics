import { useState, useCallback, useEffect, useRef, Fragment } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  Plus, Pencil, Trash2, Tag, Zap, Megaphone, Ticket, X,
  ChevronRight, Package, TrendingUp, TrendingDown, Minus,
  AlertCircle, Search, RefreshCw,
} from 'lucide-react'
import { Button } from '@/components/ui'
import { useToast } from '@/components/ui/Toast'
import { useAuthStore } from '@/store/authStore'
import {
  getPromotions, createPromotion, updatePromotion, deletePromotion,
  getPromoProducts, addPromoProduct, updatePromoProduct, deletePromoProduct,
  searchProductNames, getSkusByProduct, getFeeDefaults,
  getPromoSyncedResolved, getCampaignRows,
  getSyncOverview, previewPromoPriceUpdate, executePromoPriceUpdate,
} from '@/api'
import type { SKUWithHPP, SyncedResolvedItem, CampaignRow, PromoPriceUpdatePreviewResponse } from '@/api'
import type { PromoRow, PromoTipe, PromoStatus, PromoProduct, PromoProductStatus } from '@/types'
import { fmtRp } from '@/utils/formatters'
import { LABEL_MP_PENDEK, MARKETPLACES } from '@/config/marketplace'
import PromoEffectivenessWidget from '@/components/PromoEffectivenessWidget'
import Lapisan from '@/components/ui/Lapisan'
import { detailGalat } from '@/utils/galat'

const TIPE_META: Record<PromoTipe, { label: string; Icon: typeof Tag; color: string; bg: string }> = {
  diskon:     { label: 'Diskon produk', Icon: Tag,       color: 'text-accent',   bg: 'bg-accent/10'   },
  flash_sale: { label: 'Flash sale',    Icon: Zap,       color: 'text-warning',  bg: 'bg-warning-bg'  },
  campaign:   { label: 'Campaign',      Icon: Megaphone, color: 'text-success',  bg: 'bg-success-bg'  },
  voucher:    { label: 'Voucher toko',  Icon: Ticket,    color: 'text-ink-2',    bg: 'bg-bg-3'        },
}

const STATUS_META: Record<PromoStatus, { label: string; cls: string }> = {
  aktif:       { label: 'Aktif',       cls: 'bg-success-bg text-success border-success/30' },
  akan_datang: { label: 'Akan datang', cls: 'bg-accent/10 text-accent border-accent/30'   },
  berakhir:    { label: 'Berakhir',    cls: 'bg-bg-3 text-ink-3 border-border'            },
}

const VIABILITY_META: Record<PromoProductStatus, { label: string; cls: string; icon: typeof TrendingUp }> = {
  untung: { label: 'Untung',    cls: 'text-success bg-success-bg border-success/30', icon: TrendingUp   },
  impas:  { label: 'Impas',     cls: 'text-warning bg-warning-bg border-warning/30', icon: Minus        },
  rugi:   { label: 'Rugi',      cls: 'text-danger bg-danger-bg border-danger/30',    icon: TrendingDown },
  no_hpp: { label: 'Tanpa HPP', cls: 'text-ink-3 bg-bg-3 border-border',            icon: AlertCircle  },
}

// Nilai dari API bisa bertambah kapan saja. Tanpa cadangan, satu nilai yang
// belum terdaftar membuat SELURUH halaman gagal render — bukan cuma satu baris.
const TIPE_FALLBACK      = { label: 'Lainnya', Icon: Tag, color: 'text-ink-3', bg: 'bg-bg-3' }
const STATUS_FALLBACK    = { label: '—', cls: 'bg-bg-3 text-ink-3 border-border' }
const VIABILITY_FALLBACK = { label: '—', cls: 'text-ink-3 bg-bg-3 border-border', icon: AlertCircle }

const EMPTY_PROMO_FORM = {
  nama:               '',
  tipe:               'diskon' as PromoTipe,
  marketplace:        null as string | null,
  diskon_pct:         null as number | null,
  diskon_pct_max:     null as number | null,
  diskon_nominal:     null as number | null,
  diskon_nominal_max: null as number | null,
  komisi_pct:         10,
  mulai_at:           '',
  berakhir_at:        '',
  notif_hari_sebelum: 3,
  keterangan:         null as string | null,
  is_active:          true,
  min_belanja:           null as number | null,
  kuota_penggunaan:      null as number | null,
  batas_klaim_per_user:  null as number | null,
}

const EMPTY_PRODUCT_FORM = {
  seller_sku:   '',
  nama_produk:  null as string | null,
  harga_normal: '' as number | string,
  harga_promo:  '' as number | string,
  komisi_pct:   null as number | null,
  hpp:          null as number | null,
}

interface BatchAddItem {
  seller_sku:   string
  nama_produk:  string | null
  harga_normal: number
  harga_promo:  number
  komisi_pct:   number | null
  hpp:          number | null
}

function toLocalDt(iso: string) {
  if (!iso) return ''
  try {
    const d = new Date(iso)
    const p = (n: number) => String(n).padStart(2, '0')
    return `${d.getFullYear()}-${p(d.getMonth()+1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`
  } catch { return '' }
}

function toISO(local: string) {
  if (!local) return ''
  try { return new Date(local).toISOString() } catch { return local }
}

function fmtDate(iso: string | null) {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleDateString('id-ID', {
      day: '2-digit', month: 'short', year: 'numeric',
    })
  } catch { return iso }
}

function fmtDateShort(iso: string | null) {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleDateString('id-ID', { day: '2-digit', month: 'short' })
  } catch { return iso }
}

function fmtDiskon(p: PromoRow): string {
  const parts: string[] = []
  if (p.diskon_pct != null) {
    parts.push(p.diskon_pct_max != null
      ? `${p.diskon_pct}–${p.diskon_pct_max}%`
      : `${p.diskon_pct}%`)
  }
  if (p.diskon_nominal != null) {
    const fmtNom = (v: number) => `Rp ${v.toLocaleString('id-ID')}`
    parts.push(p.diskon_nominal_max != null
      ? `${fmtNom(p.diskon_nominal)}–${fmtNom(p.diskon_nominal_max)}`
      : fmtNom(p.diskon_nominal))
  }
  return parts.length ? parts.join(' / ') : '—'
}

function sisaLabel(p: PromoRow) {
  if (p.status === 'berakhir')    return 'Sudah berakhir'
  if (p.status === 'akan_datang') return p.sisa_hari != null ? `Mulai ${p.sisa_hari} hr lagi` : 'Akan datang'
  if (p.sisa_hari == null)        return '—'
  // Guard: kalau backend kirim sisa_hari negatif (status drift), treat sbg berakhir
  // supaya tidak tampil "Sisa -5 hr".
  if (p.sisa_hari < 0)            return 'Sudah berakhir'
  if (p.sisa_hari === 0)          return 'Berakhir hari ini'
  if (p.sisa_hari === 1)          return 'Sisa 1 hari'
  return `Sisa ${p.sisa_hari} hr`
}

function extractMsg(e: unknown, fallback: string): string {
  try {
    const d = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
    if (d) return Array.isArray(d) ? d.join('; ') : String(d)
  } catch {}
  return e instanceof Error ? e.message : fallback
}

export default function Promo() {
  const qc = useQueryClient()
  const toast = useToast()
  const isStaff = useAuthStore((s) => s.isStaffOrAbove())

  const [filterStatus, setFilterStatus] = useState<'aktif' | 'akan_datang' | 'berakhir' | 'semua'>('aktif')
  const [activeTab,    setActiveTab]    = useState<PromoTipe | 'semua'>('semua')

  const [promoModal,  setPromoModal]  = useState(false)
  const [editPromo,   setEditPromo]   = useState<PromoRow | null>(null)
  const [promoForm,   setPromoForm]   = useState(EMPTY_PROMO_FORM)
  const [deletePromoTarget, setDeletePromoTarget] = useState<PromoRow | null>(null)

  const [detailPromo, setDetailPromo] = useState<PromoRow | null>(null)
  const [productDropdown, setProductDropdown] = useState<number | null>(null)
  const [tampil, setTampil] = useState(15)
  const detailRef = useRef<HTMLDivElement>(null)
  useEffect(() => { setTampil(15) }, [filterStatus, activeTab])
  const detailId = detailPromo?.id
  useEffect(() => {   // scroll only when another promo is opened, not when the open one refreshes
    if (detailId && window.matchMedia('(max-width: 767px)').matches)
      setTimeout(() => detailRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 80)
  }, [detailId])

  const { data: promos = [], isLoading } = useQuery({
    queryKey: ['promotions'],
    queryFn:  () => getPromotions().then(r => r.data),
    refetchInterval: 15 * 60_000,   // DB query; 5 min kept Neon awake while the page was open
  })

  const { data: syncOverview } = useQuery({
    queryKey: ['sync-overview'],
    queryFn:  () => getSyncOverview().then(r => r.data),
    staleTime: 5 * 60_000,
  })
  const tiktokShopId: string | null = syncOverview?.shops?.find((s: { marketplace: string; shop_id: string }) => s.marketplace === 'tiktok')?.shop_id ?? null

  const { data: productsData, isLoading: loadingProducts } = useQuery({
    queryKey: ['promo-products', detailPromo?.id],
    queryFn:  () => detailPromo ? getPromoProducts(detailPromo.id).then(r => r.data) : null,
    enabled:  !!detailPromo,
  })

  const products = productsData?.products ?? []
  const summary  = productsData?.summary

  const createPromoMut = useMutation({
    mutationFn: createPromotion,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['promotions'] }); qc.invalidateQueries({ queryKey: ['promo-expiring'] }); toast.success('Promo ditambahkan'); closePromoModal() },
    onError: (e: unknown) => toast.error(extractMsg(e, 'Gagal menyimpan')),
  })
  const updatePromoMut = useMutation({
    mutationFn: ({ id, body }: { id: number; body: typeof EMPTY_PROMO_FORM }) => updatePromotion(id, body),
    onSuccess: (_, vars) => {
      qc.invalidateQueries({ queryKey: ['promotions'] })
      qc.invalidateQueries({ queryKey: ['promo-expiring'] })
      toast.success('Promo diperbarui')
      if (detailPromo?.id === vars.id) {
        qc.invalidateQueries({ queryKey: ['promo-products', vars.id] })
      }
      closePromoModal()
    },
    onError: (e: unknown) => toast.error(extractMsg(e, 'Gagal memperbarui')),
  })
  const deletePromoMut = useMutation({
    mutationFn: deletePromotion,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['promotions'] })
      qc.invalidateQueries({ queryKey: ['promo-expiring'] })
      toast.success('Promo dihapus')
      if (detailPromo?.id === deletePromoTarget?.id) setDetailPromo(null)
      setDeletePromoTarget(null)
    },
    onError: (e: unknown) => toast.error(extractMsg(e, 'Gagal menghapus')),
  })
  function openAddPromo() {
    setEditPromo(null)
    setPromoForm({ ...EMPTY_PROMO_FORM, tipe: activeTab === 'semua' ? 'diskon' : activeTab })
    setPromoModal(true)
  }
  function openEditPromo(p: PromoRow) {
    setEditPromo(p)
    setPromoForm({
      nama: p.nama, tipe: p.tipe, marketplace: p.marketplace,
      diskon_pct: p.diskon_pct, diskon_pct_max: p.diskon_pct_max,
      diskon_nominal: p.diskon_nominal, diskon_nominal_max: p.diskon_nominal_max,
      komisi_pct: p.komisi_pct ?? 10,
      mulai_at: toLocalDt(p.mulai_at), berakhir_at: toLocalDt(p.berakhir_at),
      notif_hari_sebelum: p.notif_hari_sebelum, keterangan: p.keterangan, is_active: p.is_active,
      min_belanja: p.min_belanja ?? null,
      kuota_penggunaan: p.kuota_penggunaan ?? null,
      batas_klaim_per_user: p.batas_klaim_per_user ?? null,
    })
    setPromoModal(true)
  }
  function closePromoModal() { setPromoModal(false); setEditPromo(null); setPromoForm(EMPTY_PROMO_FORM) }

  function submitPromo() {
    const payload = { ...promoForm, mulai_at: toISO(promoForm.mulai_at), berakhir_at: toISO(promoForm.berakhir_at) }
    if (editPromo) updatePromoMut.mutate({ id: editPromo.id, body: payload })
    else createPromoMut.mutate(payload)
  }

  const filtered = promos.filter(p =>
    (filterStatus === 'semua' || p.status === filterStatus) &&
    (activeTab    === 'semua' || p.tipe === activeTab)
  )

  const stats = {
    aktif:    promos.filter(p => p.status === 'aktif').length,
    datang:   promos.filter(p => p.status === 'akan_datang').length,
    berakhir: promos.filter(p => p.status === 'berakhir').length,
    expiring: promos.filter(p => p.status === 'aktif' && p.sisa_hari != null && p.sisa_hari <= p.notif_hari_sebelum).length,
  }

  return (
    <div className="w-full max-w-none px-4 py-6 sm:px-6 lg:px-8 space-y-5">

      <div className="flex items-start justify-between gap-3 fade-up">
        <div>
          <h1 className="font-display text-2xl sm:text-3xl text-ink">Promo & Campaign</h1>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {isStaff && (
            <Button onClick={openAddPromo}><Plus size={15} /><span>Tambah<span className="hidden sm:inline"> promo</span></span></Button>
          )}
        </div>
      </div>

      <PromoEffectivenessWidget />

      {stats.expiring > 0 && (
        <div className="md:hidden rounded-[10px] border border-warning/30 bg-warning-bg px-3 py-2 text-sm text-warning">
          {stats.expiring} promo segera habis
        </div>
      )}
      <div className="hidden md:grid grid-cols-4 gap-3 fade-up-1">
        {[
          { label: 'Aktif',        value: stats.aktif,    cls: 'text-success' },
          { label: 'Akan datang',  value: stats.datang,   cls: 'text-accent'  },
          { label: 'Berakhir',     value: stats.berakhir, cls: 'text-ink-3'   },
          { label: 'Segera habis', value: stats.expiring, cls: stats.expiring > 0 ? 'text-warning' : 'text-ink-3' },
        ].map(s => (
          <div key={s.label} className="bg-bg-2 border border-border rounded-[10px] px-4 py-3">
            <div className="text-[11px] text-ink-3 mb-1">{s.label}</div>
            <div className={`text-2xl font-medium tabular-nums ${s.cls}`}>{s.value}</div>
          </div>
        ))}
      </div>

      <div className="border-b border-border fade-up-2">
        <div className="tabbar !gap-0">
          {([
            { value: 'semua'       as const, label: 'Semua',       Icon: null,        count: promos.length, special: false },
            ...Object.entries(TIPE_META).map(([k, v]) => ({
              value: k as PromoTipe,
              label: v.label,
              Icon: v.Icon,
              count: promos.filter(p => p.tipe === k).length,
              special: false,
            })),
          ]).map(tab => (
            <button key={tab.value}
              onClick={() => setActiveTab(tab.value)}
              className={`flex items-center gap-1.5 px-4 py-2.5 text-sm font-medium whitespace-nowrap border-b-2 transition-colors ${
                activeTab === tab.value
                  ? tab.special ? 'border-warning text-warning' : 'border-accent text-accent'
                  : 'border-transparent text-ink-3 hover:text-ink'
              }`}
            >
              {tab.Icon && <tab.Icon size={13} />}
              {tab.label}
              {tab.count !== null && (
                <span className={`text-[11px] px-1.5 py-0.5 rounded-[6px] font-medium ${
                  activeTab === tab.value ? 'bg-accent/10 text-accent' : 'bg-bg-3 text-ink-3'
                }`}>{tab.count}</span>
              )}
            </button>
          ))}
        </div>
      </div>

      {(
        <div className="flex items-center gap-1 p-1 bg-bg-3 border border-border rounded-[8px] w-fit max-w-full overflow-x-auto fade-up-3">
          {([
            { value: 'aktif',       label: 'Aktif',       count: stats.aktif    },
            { value: 'akan_datang', label: 'Akan datang', count: stats.datang   },
            { value: 'berakhir',    label: 'Berakhir',    count: stats.berakhir },
            { value: 'semua',       label: 'Semua',       count: promos.length  },
          ] as const).map(opt => (
            <button
              key={opt.value}
              onClick={() => setFilterStatus(opt.value)}
              className={`flex shrink-0 items-center gap-1.5 whitespace-nowrap px-3 py-1.5 text-xs font-medium rounded-[6px] transition-colors ${
                filterStatus === opt.value
                  ? 'bg-bg text-ink shadow-sm'
                  : 'text-ink-3 hover:text-ink'
              }`}
            >
              {opt.label}
              <span className={`text-[11px] px-1.5 py-0.5 rounded-[6px] font-medium ${
                filterStatus === opt.value ? 'bg-accent/10 text-accent' : 'bg-bg-2 text-ink-3'
              }`}>{opt.count}</span>
            </button>
          ))}
        </div>
      )}

      {<div className="bg-bg-2 border border-border rounded-[10px] overflow-hidden fade-up-4">
        {isLoading ? (
          <div className="py-16 text-center text-ink-3 text-sm">Memuat...</div>
        ) : filtered.length === 0 ? (
          <div className="py-16 text-center">
            <div className="text-sm text-ink-3">{promos.length === 0 ? 'Belum ada promo. Klik "Tambah Promo" untuk mulai.' : 'Tidak ada promo dengan filter ini.'}</div>
          </div>
        ) : (<>
          <div className="md:hidden divide-y divide-border">
            {filtered.slice(0, tampil).map(p => {
              const meta  = TIPE_META[p.tipe] ?? TIPE_FALLBACK
              const sMeta = STATUS_META[p.status] ?? STATUS_FALLBACK
              const urgent = p.status === 'aktif' && p.sisa_hari != null && p.sisa_hari <= 1
              const isDetail = detailPromo?.id === p.id
              const info = p.tipe === 'voucher'
                ? [p.diskon_nominal != null ? `Rp ${p.diskon_nominal.toLocaleString('id-ID')}` : null,
                   p.min_belanja != null ? `min Rp ${p.min_belanja.toLocaleString('id-ID')}` : null].filter(Boolean).join(' · ')
                : fmtDiskon(p)
              return (
                <div key={p.id} className={`px-3 py-3 ${isDetail ? 'bg-accent/5' : ''}`}>
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 text-sm font-medium text-ink">{p.nama}</div>
                    <span className={`shrink-0 rounded-[6px] border px-2 py-0.5 text-[11px] font-medium ${sMeta.cls}`}>{sMeta.label}</span>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-3">
                    <span className={`inline-flex items-center gap-1 rounded-[6px] px-2 py-0.5 text-[11px] font-medium ${meta.color} ${meta.bg}`}><meta.Icon size={11} />{meta.label}</span>
                    <span>{p.marketplace ? (LABEL_MP_PENDEK[p.marketplace] ?? p.marketplace) : 'Semua'}</span>
                    {info && info !== '—' && <span className="font-medium text-ink-2">{info}</span>}
                    <span className={urgent ? 'font-medium text-danger' : ''}>{sisaLabel(p)}</span>
                  </div>
                  <div className="mt-0.5 text-[11px] text-ink-3">{fmtDateShort(p.mulai_at)} – {fmtDateShort(p.berakhir_at)}</div>
                  <div className="mt-2 flex items-center gap-2">
                    {p.tipe !== 'voucher' && (
                      <button onClick={() => setDetailPromo(isDetail ? null : p)}
                        className={`flex items-center gap-1.5 rounded-[8px] border px-3 text-xs font-medium ${isDetail ? 'border-accent/30 bg-accent/10 text-accent' : 'border-border text-ink-2'}`}>
                        <Package size={13} />Produk{p.synced_products_count > 0 ? ` (${p.synced_products_count})` : ''}
                        <ChevronRight size={12} className={`transition-transform ${isDetail ? 'rotate-90' : ''}`} />
                      </button>
                    )}
                    {isStaff && (
                      <>
                        <button onClick={() => openEditPromo(p)} className="ml-auto rounded-[8px] border border-border px-3 text-ink-3" title="Edit"><Pencil size={14} /></button>
                        <button onClick={() => setDeletePromoTarget(p)} className="rounded-[8px] border border-border px-3 text-ink-3" title="Hapus"><Trash2 size={14} /></button>
                      </>
                    )}
                  </div>
                </div>
              )
            })}
            {filtered.length > tampil && (
              <button onClick={() => setTampil(n => n + 15)} className="w-full py-3 text-sm text-ink-2">
                Muat lagi ({filtered.length - tampil} tersisa)
              </button>
            )}
          </div>
          <div className="hidden md:block overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-bg-3">
                  <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 whitespace-nowrap">Nama</th>
                  {activeTab === 'semua' && <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 whitespace-nowrap">Tipe</th>}
                  <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 whitespace-nowrap">Periode</th>
                  {activeTab !== 'voucher' && <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 whitespace-nowrap">Diskon</th>}
                  {activeTab === 'voucher' && <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 whitespace-nowrap">Voucher</th>}
                  {(activeTab === 'campaign' || activeTab === 'semua') && <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 whitespace-nowrap">Komisi</th>}
                  <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 whitespace-nowrap">Status</th>
                  <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 whitespace-nowrap">Sisa</th>
                  <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 whitespace-nowrap"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {filtered.map(p => {
                  const meta  = TIPE_META[p.tipe] ?? TIPE_FALLBACK
                  const sMeta = STATUS_META[p.status] ?? STATUS_FALLBACK
                  const urgent = p.status === 'aktif' && p.sisa_hari != null && p.sisa_hari <= 1
                  const isDetail = detailPromo?.id === p.id
                  const voucherLabel = p.tipe === 'voucher'
                    ? [
                        p.diskon_nominal != null ? `Rp ${p.diskon_nominal.toLocaleString('id-ID')}` : null,
                        p.min_belanja    != null ? `min Rp ${p.min_belanja.toLocaleString('id-ID')}` : null,
                      ].filter(Boolean).join(' · ') || '—'
                    : null
                  return (
                    <Fragment key={p.id}>
                    <tr
                      className={`hover:bg-bg-3/50 transition-colors cursor-pointer ${isDetail || productDropdown === p.id ? 'bg-accent/5 border-l-2 border-l-accent' : ''}`}
                      onClick={() => p.synced_products_count > 0
                        ? setProductDropdown(d => d === p.id ? null : p.id)
                        : setDetailPromo(isDetail ? null : p)}
                    >
                      <td className="px-4 py-3 min-w-[220px]">
                        <div className="font-medium text-ink">{p.nama}</div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-3">
                          <span>{p.marketplace ? (LABEL_MP_PENDEK[p.marketplace] ?? p.marketplace) : 'Semua marketplace'}</span>
                          {p.synced_products_count > 0 && (
                            <span className="inline-flex items-center gap-1 text-[11px] text-ink-3">
                              {p.synced_products_count} produk
                              <ChevronRight size={10} className={`transition-transform ${productDropdown === p.id ? 'rotate-90' : ''}`} />
                            </span>
                          )}
                        </div>
                        {p.keterangan && !p.keterangan.startsWith('Auto-sync dari') && <div className="text-xs text-ink-3 mt-0.5 truncate max-w-[260px]" title={p.keterangan}>{p.keterangan}</div>}
                      </td>
                      {activeTab === 'semua' && (
                        <td className="px-4 py-3 whitespace-nowrap">
                          <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-[6px] text-[11px] font-medium ${meta.color} ${meta.bg}`}>
                            <meta.Icon size={11} />{meta.label}
                          </span>
                        </td>
                      )}
                      <td className="px-4 py-3 whitespace-nowrap text-xs text-ink-2">
                        {fmtDateShort(p.mulai_at)} – {fmtDateShort(p.berakhir_at)}
                      </td>
                      {activeTab !== 'voucher' && (
                        <td className="px-4 py-3 whitespace-nowrap text-xs font-medium text-ink-2">
                          {p.tipe === 'voucher' ? (voucherLabel ?? '—') : fmtDiskon(p)}
                        </td>
                      )}
                      {activeTab === 'voucher' && (
                        <td className="px-4 py-3 whitespace-nowrap text-xs text-ink-2">
                          {voucherLabel ?? '—'}
                        </td>
                      )}
                      {(activeTab === 'campaign' || activeTab === 'semua') && (
                        <td className="px-4 py-3 whitespace-nowrap text-xs font-medium text-ink-2">
                          {p.tipe === 'campaign' ? `${p.komisi_pct ?? 10}%` : <span className="text-ink-3">—</span>}
                        </td>
                      )}
                      <td className="px-4 py-3 whitespace-nowrap">
                        <span className={`inline-flex items-center px-2 py-0.5 rounded-[6px] text-[11px] font-medium border ${sMeta.cls}`}>{sMeta.label}</span>
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">
                        <span className={`text-xs font-medium ${urgent ? 'text-danger' : p.status === 'berakhir' ? 'text-ink-3' : 'text-ink-2'}`}>
                          {sisaLabel(p)}
                        </span>
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap" onClick={e => e.stopPropagation()}>
                        <div className="flex items-center gap-1">
                          {isStaff && (
                            <>
                              <button onClick={() => openEditPromo(p)} className="p-1.5 rounded-[6px] hover:bg-bg-3 text-ink-3 hover:text-ink transition-colors" title="Edit"><Pencil size={13} /></button>
                              <button onClick={() => setDeletePromoTarget(p)} className="p-1.5 rounded-[6px] hover:bg-danger-bg text-ink-3 hover:text-danger transition-colors" title="Hapus"><Trash2 size={13} /></button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                    {productDropdown === p.id && (
                      <tr className="bg-bg-3/30">
                        <td colSpan={12} className="px-4 py-0">
                          <PromoProductDropdown promo={p} shopId={tiktokShopId} />
                        </td>
                      </tr>
                    )}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        </>)}
      </div>}

      {detailPromo && (
        <div ref={detailRef} className="scroll-mt-16">
        <CampaignDetailPanel
          promo={detailPromo}
          products={products}
          summary={summary}
          loading={loadingProducts}
          onClose={() => setDetailPromo(null)}
          onRefresh={() => qc.invalidateQueries({ queryKey: ['promo-products', detailPromo.id] })}
        />
        </div>
      )}

      {promoModal && (
        <PromoFormModal
          form={promoForm}
          setForm={setPromoForm}
          editing={!!editPromo}
          saving={createPromoMut.isPending || updatePromoMut.isPending}
          onClose={closePromoModal}
          onSubmit={submitPromo}
        />
      )}

      {deletePromoTarget && (
        <ConfirmDelete
          label={deletePromoTarget.nama}
          loading={deletePromoMut.isPending}
          onCancel={() => setDeletePromoTarget(null)}
          onConfirm={() => deletePromoMut.mutate(deletePromoTarget.id)}
        />
      )}
    </div>
  )
}

function CampaignDetailPanel({
  promo, products, summary, loading, onClose, onRefresh,
}: {
  promo: PromoRow
  products: PromoProduct[]
  summary: ReturnType<typeof Object.create> | undefined
  loading: boolean
  onClose: () => void
  onRefresh: () => void
}) {
  const qc = useQueryClient()
  const toast = useToast()
  const isStaff = useAuthStore((s) => s.isStaffOrAbove())

  const [editProduct, setEditProduct] = useState<PromoProduct | null>(null)
  const [deleteProductTarget, setDeleteProductTarget] = useState<PromoProduct | null>(null)
  const [showAddForm, setShowAddForm] = useState(false)
  const [expandedGroups, setExpandedGroups] = useState<Set<string>>(new Set())
  const [editGroup, setEditGroup] = useState<string | null>(null)

  function toggleGroup(name: string) {
    setExpandedGroups(prev => {
      const next = new Set(prev)
      next.has(name) ? next.delete(name) : next.add(name)
      return next
    })
  }

  const productGroups = (() => {
    const map = new Map<string, PromoProduct[]>()
    for (const p of products) {
      const key = p.nama_produk ?? p.seller_sku
      if (!map.has(key)) map.set(key, [])
      map.get(key)!.push(p)
    }
    return Array.from(map.entries()).map(([nama, items]) => ({ nama, items }))
  })()

  const invalidate = useCallback(() => {
    qc.invalidateQueries({ queryKey: ['promo-products', promo.id] })
  }, [qc, promo.id])

  const addBatchMut = useMutation({
    mutationFn: async (items: BatchAddItem[]) => {
      const results = await Promise.allSettled(
        items.map(item => addPromoProduct(promo.id, item))
      )
      const added  = results.filter(r => r.status === 'fulfilled').length
      const failed = results.filter(r => r.status === 'rejected').length
      if (added === 0) throw new Error('Semua SKU gagal ditambahkan')
      return { added, failed }
    },
    onSuccess: ({ added, failed }) => {
      invalidate()
      if (failed > 0) toast.warning(`${added} SKU ditambahkan, ${failed} sudah ada / gagal`)
      else toast.success(`${added} SKU berhasil ditambahkan`)
      setShowAddForm(false)
    },
    onError: (e: unknown) => { invalidate(); toast.error(extractMsg(e, 'Gagal menambahkan produk')) },
  })

  const updateMut = useMutation({
    mutationFn: ({ id, body }: { id: number; body: Partial<typeof EMPTY_PRODUCT_FORM> }) =>
      updatePromoProduct(promo.id, id, {
        harga_normal: body.harga_normal ? Number(body.harga_normal) : undefined,
        harga_promo:  body.harga_promo  ? Number(body.harga_promo)  : undefined,
        komisi_pct:   body.komisi_pct !== undefined ? body.komisi_pct : undefined,
        hpp:          body.hpp ?? undefined,
      }),
    onSuccess: () => { invalidate(); toast.success('Produk diperbarui'); setEditProduct(null) },
    onError: (e: unknown) => toast.error(extractMsg(e, 'Gagal memperbarui')),
  })

  const deleteMut = useMutation({
    mutationFn: (productId: number) => deletePromoProduct(promo.id, productId),
    onSuccess: () => { invalidate(); toast.success('Produk dihapus dari campaign'); setDeleteProductTarget(null) },
    onError: (e: unknown) => toast.error(extractMsg(e, 'Gagal menghapus')),
  })

  const groupEditMut = useMutation({
    mutationFn: async ({ items, data }: {
      items: PromoProduct[]
      data: { harga_normal: string; harga_promo: string; komisi_pct: string }
    }) => {
      const results = await Promise.allSettled(
        items.map(p => {
          const body: Parameters<typeof updatePromoProduct>[2] = {}
          if (data.harga_normal) body.harga_normal = Number(data.harga_normal)
          if (data.harga_promo)  body.harga_promo  = Number(data.harga_promo)
          if (data.komisi_pct)   body.komisi_pct   = Number(data.komisi_pct)
          return updatePromoProduct(promo.id, p.id, body)
        })
      )
      const successItems = items.filter((_, i) => results[i].status === 'fulfilled')
      const failedItems  = items
        .map((p, i) => {
          const r = results[i]
          return r.status === 'rejected'
            ? { sku: p.seller_sku, reason: extractMsg(r.reason, 'Server error') }
            : null
        })
        .filter((x): x is { sku: string; reason: string } => x !== null)
      if (successItems.length === 0) {
        // Semua gagal — gabungkan alasan unik supaya user tahu penyebab
        const reasons = Array.from(new Set(failedItems.map(f => f.reason))).slice(0, 3)
        throw new Error(`Semua update gagal: ${reasons.join('; ')}`)
      }
      return { success: successItems.length, failed: failedItems }
    },
    onSuccess: ({ success, failed }) => {
      invalidate()
      if (failed.length > 0) {
        const skuList = failed.slice(0, 5).map(f => f.sku).join(', ')
        const more = failed.length > 5 ? ` +${failed.length - 5} lainnya` : ''
        toast.warning(
          `${success} SKU diperbarui, ${failed.length} gagal: ${skuList}${more}`,
        )
      } else {
        toast.success(`${success} SKU berhasil diperbarui`)
      }
      setEditGroup(null)
    },
    onError: (e: unknown) => toast.error(extractMsg(e, 'Gagal bulk update')),
  })

  return (
    <div className="bg-bg-2 border border-border rounded-[10px] overflow-hidden fade-up">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-bg-3">
        <div className="flex items-center gap-3">
          <div className={`p-1.5 rounded-[8px] ${(TIPE_META[promo.tipe] ?? TIPE_FALLBACK).bg}`}>
            {(() => { const Meta = TIPE_META[promo.tipe] ?? TIPE_FALLBACK; return <Meta.Icon size={15} className={Meta.color} /> })()}
          </div>
          <div>
            <div className="font-medium text-ink text-sm">{promo.nama}</div>
            <div className="text-[11px] text-ink-3">{fmtDate(promo.mulai_at)} – {fmtDate(promo.berakhir_at)} · Komisi default {promo.komisi_pct ?? 10}%</div>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={onRefresh} className="p-1.5 rounded-[6px] hover:bg-border text-ink-3 hover:text-ink transition-colors" title="Refresh" aria-label="Refresh"><RefreshCw size={13} /></button>
          <button aria-label="Tutup" onClick={onClose} className="p-1.5 rounded-[6px] hover:bg-border text-ink-3 hover:text-ink transition-colors"><X size={14} /></button>
        </div>
      </div>

      <div className="p-5 space-y-4">
        {summary && summary.total > 0 && (
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
            {[
              { label: 'Total produk', value: summary.total, cls: 'text-ink' },
              { label: 'Untung',  value: summary.untung,  cls: 'text-success' },
              { label: 'Impas',   value: summary.impas,   cls: 'text-warning' },
              { label: 'Rugi',    value: summary.rugi,    cls: 'text-danger'  },
              { label: 'Rata-rata margin', value: summary.avg_margin != null ? `${summary.avg_margin}%` : '—', cls: summary.avg_margin != null && summary.avg_margin > 0 ? 'text-success' : 'text-danger' },
            ].map(s => (
              <div key={s.label} className="bg-bg-3 border border-border rounded-[8px] px-3 py-2 text-center">
                <div className="text-[11px] text-ink-3 mb-0.5">{s.label}</div>
                <div className={`text-lg font-medium tabular-nums ${s.cls}`}>{s.value}</div>
              </div>
            ))}
          </div>
        )}

        {promo.source === 'tiktok' && (promo.synced_products_count ?? 0) > 0 && (
          <SyncedTikTokProducts promoId={promo.id} />
        )}

        <div className="flex items-center justify-between">
          <h3 className="text-sm font-medium text-ink">Produk dalam Campaign</h3>
          {isStaff && (
            <Button size="sm" onClick={() => setShowAddForm(f => !f)}>
              <Plus size={13} className="mr-1" />{showAddForm ? 'Tutup Form' : 'Tambah Produk'}
            </Button>
          )}
        </div>

        {showAddForm && (
          <AddProductForm
            existingSkus={products.map(p => p.seller_sku)}
            campaignKomisi={promo.komisi_pct ?? 10}
            saving={addBatchMut.isPending}
            onSubmit={(items) => addBatchMut.mutate(items)}
            onCancel={() => setShowAddForm(false)}
          />
        )}

        {loading ? (
          <div className="py-8 text-center text-ink-3 text-sm">Memuat produk...</div>
        ) : products.length === 0 ? (
          <div className="py-8 text-center border border-dashed border-border rounded-[10px]">
            <Package size={28} className="mx-auto text-ink-3 mb-2" />
            <p className="text-sm text-ink-3">Belum ada produk. Klik "Tambah Produk" untuk mulai.</p>
          </div>
        ) : (
          <div className="overflow-x-auto rounded-[10px] border border-border">
            <table className="w-full text-sm">
              <thead>
                <tr className="bg-bg-3 border-b border-border">
                  {['Produk / SKU', 'Harga normal', 'Harga promo', 'Diskon', 'HPP', 'Net/unit', 'Laba/unit', 'Margin', 'Viabilitas', ''].map(h => (
                    <th key={h} className="px-3 py-2.5 text-left text-[11px] font-medium text-ink-3 whitespace-nowrap">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {productGroups.map(group => {
                  const isExpanded   = expandedGroups.has(group.nama)
                  const promoVals    = group.items.map(p => p.harga_promo)
                  const normalVals   = group.items.map(p => p.harga_normal)
                  const discVals     = group.items.map(p => p.diskon_pct)
                  const promoMin     = Math.min(...promoVals),  promoMax  = Math.max(...promoVals)
                  const normalMin    = Math.min(...normalVals), normalMax = Math.max(...normalVals)
                  const discMin      = Math.min(...discVals),   discMax   = Math.max(...discVals)
                  const margins      = group.items.map(p => p.margin_pct).filter((m): m is number => m != null)
                  const avgMargin    = margins.length > 0 ? +(margins.reduce((a, b) => a + b, 0) / margins.length).toFixed(2) : null
                  const statusCounts: Partial<Record<PromoProductStatus, number>> = {}
                  for (const p of group.items) statusCounts[p.status] = (statusCounts[p.status] ?? 0) + 1
                  const viabilityColor: Record<PromoProductStatus, string> = {
                    untung: 'text-success', impas: 'text-warning', rugi: 'text-danger', no_hpp: 'text-ink-3',
                  }

                  return (
                    <Fragment key={group.nama}>
                      <tr
                        className="bg-bg-3/60 hover:bg-bg-3 cursor-pointer"
                        onClick={() => toggleGroup(group.nama)}
                      >
                        <td className="px-3 py-2.5">
                          <div className="flex items-center gap-2">
                            <ChevronRight size={12} className={`text-ink-3 shrink-0 transition-transform ${isExpanded ? 'rotate-90' : ''}`} />
                            <span className="text-xs font-medium text-ink">{group.nama}</span>
                            <span className="text-[11px] bg-bg-2 border border-border px-1.5 py-0.5 rounded-[6px] text-ink-3 font-medium shrink-0">
                              {group.items.length} SKU
                            </span>
                          </div>
                        </td>
                        <td className="px-3 py-2.5 whitespace-nowrap text-xs text-ink-2">
                          {normalMin === normalMax ? fmtRp(normalMin) : `${fmtRp(normalMin)}–${fmtRp(normalMax)}`}
                        </td>
                        <td className="px-3 py-2.5 whitespace-nowrap text-xs font-medium text-ink">
                          {promoMin === promoMax ? fmtRp(promoMin) : `${fmtRp(promoMin)}–${fmtRp(promoMax)}`}
                        </td>
                        <td className="px-3 py-2.5 whitespace-nowrap">
                          <span className="text-xs font-medium text-danger">
                            {discMin === discMax ? `-${discMin}%` : `-${discMin}–${discMax}%`}
                          </span>
                        </td>
                        <td className="px-3 py-2.5 whitespace-nowrap text-xs text-ink-3">—</td>
                        <td className="px-3 py-2.5 whitespace-nowrap text-xs text-ink-3">—</td>
                        <td className="px-3 py-2.5 whitespace-nowrap text-xs text-ink-3">—</td>
                        <td className="px-3 py-2.5 whitespace-nowrap">
                          {avgMargin != null
                            ? <span className={`text-xs font-medium ${avgMargin >= 5 ? 'text-success' : avgMargin >= 0 ? 'text-warning' : 'text-danger'}`}>{avgMargin}%</span>
                            : <span className="text-xs text-ink-3">—</span>}
                        </td>
                        <td className="px-3 py-2.5 whitespace-nowrap">
                          <div className="flex flex-wrap gap-x-2">
                            {(Object.entries(statusCounts) as [PromoProductStatus, number][]).map(([s, n]) => (
                              <span key={s} className={`text-[11px] font-medium ${viabilityColor[s] ?? 'text-ink-3'}`}>
                                {n} {(VIABILITY_META[s] ?? VIABILITY_FALLBACK).label}
                              </span>
                            ))}
                          </div>
                        </td>
                        <td className="px-3 py-2.5">
                          {isStaff && (
                            <button
                              onClick={e => { e.stopPropagation(); setEditGroup(editGroup === group.nama ? null : group.nama); if (!isExpanded) toggleGroup(group.nama) }}
                              className="p-1 rounded hover:bg-bg-2 text-ink-3 hover:text-accent transition-colors"
                              title="Edit semua SKU"
                            >
                              <Pencil size={12} />
                            </button>
                          )}
                        </td>
                      </tr>

                      {editGroup === group.nama && (
                        <tr>
                          <td colSpan={10} className="px-4 py-3 bg-accent/5 border-l-2 border-l-accent">
                            <GroupBulkEditForm
                              group={group}
                              campaignKomisi={promo.komisi_pct ?? 10}
                              saving={groupEditMut.isPending}
                              onSave={(data) => groupEditMut.mutate({ items: group.items, data })}
                              onCancel={() => setEditGroup(null)}
                            />
                          </td>
                        </tr>
                      )}

                      {isExpanded && group.items.map(p => {
                        const vm = VIABILITY_META[p.status] ?? VIABILITY_FALLBACK
                        if (editProduct?.id === p.id) {
                          return (
                            <EditProductRow
                              key={p.id}
                              product={p}
                              campaignKomisi={promo.komisi_pct ?? 10}
                              saving={updateMut.isPending}
                              onSave={(data) => updateMut.mutate({ id: p.id, body: data })}
                              onCancel={() => setEditProduct(null)}
                            />
                          )
                        }
                        return (
                          <tr key={p.id} className="hover:bg-accent/5 transition-colors">
                            <td className="py-2 pl-9 pr-3">
                              <div className="font-medium text-ink text-xs">{p.seller_sku}</div>
                            </td>
                            <td className="px-3 py-2 whitespace-nowrap text-xs text-ink-2">{fmtRp(p.harga_normal)}</td>
                            <td className="px-3 py-2 whitespace-nowrap">
                              <div className="text-xs font-medium text-ink">{fmtRp(p.harga_promo)}</div>
                              <div className="text-[11px] text-ink-3 mt-0.5">
                                komisi {p.komisi_pct}%{p.komisi_override && <span className="text-accent ml-0.5">*</span>}
                              </div>
                            </td>
                            <td className="px-3 py-2 whitespace-nowrap">
                              <span className="text-xs font-medium text-danger">-{p.diskon_pct}%</span>
                            </td>
                            <td className="px-3 py-2 whitespace-nowrap text-xs text-ink-2">
                              {p.hpp != null ? fmtRp(p.hpp) : <span className="text-ink-3">—</span>}
                            </td>
                            <td className="px-3 py-2 whitespace-nowrap text-xs text-ink-2">{fmtRp(p.net_setelah_komisi)}</td>
                            <td className="px-3 py-2 whitespace-nowrap">
                              {p.laba_per_unit != null
                                ? <span className={`text-xs font-medium ${p.laba_per_unit >= 0 ? 'text-success' : 'text-danger'}`}>{fmtRp(p.laba_per_unit)}</span>
                                : <span className="text-xs text-ink-3">—</span>}
                            </td>
                            <td className="px-3 py-2 whitespace-nowrap">
                              {p.margin_pct != null
                                ? <span className={`text-xs font-medium ${p.margin_pct >= 5 ? 'text-success' : p.margin_pct >= 0 ? 'text-warning' : 'text-danger'}`}>{p.margin_pct}%</span>
                                : <span className="text-xs text-ink-3">—</span>}
                            </td>
                            <td className="px-3 py-2 whitespace-nowrap">
                              <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] text-[11px] font-medium border ${vm.cls}`}>
                                <vm.icon size={9} />{vm.label}
                              </span>
                            </td>
                            <td className="px-3 py-2 whitespace-nowrap">
                              {isStaff && (
                                <div className="flex gap-1">
                                  <button onClick={() => setEditProduct(p)} className="p-1 rounded hover:bg-bg-3 text-ink-3 hover:text-ink" title="Edit"><Pencil size={12} /></button>
                                  <button onClick={() => setDeleteProductTarget(p)} className="p-1 rounded hover:bg-danger-bg text-ink-3 hover:text-danger" title="Hapus"><Trash2 size={12} /></button>
                                </div>
                              )}
                            </td>
                          </tr>
                        )
                      })}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
            {products.some(p => p.komisi_override) && (
              <div className="px-4 py-2 border-t border-border text-[11px] text-ink-3">
                <span className="text-accent">*</span> Komisi di-override per-produk (beda dari default campaign)
              </div>
            )}
          </div>
        )}
      </div>

      {deleteProductTarget && (
        <ConfirmDelete
          label={`${deleteProductTarget.seller_sku} dari campaign ini`}
          loading={deleteMut.isPending}
          onCancel={() => setDeleteProductTarget(null)}
          onConfirm={() => deleteMut.mutate(deleteProductTarget.id)}
        />
      )}
    </div>
  )
}

function AddProductForm({
  existingSkus, campaignKomisi, saving, onSubmit, onCancel,
}: {
  existingSkus:   string[]
  campaignKomisi: number
  saving:         boolean
  onSubmit:       (items: BatchAddItem[]) => void
  onCancel:       () => void
}) {
  const [productSearch,    setProductSearch]    = useState('')
  const [showSuggestions,  setShowSuggestions]  = useState(false)
  const [selectedProduct,  setSelectedProduct]  = useState<string | null>(null)
  const [checkedSkus,      setCheckedSkus]      = useState<Set<string>>(new Set())
  const [hargaNormal,      setHargaNormal]      = useState('')
  const [hargaPromo,       setHargaPromo]       = useState('')
  const [komisiPct,        setKomisiPct]        = useState('')

  const { data: suggestions } = useQuery({
    queryKey: ['product-search', productSearch],
    queryFn:  () => searchProductNames(productSearch).then(r => r.data.items),
    enabled:  productSearch.length >= 2 && !selectedProduct,
    staleTime: 10_000,
  })

  const { data: skuItems } = useQuery({
    queryKey: ['product-skus', selectedProduct],
    queryFn:  () => getSkusByProduct(selectedProduct!).then(r => r.data.items as SKUWithHPP[]),
    enabled:  selectedProduct !== null,
    staleTime: 30_000,
  })

  useEffect(() => {
    if (!skuItems) return
    setCheckedSkus(new Set(
      skuItems.filter(s => !existingSkus.includes(s.seller_sku)).map(s => s.seller_sku)
    ))
  }, [skuItems, existingSkus])

  function selectProduct(name: string) {
    setSelectedProduct(name)
    setProductSearch(name)
    setShowSuggestions(false)
  }

  const selectedSkuItems = skuItems?.filter(s => checkedSkus.has(s.seller_sku)) ?? []
  const hppValues = selectedSkuItems.map(s => s.hpp).filter((h): h is number => h != null)
  const avgHpp = hppValues.length > 0 ? hppValues.reduce((a, b) => a + b, 0) / hppValues.length : null

  const hn     = Number(hargaNormal) || 0
  const hp     = Number(hargaPromo)  || 0
  const komisi = komisiPct ? Number(komisiPct) : campaignKomisi
  const net    = hp * (1 - komisi / 100)
  const laba   = avgHpp != null ? net - avgHpp : null
  const margin = laba != null && hp > 0 ? laba / hp * 100 : null
  const diskonPct = hn > 0 ? (hn - hp) / hn * 100 : 0
  const status: PromoProductStatus = laba == null ? 'no_hpp' : laba < 0 ? 'rugi' : (margin ?? 0) < 5 ? 'impas' : 'untung'
  const vm = VIABILITY_META[status] ?? VIABILITY_FALLBACK

  const canSubmit = selectedSkuItems.length > 0 && hn > 0 && hp > 0 && hp <= hn

  function handleSubmit() {
    onSubmit(selectedSkuItems.map(s => ({
      seller_sku:   s.seller_sku,
      nama_produk:  s.nama_produk,
      harga_normal: hn,
      harga_promo:  hp,
      komisi_pct:   komisiPct ? Number(komisiPct) : null,
      hpp:          s.hpp,
    })))
  }

  return (
    <div className="bg-bg-3 border border-border rounded-[10px] p-4 space-y-4">
      <div className="text-xs font-medium text-ink-2">Tambah produk ke campaign</div>

      <div className="relative">
        <label className="block text-[11px] font-medium text-ink-3 mb-1.5">Cari produk *</label>
        <div className="relative">
          <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3" />
          <input type="text" value={productSearch}
            onChange={e => { setProductSearch(e.target.value); setSelectedProduct(null); setCheckedSkus(new Set()); setShowSuggestions(true) }}
            onFocus={() => setShowSuggestions(true)}
            placeholder="Cari"
            className="w-full pl-7 pr-3 py-2 text-sm bg-bg-2 border border-border-2 text-ink rounded-[8px] focus:outline-none focus:border-accent"
          />
        </div>
        {showSuggestions && suggestions && suggestions.length > 0 && (
          <div className="absolute z-20 w-full mt-1 bg-bg-2 border border-border rounded-[8px] shadow-lg max-h-48 overflow-y-auto">
            {suggestions.map(name => (
              <button key={name} type="button"
                className="w-full px-3 py-2.5 text-left text-sm text-ink hover:bg-bg-3 transition-colors"
                onClick={() => selectProduct(name)}
              >{name}</button>
            ))}
          </div>
        )}
      </div>

      {skuItems && skuItems.length > 0 && (
        <div>
          <label className="block text-[11px] font-medium text-ink-3 mb-1.5">
            Pilih SKU <span className="normal-case font-normal text-accent">({checkedSkus.size} dipilih)</span>
          </label>
          <div className="space-y-1.5 max-h-52 overflow-y-auto pr-1">
            {skuItems.map(s => {
              const alreadyAdded = existingSkus.includes(s.seller_sku)
              const checked      = checkedSkus.has(s.seller_sku)
              return (
                <label key={s.seller_sku} className={`flex items-center gap-2.5 px-3 py-2 rounded-[8px] border transition-colors select-none ${
                  alreadyAdded
                    ? 'bg-bg-2 border-border opacity-50 cursor-not-allowed'
                    : checked
                    ? 'bg-accent/5 border-accent/30 cursor-pointer'
                    : 'bg-bg-2 border-border cursor-pointer hover:bg-bg-3'
                }`}>
                  <input type="checkbox" checked={checked && !alreadyAdded} disabled={alreadyAdded}
                    onChange={e => setCheckedSkus(prev => {
                      const next = new Set(prev)
                      e.target.checked ? next.add(s.seller_sku) : next.delete(s.seller_sku)
                      return next
                    })}
                    className="shrink-0"
                  />
                  <div className="flex-1 min-w-0">
                    <div className="text-xs font-medium text-ink">{s.seller_sku}</div>
                    {s.variasi && <div className="text-[11px] text-ink-3">{s.variasi}</div>}
                  </div>
                  <div className="text-[11px] text-ink-3 shrink-0">
                    {alreadyAdded
                      ? <span className="bg-bg-3 px-1.5 py-0.5 rounded text-[11px]">sudah ada</span>
                      : s.hpp != null ? `HPP ${fmtRp(s.hpp)}` : 'Tanpa HPP'
                    }
                  </div>
                </label>
              )
            })}
          </div>
        </div>
      )}

      {selectedProduct && (
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div>
            <label className="block text-[11px] font-medium text-ink-3 mb-1.5">Harga normal (Rp) *</label>
            <input type="number" min="0" step="100" value={hargaNormal}
              onChange={e => setHargaNormal(e.target.value)}
              placeholder="0"
              className="w-full px-3 py-2 text-sm bg-bg-2 border border-border-2 text-ink rounded-[8px] focus:outline-none focus:border-accent"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-ink-3 mb-1.5">
              Harga promo (Rp) *
              {diskonPct > 0 && <span className="ml-1.5 text-danger">−{diskonPct.toFixed(1)}%</span>}
            </label>
            <input type="number" min="0" step="100" value={hargaPromo}
              onChange={e => setHargaPromo(e.target.value)}
              placeholder="0"
              className="w-full px-3 py-2 text-sm bg-bg-2 border border-border-2 text-ink rounded-[8px] focus:outline-none focus:border-accent"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-ink-3 mb-1.5">
              Komisi % <span className="normal-case font-normal">(kosong = {campaignKomisi}%)</span>
            </label>
            <input type="number" min="0" max="100" step="0.5" value={komisiPct}
              onChange={e => setKomisiPct(e.target.value)}
              placeholder={`${campaignKomisi} (default)`}
              className="w-full px-3 py-2 text-sm bg-bg-2 border border-border-2 text-ink rounded-[8px] focus:outline-none focus:border-accent"
            />
          </div>
        </div>
      )}

      {hp > 0 && (
        <div className={`rounded-[8px] border p-3 ${vm.cls}`}>
          <div className="text-[11px] font-medium mb-2 opacity-70">
            Preview kalkulasi{hppValues.length > 1 ? ' (HPP rata-rata)' : ''}
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <CalcCell label="Net setelah komisi" value={fmtRp(net)} />
            <CalcCell label="HPP/unit"  value={avgHpp != null ? fmtRp(avgHpp) : '—'} />
            <CalcCell label="Laba/unit" value={laba != null ? fmtRp(laba) : '—'} bold />
            <CalcCell label="Margin"    value={margin != null ? `${margin.toFixed(1)}%` : '—'} bold />
          </div>
          <div className="mt-2 flex items-center gap-1.5">
            <vm.icon size={12} />
            <span className="text-xs font-medium">
              {status === 'untung' ? 'Harga ini menguntungkan' :
               status === 'impas'  ? 'Harga impas / margin tipis (<5%)' :
               status === 'rugi'   ? 'Harga ini merugi, pertimbangkan naikkan harga promo' :
               'Masukkan HPP untuk melihat viabilitas'}
            </span>
          </div>
        </div>
      )}

      <div className="flex justify-end gap-2">
        <Button variant="outline" size="sm" onClick={onCancel}>Batal</Button>
        <Button size="sm" loading={saving} disabled={!canSubmit} onClick={handleSubmit}>
          Tambah {checkedSkus.size > 1 ? `${checkedSkus.size} SKU` : 'Produk'}
        </Button>
      </div>
    </div>
  )
}

function GroupBulkEditForm({
  group, campaignKomisi, saving, onSave, onCancel,
}: {
  group: { nama: string; items: PromoProduct[] }
  campaignKomisi: number
  saving: boolean
  onSave: (data: { harga_normal: string; harga_promo: string; komisi_pct: string }) => void
  onCancel: () => void
}) {
  const [hargaNormal, setHargaNormal] = useState('')
  const [hargaPromo,  setHargaPromo]  = useState('')
  const [komisiPct,   setKomisiPct]   = useState('')

  const promoVals  = group.items.map(p => p.harga_promo)
  const normalVals = group.items.map(p => p.harga_normal)
  const promoMin   = Math.min(...promoVals),  promoMax  = Math.max(...promoVals)
  const normalMin  = Math.min(...normalVals), normalMax = Math.max(...normalVals)

  const canSave = !!(hargaNormal || hargaPromo || komisiPct) &&
    (!hargaPromo || !hargaNormal || Number(hargaPromo) <= Number(hargaNormal))

  return (
    <div className="space-y-2">
      <div className="text-[11px] font-medium text-accent">
        Edit semua {group.items.length} SKU, {group.nama}
      </div>
      <div className="flex items-end gap-3 flex-wrap">
        <div>
          <label className="block text-[11px] font-medium text-ink-3 mb-1">
            Harga Normal (Rp)
            <span className="normal-case font-normal ml-1 text-ink-3">
              saat ini: {normalMin === normalMax ? fmtRp(normalMin) : `${fmtRp(normalMin)}–${fmtRp(normalMax)}`}
            </span>
          </label>
          <input type="number" min="0" step="100" value={hargaNormal}
            onChange={e => setHargaNormal(e.target.value)}
            placeholder="kosong = tidak berubah"
            className="w-44 px-2.5 py-1.5 text-xs bg-bg-2 border border-border-2 text-ink rounded-[7px] focus:outline-none focus:border-accent"
          />
        </div>
        <div>
          <label className="block text-[11px] font-medium text-ink-3 mb-1">
            Harga Promo (Rp)
            <span className="normal-case font-normal ml-1 text-ink-3">
              saat ini: {promoMin === promoMax ? fmtRp(promoMin) : `${fmtRp(promoMin)}–${fmtRp(promoMax)}`}
            </span>
          </label>
          <input type="number" min="0" step="100" value={hargaPromo}
            onChange={e => setHargaPromo(e.target.value)}
            placeholder="kosong = tidak berubah"
            className="w-44 px-2.5 py-1.5 text-xs bg-bg-2 border border-border-2 text-ink rounded-[7px] focus:outline-none focus:border-accent"
          />
        </div>
        <div>
          <label className="block text-[11px] font-medium text-ink-3 mb-1">
            Komisi % <span className="normal-case font-normal text-ink-3">(kosong = tidak berubah, 0 = reset default {campaignKomisi}%)</span>
          </label>
          <input type="number" min="0" max="100" step="0.5" value={komisiPct}
            onChange={e => setKomisiPct(e.target.value)}
            placeholder="kosong = tidak berubah"
            className="w-36 px-2.5 py-1.5 text-xs bg-bg-2 border border-border-2 text-ink rounded-[7px] focus:outline-none focus:border-accent"
          />
        </div>
        <div className="flex gap-2 pb-0.5">
          <Button size="sm" loading={saving} disabled={!canSave}
            onClick={() => onSave({ harga_normal: hargaNormal, harga_promo: hargaPromo, komisi_pct: komisiPct })}>
            Terapkan ke {group.items.length} SKU
          </Button>
          <Button size="sm" variant="outline" onClick={onCancel}>Batal</Button>
        </div>
      </div>
      {hargaPromo && hargaNormal && Number(hargaPromo) > Number(hargaNormal) && (
        <p className="text-[11px] text-danger">Harga promo tidak boleh lebih tinggi dari harga normal</p>
      )}
    </div>
  )
}

function CalcCell({ label, value, bold }: { label: string; value: string; bold?: boolean }) {
  return (
    <div>
      <div className="text-[11px] opacity-60 mb-0.5">{label}</div>
      <div className={`text-sm ${bold ? 'font-medium' : 'font-medium'}`}>{value}</div>
    </div>
  )
}

function EditProductRow({
  product, campaignKomisi, saving, onSave, onCancel,
}: {
  product: PromoProduct
  campaignKomisi: number
  saving: boolean
  onSave: (data: Partial<typeof EMPTY_PRODUCT_FORM>) => void
  onCancel: () => void
}) {
  const [hargaNormal, setHargaNormal] = useState(String(product.harga_normal))
  const [hargaPromo,  setHargaPromo]  = useState(String(product.harga_promo))
  const [komisiPct,   setKomisiPct]   = useState(product.komisi_override ? String(product.komisi_pct) : '')
  const [hpp,         setHpp]         = useState(product.hpp != null ? String(product.hpp) : '')

  const komisiEff  = komisiPct ? Number(komisiPct) : campaignKomisi
  const net        = Number(hargaPromo) * (1 - komisiEff / 100)
  const hppNum     = hpp ? Number(hpp) : null
  const laba       = hppNum != null ? net - hppNum : null
  const margin     = laba != null && Number(hargaPromo) > 0 ? laba / Number(hargaPromo) * 100 : null
  const status: PromoProductStatus = laba == null ? 'no_hpp' : laba < 0 ? 'rugi' : (margin ?? 0) < 5 ? 'impas' : 'untung'
  const vm = VIABILITY_META[status] ?? VIABILITY_FALLBACK

  return (
    <tr className="bg-accent/5 border-l-2 border-l-accent">
      <td className="px-3 py-2">
        <div className="text-xs font-medium text-ink">{product.seller_sku}</div>
        {product.nama_produk && <div className="text-[11px] text-ink-3">{product.nama_produk}</div>}
      </td>
      <td className="px-3 py-2"><input type="number" value={hargaNormal} onChange={e => setHargaNormal(e.target.value)} className="w-24 px-2 py-1 text-xs bg-bg-2 border border-border-2 rounded-[6px] text-ink" /></td>
      <td className="px-3 py-2">
        <input type="number" value={hargaPromo} onChange={e => setHargaPromo(e.target.value)} className="w-24 px-2 py-1 text-xs bg-bg-2 border border-border-2 rounded-[6px] text-ink" />
        <div className="flex items-center gap-1 mt-1">
          <span className="text-[11px] text-ink-3">komisi</span>
          <input type="number" value={komisiPct} onChange={e => setKomisiPct(e.target.value)} placeholder={`${campaignKomisi}`} className="w-12 px-1.5 py-0.5 text-[11px] bg-bg-2 border border-border-2 rounded-[5px] text-ink" />
          <span className="text-[11px] text-ink-3">%</span>
        </div>
      </td>
      <td className="px-3 py-2 text-xs text-danger">
        {Number(hargaNormal) > 0 ? `-${((Number(hargaNormal) - Number(hargaPromo)) / Number(hargaNormal) * 100).toFixed(1)}%` : '—'}
      </td>
      <td className="px-3 py-2"><input type="number" value={hpp} onChange={e => setHpp(e.target.value)} className="w-24 px-2 py-1 text-xs bg-bg-2 border border-border-2 rounded-[6px] text-ink" /></td>
      <td className="px-3 py-2 text-xs text-ink-2">{fmtRp(net)}</td>
      <td className="px-3 py-2">
        {laba != null ? <span className={`text-xs font-medium ${laba >= 0 ? 'text-success' : 'text-danger'}`}>{fmtRp(laba)}</span> : <span className="text-xs text-ink-3">—</span>}
      </td>
      <td className="px-3 py-2">
        {margin != null ? <span className={`text-xs font-medium ${margin >= 5 ? 'text-success' : margin >= 0 ? 'text-warning' : 'text-danger'}`}>{margin.toFixed(1)}%</span> : <span className="text-xs text-ink-3">—</span>}
      </td>
      <td className="px-3 py-2">
        <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] text-[11px] font-medium border ${vm.cls}`}>
          <vm.icon size={9} />{vm.label}
        </span>
      </td>
      <td className="px-3 py-2">
        <div className="flex gap-1">
          <button disabled={saving} onClick={() => onSave({ harga_normal: Number(hargaNormal), harga_promo: Number(hargaPromo), komisi_pct: komisiPct ? Number(komisiPct) : null, hpp: hpp ? Number(hpp) : null })}
            className="px-2 py-1 text-[11px] font-medium bg-accent text-white rounded-[5px] disabled:opacity-50">
            {saving ? '…' : 'OK'}
          </button>
          <button onClick={onCancel} className="px-2 py-1 text-[11px] text-ink-3 hover:text-ink rounded-[5px] hover:bg-border"><X size={14} strokeWidth={1.5} /></button>
        </div>
      </td>
    </tr>
  )
}

function PromoFormModal({
  form, setForm, editing, saving, onClose, onSubmit,
}: {
  form: typeof EMPTY_PROMO_FORM
  setForm: React.Dispatch<React.SetStateAction<typeof EMPTY_PROMO_FORM>>
  editing: boolean
  saving: boolean
  onClose: () => void
  onSubmit: () => void
}) {
  const tipe = form.tipe

  const [pctMode,     setPctMode]     = useState<'tetap' | 'range'>(form.diskon_pct_max     != null ? 'range' : 'tetap')
  const [nominalMode, setNominalMode] = useState<'tetap' | 'range'>(form.diskon_nominal_max != null ? 'range' : 'tetap')

  const switchPctMode = (mode: 'tetap' | 'range') => {
    setPctMode(mode)
    if (mode === 'tetap') setForm(f => ({ ...f, diskon_pct_max: null }))
  }
  const switchNominalMode = (mode: 'tetap' | 'range') => {
    setNominalMode(mode)
    if (mode === 'tetap') setForm(f => ({ ...f, diskon_nominal_max: null }))
  }

  const mktForFee = form.marketplace ?? 'tiktok'
  const { data: feeData } = useQuery({
    queryKey: ['fee-defaults', mktForFee],
    queryFn:  () => getFeeDefaults(mktForFee).then(r => r.data),
    staleTime: 5 * 60_000,
    enabled:  tipe === 'campaign',
  })

  // Auto-set komisi default dari fee aktual marketplace HANYA SEKALI per sesi
  // modal. Tanpa guard ini, user yg switch tipe campaign→other→campaign akan
  // kehilangan input manualnya karena effect re-fire dan override.
  const komisiAutoSetRef = useRef(false)
  useEffect(() => {
    if (
      tipe === 'campaign' &&
      !editing &&
      feeData &&
      !feeData.is_fallback &&
      feeData.platform_commission_pct > 0 &&
      !komisiAutoSetRef.current
    ) {
      setForm(f => ({ ...f, komisi_pct: +feeData.platform_commission_pct.toFixed(1) }))
      komisiAutoSetRef.current = true
    }
  }, [feeData, editing, tipe, setForm])

  const tipeMeta = TIPE_META[tipe] ?? TIPE_FALLBACK

  const canSubmit = !!form.nama && !!form.mulai_at && !!form.berakhir_at &&
    (tipe !== 'voucher' || (form.diskon_nominal != null && form.diskon_nominal > 0))

  return (
    <Lapisan className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50">
      <div className="w-full max-w-lg bg-bg-2 border border-border rounded-[12px] shadow-xl overflow-hidden">
        <div className="flex items-center justify-between px-5 py-4 border-b border-border">
          <div className="flex items-center gap-2.5">
            <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[6px] text-[11px] font-medium ${tipeMeta.color} ${tipeMeta.bg}`}>
              <tipeMeta.Icon size={11} />{tipeMeta.label}
            </span>
            <h2 className="font-medium text-ink">{editing ? 'Edit Promo' : 'Tambah Promo'}</h2>
          </div>
          <button aria-label="Tutup" onClick={onClose} className="text-ink-3 hover:text-ink"><X size={18} /></button>
        </div>

        <div className="p-5 space-y-4 max-h-[72vh] overflow-y-auto">
          <div>
            <label className="block text-[11px] font-medium text-ink-3 mb-1.5">Nama promo *</label>
            <input type="text" value={form.nama} onChange={e => setForm(f => ({ ...f, nama: e.target.value }))}
              placeholder={
                tipe === 'diskon'     ? 'contoh: Diskon Akhir Tahun'   :
                tipe === 'flash_sale' ? 'contoh: Flash Sale 12.12'     :
                tipe === 'campaign'   ? 'contoh: Campaign Double 12'   :
                                        'contoh: Voucher Hemat 4rb'
              }
              className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[8px] focus:outline-none focus:border-accent" />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] font-medium text-ink-3 mb-1.5">Tipe *</label>
              <select value={form.tipe} onChange={e => setForm(f => ({ ...f, tipe: e.target.value as PromoTipe }))}
                className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[8px]">
                {Object.entries(TIPE_META).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-medium text-ink-3 mb-1.5">Marketplace</label>
              <select value={form.marketplace ?? ''} onChange={e => setForm(f => ({ ...f, marketplace: e.target.value || null }))}
                className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[8px]">
                <option value="">Semua</option>
                {MARKETPLACES.map(m => <option key={m.value} value={m.value}>{m.label}</option>)}
              </select>
            </div>
          </div>

          {tipe === 'campaign' && (
            <div>
              <label className="block text-[11px] font-medium text-ink-3 mb-1.5">
                Komisi default campaign (%) <span className="normal-case font-normal text-ink-3">— bisa di-override per produk</span>
              </label>
              <div className="flex items-center gap-3 flex-wrap">
                <input type="number" min="0" max="100" step="0.5" value={form.komisi_pct}
                  onChange={e => setForm(f => ({ ...f, komisi_pct: Number(e.target.value) }))}
                  className="w-28 px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[8px]" />
                {feeData && (
                  <div className="text-[11px] text-ink-3 leading-snug">
                    {feeData.is_fallback
                      ? <span className="text-warning">Belum ada data penjualan, pakai estimasi</span>
                      : <>
                          Rata-rata aktual {feeData.bulan}:{' '}
                          <button type="button"
                            className="text-accent font-medium hover:underline"
                            onClick={() => setForm(f => ({ ...f, komisi_pct: +feeData.platform_commission_pct.toFixed(1) }))}
                          >
                            {feeData.platform_commission_pct.toFixed(1)}%
                          </button>
                          <span className="ml-1 text-ink-3">(klik untuk pakai)</span>
                        </>
                    }
                  </div>
                )}
              </div>
            </div>
          )}

          {(tipe === 'diskon' || tipe === 'flash_sale' || tipe === 'campaign') && (
            <div className="rounded-[8px] border border-border-2 bg-bg-3 p-3 space-y-2">
              <div className="flex items-center justify-between">
                <label className="text-[11px] font-medium text-ink-3">
                  Diskon %{tipe === 'campaign' ? <span className="normal-case font-normal ml-1">(info)</span> : null}
                </label>
                <div className="flex rounded-[6px] overflow-hidden border border-border-2 text-[11px]">
                  {(['tetap', 'range'] as const).map(m => (
                    <button key={m} type="button"
                      onClick={() => switchPctMode(m)}
                      className={`px-2.5 py-1 font-medium transition-colors ${pctMode === m ? 'bg-accent text-white' : 'bg-bg-2 text-ink-3 hover:text-ink'}`}>
                      {m === 'tetap' ? 'Tetap' : 'Range'}
                    </button>
                  ))}
                </div>
              </div>
              {pctMode === 'tetap' ? (
                <input type="number" min="0" max="100" step="0.5" value={form.diskon_pct ?? ''}
                  onChange={e => setForm(f => ({ ...f, diskon_pct: e.target.value ? Number(e.target.value) : null }))}
                  placeholder="contoh: 20" className="w-full px-3 py-2 text-sm bg-bg-2 border border-border-2 text-ink rounded-[6px]" />
              ) : (
                <div className="flex items-center gap-2">
                  <input type="number" min="0" max="100" step="0.5" value={form.diskon_pct ?? ''}
                    onChange={e => setForm(f => ({ ...f, diskon_pct: e.target.value ? Number(e.target.value) : null }))}
                    placeholder="min %" className="flex-1 px-3 py-2 text-sm bg-bg-2 border border-border-2 text-ink rounded-[6px]" />
                  <span className="text-ink-3 text-sm">–</span>
                  <input type="number" min="0" max="100" step="0.5" value={form.diskon_pct_max ?? ''}
                    onChange={e => setForm(f => ({ ...f, diskon_pct_max: e.target.value ? Number(e.target.value) : null }))}
                    placeholder="maks %" className="flex-1 px-3 py-2 text-sm bg-bg-2 border border-border-2 text-ink rounded-[6px]" />
                </div>
              )}
            </div>
          )}

          {(tipe === 'diskon' || tipe === 'flash_sale') && (
            <div className="rounded-[8px] border border-border-2 bg-bg-3 p-3 space-y-2">
              <div className="flex items-center justify-between">
                <label className="text-[11px] font-medium text-ink-3">Diskon nominal (Rp)</label>
                <div className="flex rounded-[6px] overflow-hidden border border-border-2 text-[11px]">
                  {(['tetap', 'range'] as const).map(m => (
                    <button key={m} type="button"
                      onClick={() => switchNominalMode(m)}
                      className={`px-2.5 py-1 font-medium transition-colors ${nominalMode === m ? 'bg-accent text-white' : 'bg-bg-2 text-ink-3 hover:text-ink'}`}>
                      {m === 'tetap' ? 'Tetap' : 'Range'}
                    </button>
                  ))}
                </div>
              </div>
              {nominalMode === 'tetap' ? (
                <input type="number" min="0" step="1000" value={form.diskon_nominal ?? ''}
                  onChange={e => setForm(f => ({ ...f, diskon_nominal: e.target.value ? Number(e.target.value) : null }))}
                  placeholder="contoh: 10000" className="w-full px-3 py-2 text-sm bg-bg-2 border border-border-2 text-ink rounded-[6px]" />
              ) : (
                <div className="flex items-center gap-2">
                  <input type="number" min="0" step="1000" value={form.diskon_nominal ?? ''}
                    onChange={e => setForm(f => ({ ...f, diskon_nominal: e.target.value ? Number(e.target.value) : null }))}
                    placeholder="min Rp" className="flex-1 px-3 py-2 text-sm bg-bg-2 border border-border-2 text-ink rounded-[6px]" />
                  <span className="text-ink-3 text-sm">–</span>
                  <input type="number" min="0" step="1000" value={form.diskon_nominal_max ?? ''}
                    onChange={e => setForm(f => ({ ...f, diskon_nominal_max: e.target.value ? Number(e.target.value) : null }))}
                    placeholder="maks Rp" className="flex-1 px-3 py-2 text-sm bg-bg-2 border border-border-2 text-ink rounded-[6px]" />
                </div>
              )}
            </div>
          )}

          {tipe === 'voucher' && (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-medium text-ink-3 mb-1.5">
                    Potongan voucher (Rp) *
                  </label>
                  <input type="number" min="0" step="500" value={form.diskon_nominal ?? ''}
                    onChange={e => setForm(f => ({ ...f, diskon_nominal: e.target.value ? Number(e.target.value) : null }))}
                    placeholder="contoh: 4000"
                    className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[8px] focus:outline-none focus:border-accent" />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-ink-3 mb-1.5">
                    Min. belanja (Rp)
                  </label>
                  <input type="number" min="0" step="1000" value={form.min_belanja ?? ''}
                    onChange={e => setForm(f => ({ ...f, min_belanja: e.target.value ? Number(e.target.value) : null }))}
                    placeholder="contoh: 200000"
                    className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[8px] focus:outline-none focus:border-accent" />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-medium text-ink-3 mb-1.5">
                    Kuota penggunaan
                  </label>
                  <input type="number" min="1" step="1" value={form.kuota_penggunaan ?? ''}
                    onChange={e => setForm(f => ({ ...f, kuota_penggunaan: e.target.value ? Number(e.target.value) : null }))}
                    placeholder="kosong = tak terbatas"
                    className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[8px] focus:outline-none focus:border-accent" />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-ink-3 mb-1.5">
                    Batas klaim / user
                  </label>
                  <input type="number" min="1" step="1" value={form.batas_klaim_per_user ?? ''}
                    onChange={e => setForm(f => ({ ...f, batas_klaim_per_user: e.target.value ? Number(e.target.value) : null }))}
                    placeholder="kosong = tak terbatas"
                    className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[8px] focus:outline-none focus:border-accent" />
                </div>
              </div>
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] font-medium text-ink-3 mb-1.5">Mulai *</label>
              <input type="datetime-local" value={form.mulai_at} onChange={e => setForm(f => ({ ...f, mulai_at: e.target.value }))}
                className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[8px]" />
            </div>
            <div>
              <label className="block text-[11px] font-medium text-ink-3 mb-1.5">Berakhir *</label>
              <input type="datetime-local" value={form.berakhir_at} onChange={e => setForm(f => ({ ...f, berakhir_at: e.target.value }))}
                className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[8px]" />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] font-medium text-ink-3 mb-1.5">Notifikasi H- sebelum berakhir</label>
              <input type="number" min="0" max="30" value={form.notif_hari_sebelum}
                onChange={e => setForm(f => ({ ...f, notif_hari_sebelum: Number(e.target.value) }))}
                className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[8px]" />
            </div>
            <div>
              <label className="block text-[11px] font-medium text-ink-3 mb-1.5">Keterangan</label>
              <input type="text" value={form.keterangan ?? ''} onChange={e => setForm(f => ({ ...f, keterangan: e.target.value || null }))}
                className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[8px]" />
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <button type="button" onClick={() => setForm(f => ({ ...f, is_active: !f.is_active }))}
              className={`relative w-10 h-5 rounded-full transition-colors flex-shrink-0 ${form.is_active ? 'bg-success' : 'bg-border-2'}`}>
              <span className={`absolute top-0.5 left-0.5 w-4 h-4 rounded-full bg-white shadow transition-transform ${form.is_active ? 'translate-x-5' : 'translate-x-0'}`} />
            </button>
            <span className="text-sm text-ink-2">Promo aktif</span>
          </div>
        </div>

        <div className="flex items-center justify-end gap-2.5 px-5 py-3.5 border-t border-border bg-bg-3">
          <Button variant="outline" onClick={onClose} disabled={saving}>Batal</Button>
          <Button onClick={onSubmit} loading={saving} disabled={!canSubmit}>
            {editing ? 'Simpan Perubahan' : 'Tambah Promo'}
          </Button>
        </div>
      </div>
    </Lapisan>
  )
}

function ConfirmDelete({ label, loading, onCancel, onConfirm }: {
  label: string; loading: boolean; onCancel: () => void; onConfirm: () => void
}) {
  return (
    <Lapisan className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50">
      <div className="w-full max-w-sm bg-bg-2 border border-border rounded-[12px] shadow-xl p-5">
        <h3 className="font-medium text-ink mb-2">Konfirmasi Hapus</h3>
        <p className="text-sm text-ink-2 mb-4">Yakin hapus <strong>{label}</strong>? Aksi ini tidak bisa dibatalkan.</p>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onCancel}>Batal</Button>
          <Button variant="danger" loading={loading} onClick={onConfirm}>Hapus</Button>
        </div>
      </div>
    </Lapisan>
  )
}

function PromoProductDropdown({ promo, shopId }: { promo: PromoRow; shopId: string | null }) {
  const toast = useToast()
  const qc = useQueryClient()
  const { data, isLoading } = useQuery({
    queryKey: ['promo-campaign-rows', promo.id],
    queryFn:  () => getCampaignRows(promo.id).then(r => r.data),
    staleTime: 5 * 60 * 1000,
  })
  const rows: CampaignRow[] = data?.rows ?? []
  const [terbuka, setTerbuka] = useState<Set<string>>(new Set())
  const grup: { nama: string; rows: CampaignRow[] }[] = []
  for (const r of rows) {
    const nama = r.product_name || r.seller_sku || '(tanpa nama)'
    const g = grup.find(x => x.nama === nama)
    if (g) g.rows.push(r); else grup.push({ nama, rows: [r] })
  }

  // Edit harga hanya utk promo Diskon TikTok yg ter-sync + shop terhubung
  const canEdit = promo.source === 'tiktok' && !!promo.external_id && promo.tipe === 'diskon' && !!shopId

  const [editMode, setEditMode] = useState(false)
  const [prices, setPrices] = useState<Record<string, number>>({})
  const [preview, setPreview] = useState<PromoPriceUpdatePreviewResponse | null>(null)
  const [busy, setBusy] = useState(false)

  const startEdit = () => {
    const init: Record<string, number> = {}
    for (const r of rows) if (r.seller_sku && r.campaign_price != null) init[r.seller_sku] = r.campaign_price
    setPrices(init); setPreview(null); setEditMode(true)
  }
  const cancelEdit = () => { setEditMode(false); setPreview(null) }

  async function runPreview() {
    const changes = rows
      .filter(r => r.seller_sku && prices[r.seller_sku] > 0 && prices[r.seller_sku] !== r.campaign_price)
      .map(r => ({ seller_sku: r.seller_sku as string, new_price: prices[r.seller_sku as string] }))
    if (changes.length === 0) { toast.error('Tak ada perubahan harga'); return }
    setBusy(true)
    try {
      const res = await previewPromoPriceUpdate(shopId!, promo.external_id!, changes)
      setPreview(res.data)
      if (res.data.errors?.length) toast.error(res.data.errors[0])
    } catch (e) {
      toast.error(detailGalat(e, 'Preview gagal'))
    } finally { setBusy(false) }
  }

  async function runExecute() {
    if (!preview?.confirmation_token) return
    if (!window.confirm(`Terapkan ${preview.meta?.valid ?? 0} perubahan harga ke TikTok Shop sekarang? Ini mengubah harga promo asli.`)) return
    setBusy(true)
    try {
      const res = await executePromoPriceUpdate(shopId!, preview.confirmation_token)
      const ok = res.data?.status === 'ok'
      if (ok) {
        toast.success('Harga promo ter-update di TikTok. Sinkron otomatis berjalan.')
        setEditMode(false); setPreview(null)
        setTimeout(() => qc.invalidateQueries({ queryKey: ['promo-campaign-rows', promo.id] }), 1500)
      } else {
        toast.error('TikTok menolak: ' + (res.data?.error ?? 'lihat audit log'))
      }
    } catch (e) {
      toast.error(detailGalat(e, 'Execute gagal'))
    } finally { setBusy(false) }
  }

  if (isLoading) return <div className="py-4 text-center text-ink-3 text-xs">Memuat produk…</div>
  if (rows.length === 0) return <div className="py-4 text-center text-ink-3 text-xs">Produk tidak ter-resolve (mungkin sudah nonaktif/terhapus di katalog).</div>

  const previewBySku: Record<string, PromoPriceUpdatePreviewResponse['items'][0]> = {}
  for (const it of preview?.items ?? []) previewBySku[it.seller_sku] = it

  return (
    <div className="py-2">
      {canEdit && (
        <div className="flex items-center justify-between px-3 pb-2">
          <span className="text-[11px] text-ink-3">{editMode ? 'Ubah harga promo lalu Preview → Terapkan ke TikTok' : 'Harga promo aktif (Diskon Tetap)'}</span>
          {!editMode
            ? <button onClick={startEdit} className="text-[11px] font-medium text-accent hover:underline">Edit harga di TikTok</button>
            : <button onClick={cancelEdit} className="text-[11px] text-ink-3 hover:text-ink">Batal</button>}
        </div>
      )}
      <div className="max-h-[320px] overflow-y-auto">
        <table className="w-full text-xs">
          <thead className="sticky top-0 bg-bg-3">
            <tr className="text-left text-ink-3 text-[11px]">
              <th className="px-3 py-1.5 font-medium">Produk</th>
              <th className="px-3 py-1.5 font-medium text-right">Harga promo</th>
              {editMode && <th className="px-3 py-1.5 font-medium text-right">Harga baru</th>}
              <th className="px-3 py-1.5 font-medium text-right">Stok</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border/60">
            {grup.map(g => {
              const buka = editMode || terbuka.has(g.nama)
              const harga = g.rows.map(r => r.campaign_price).filter((h): h is number => h != null)
              const lo = harga.length ? Math.min(...harga) : null
              const hi = harga.length ? Math.max(...harga) : null
              const stok = g.rows.reduce((t, r) => t + (r.stock ?? 0), 0)
              return (
                <Fragment key={g.nama}>
                  <tr className="cursor-pointer hover:bg-bg-2/40"
                    onClick={() => setTerbuka(t => { const n = new Set(t); if (n.has(g.nama)) n.delete(g.nama); else n.add(g.nama); return n })}>
                    <td className="px-3 py-2">
                      <div className="flex items-center gap-2">
                        <ChevronRight size={12} className={`shrink-0 text-ink-3 transition-transform ${buka ? 'rotate-90' : ''}`} />
                        <span className="text-ink font-medium line-clamp-1">{g.nama}</span>
                        <span className="shrink-0 text-[11px] text-ink-3">{g.rows.length} varian</span>
                      </div>
                    </td>
                    <td className="px-3 py-2 text-right font-medium text-ink whitespace-nowrap">
                      {lo == null ? '—' : lo === hi ? fmtRp(lo) : `${fmtRp(lo)} – ${fmtRp(hi as number)}`}
                    </td>
                    {editMode && <td />}
                    <td className={`px-3 py-2 text-right ${stok > 0 ? 'text-ink-2' : 'text-danger'}`}>{stok}</td>
                  </tr>
                  {buka && g.rows.map((r, i) => {
                    const sku = r.seller_sku ?? ''
                    const pv = previewBySku[sku]
                    return (
                      <tr key={(r.tiktok_sku_id ?? '') + i} className="bg-bg-3/30">
                        <td className="py-1.5 pl-9 pr-3">
                          <div className="text-ink-2">{sku || '(tanpa SKU)'}</div>
                          {pv?.issues?.length ? <div className="text-[11px] text-danger">{pv.issues[0]}</div> : null}
                        </td>
                        <td className="px-3 py-1.5 text-right text-ink-2 whitespace-nowrap">{r.campaign_price != null ? fmtRp(r.campaign_price) : '—'}</td>
                        {editMode && (
                          <td className="px-3 py-1.5 text-right">
                            <input type="number" value={prices[sku] ?? ''} disabled={!sku}
                              onChange={e => setPrices(p => ({ ...p, [sku]: Number(e.target.value) }))}
                              className="w-24 px-2 py-1 text-right rounded-[6px] bg-bg-2 border border-border text-xs text-ink focus:outline-none focus:border-accent" />
                          </td>
                        )}
                        <td className={`px-3 py-1.5 text-right ${r.stock > 0 ? 'text-ink-2' : 'text-danger'}`}>{r.stock}</td>
                      </tr>
                    )
                  })}
                </Fragment>
              )
            })}
          </tbody>
        </table>
      </div>

      {editMode && (
        <div className="px-3 pt-2 flex items-center justify-end gap-2">
          {preview?.warnings?.map((w, i) => <span key={i} className="text-[11px] text-warning mr-auto">{w}</span>)}
          {!preview || preview.errors.length > 0
            ? <Button size="sm" onClick={runPreview} disabled={busy}>{busy ? 'Memproses…' : 'Preview'}</Button>
            : <>
                <button onClick={() => setPreview(null)} className="text-[11px] text-ink-3 hover:text-ink">Ubah lagi</button>
                <Button size="sm" onClick={runExecute} disabled={busy || !preview.ready_to_execute}>
                  {busy ? 'Mengirim…' : `Terapkan ke TikTok (${preview.meta?.valid ?? 0})`}
                </Button>
              </>}
        </div>
      )}
    </div>
  )
}

function SyncedTikTokProducts({ promoId }: { promoId: number }) {
  const [expanded, setExpanded] = useState(false)

  const { data, isLoading } = useQuery({
    queryKey: ['promo-synced-resolved', promoId],
    queryFn:  () => getPromoSyncedResolved(promoId).then(r => r.data),
    enabled:  expanded,
    staleTime: 5 * 60 * 1000,
  })

  function fmtActivityPrice(p: SyncedResolvedItem['activity_price']): string {
    if (!p) return '—'
    const amount = Number(p.amount) / 100   // TikTok kirim dalam minor unit
    return fmtRp(amount)
  }

  return (
    <div className="bg-bg-3/50 border border-border rounded-[10px] overflow-hidden">
      <button
        type="button"
        onClick={() => setExpanded(e => !e)}
        className="w-full px-4 py-2.5 flex items-center justify-between hover:bg-bg-3 transition-colors"
      >
        <div className="flex items-center gap-2">
          <ChevronRight size={12} className={`text-ink-3 transition-transform ${expanded ? 'rotate-90' : ''}`} />
          <span className="text-sm font-medium text-ink">Produk dari Sync TikTok</span>
          {data && (
            <span className="text-[11px] bg-accent/10 text-accent border border-accent/20 px-1.5 py-0.5 rounded-[6px] font-medium">
              {data.summary.resolved_products}/{data.summary.total_products} terkenali
            </span>
          )}
        </div>
        <span className="text-[11px] text-ink-3">{expanded ? 'Tutup' : 'Lihat produk'}</span>
      </button>

      {expanded && (
        <div className="border-t border-border">
          {isLoading ? (
            <div className="py-6 text-center text-ink-3 text-sm">Memuat data produk dari TikTok...</div>
          ) : !data || data.items.length === 0 ? (
            <div className="py-6 text-center text-ink-3 text-sm">Tidak ada produk ter-sync.</div>
          ) : (
            <>
              <div className="px-4 py-2 bg-bg-2/50 border-b border-border text-[11px] text-ink-3">
                <span className="text-success font-medium">{data.summary.resolved_products} produk terkenali</span>
                <span className="text-ink-3"> · </span>
                <span>{data.summary.total_products - data.summary.resolved_products} belum terdeteksi (belum ada riwayat penjualan)</span>
                {data.synced_at && (
                  <span className="text-ink-3"> · sync {new Date(data.synced_at).toLocaleString('id-ID', { dateStyle: 'short', timeStyle: 'short' })}</span>
                )}
              </div>
              <div className="max-h-[420px] overflow-y-auto">
                <table className="w-full text-sm">
                  <thead className="sticky top-0 bg-bg-3 border-b border-border">
                    <tr>
                      <th className="px-3 py-2 text-left text-[11px] font-medium text-ink-3">Produk</th>
                      <th className="px-3 py-2 text-left text-[11px] font-medium text-ink-3">Harga promo</th>
                      <th className="px-3 py-2 text-left text-[11px] font-medium text-ink-3 whitespace-nowrap">Kuota / user</th>
                      <th className="px-3 py-2 text-left text-[11px] font-medium text-ink-3">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {data.items.map((item, idx) => (
                      <tr key={item.tiktok_product_id ?? idx} className="hover:bg-bg-3/50">
                        <td className="px-3 py-2">
                          {item.resolved && item.product_name ? (
                            <div className="text-xs text-ink font-medium line-clamp-2">{item.product_name}</div>
                          ) : (
                            <div className="text-xs text-ink-3 italic">Belum terdeteksi</div>
                          )}
                          {item.tiktok_product_id && (
                            <div className="text-[11px] text-ink-3 font-mono mt-0.5">ID: {item.tiktok_product_id.slice(0, 8)}…{item.tiktok_product_id.slice(-4)}</div>
                          )}
                        </td>
                        <td className="px-3 py-2 whitespace-nowrap text-xs font-medium text-ink">
                          {fmtActivityPrice(item.activity_price)}
                        </td>
                        <td className="px-3 py-2 whitespace-nowrap text-xs text-ink-2">
                          {item.quantity_limit === -1 || item.quantity_limit == null ? '∞' : item.quantity_limit}
                          {item.quantity_per_user != null && item.quantity_per_user > 0 && (
                            <span className="text-ink-3"> / {item.quantity_per_user}</span>
                          )}
                        </td>
                        <td className="px-3 py-2 whitespace-nowrap">
                          {item.resolved ? (
                            <span className="text-[11px] bg-success-bg/50 text-success border border-success/20 px-1.5 py-0.5 rounded-[6px] font-medium">
                              Terkenali
                            </span>
                          ) : (
                            <span className="text-[11px] bg-bg-3 text-ink-3 border border-border px-1.5 py-0.5 rounded-[6px] font-medium">
                              —
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  )
}
