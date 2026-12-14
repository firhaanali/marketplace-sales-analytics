import { namaPendek } from '@/utils/produk'
import { useState, useMemo } from 'react'
import { useQuery, keepPreviousData, useMutation } from '@tanstack/react-query'
import {
  getOpportunities, getOpportunityAiBriefing, getSyncOverview,
  previewLazadaPrice, executeLazadaPrice,
  previewPriceUpdate, executePriceUpdate,
  type Opportunity, type OpportunityType, type PratinjauTulis,
} from '@/api'
import { useAuthStore } from '@/store/authStore'
import { fmtRp } from '@/utils/formatters'
import { hasilHargaPeluang } from '@/utils/hasilHargaPeluang'
import { useToast } from '@/components/ui/Toast'
import { Target, PackagePlus, DollarSign, Megaphone, PackageX, Sparkles, Zap, X, TrendingDown, BadgePercent, CalendarClock } from 'lucide-react'
import { LABEL_MP_PENDEK } from '@/config/marketplace'
import Lapisan from '@/components/ui/Lapisan'
import { detailGalat } from '@/utils/galat'

const TYPE_META: Record<OpportunityType, { label: string; Icon: typeof Target; cls: string }> = {
  gap_listing:         { label: 'Belum Listing', Icon: PackagePlus, cls: 'text-accent' },
  price_uncompetitive: { label: 'Harga Mahal',   Icon: DollarSign,  cls: 'text-warning' },
  no_promo:            { label: 'Tanpa Promo',    Icon: Megaphone,   cls: 'text-accent' },
  stockout_fast:       { label: 'Stok Tipis',     Icon: PackageX,    cls: 'text-danger' },
  sales_drop:          { label: 'Penjualan Turun', Icon: TrendingDown, cls: 'text-danger' },
  ads_below_breakeven: { label: 'Iklan Rugi',      Icon: BadgePercent, cls: 'text-danger' },
  below_breakeven:     { label: 'Jual Rugi',       Icon: DollarSign,   cls: 'text-danger' },
  campaign_upcoming:   { label: 'Kampanye Dekat', Icon: CalendarClock, cls: 'text-accent' },
  voucher_terlalu_besar: { label: 'Voucher Terlalu Besar', Icon: BadgePercent, cls: 'text-danger' },
}

// Jenis peluang baru bisa muncul dari backend kapan saja. Tanpa cadangan ini,
// satu jenis yang belum terdaftar membuat SELURUH halaman gagal render.
const TYPE_FALLBACK = { label: 'Lainnya', Icon: Target, cls: 'text-ink-3' }

const SEV_META: Record<string, { label: string; cls: string }> = {
  high:   { label: 'Tinggi', cls: 'bg-danger-bg text-danger border-danger/30' },
  medium: { label: 'Sedang', cls: 'bg-warning-bg text-warning border-warning/30' },
  low:    { label: 'Rendah', cls: 'bg-bg-3 text-ink-3 border-ink-3/20' },
}

const MP_LABEL: Record<string, string> = { ...LABEL_MP_PENDEK, all: 'Semua' }

type Filter = 'all' | OpportunityType

export default function PeluangPenjualan() {
  const [filter, setFilter] = useState<Filter>('all')
  const [sev, setSev] = useState<'all' | 'high' | 'medium'>('all')
  const [execOpp, setExecOpp] = useState<Opportunity | null>(null)
  const [tampil, setTampil] = useState(15)

  const isStaff = useAuthStore((s) => s.isStaffOrAbove())
  const isSuperadmin = useAuthStore((s) => s.user?.role === 'superadmin')

  const { data, isError, isFetching, refetch } = useQuery({
    queryKey: ['opportunities'],
    queryFn: () => getOpportunities(80).then(r => r.data),
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  })

  const { data: sync } = useQuery({
    queryKey: ['sync-overview'],
    queryFn: () => getSyncOverview().then(r => r.data),
    staleTime: 60_000,
  })
  const shopIds: Record<string, string | null> = {
    lazada: sync?.shops?.find(s => s.marketplace === 'lazada')?.shop_id ?? null,
    tiktok: sync?.shops?.find(s => s.marketplace === 'tiktok')?.shop_id ?? null,
  }

  const aiMut = useMutation({
    mutationFn: () => getOpportunityAiBriefing().then(r => r.data),
  })

  const opps = useMemo(() => data?.opportunities ?? [], [data])
  const filtered = useMemo(() => opps.filter(o =>
    (filter === 'all' || o.type === filter) &&
    (sev === 'all' || o.severity === sev)
  ), [opps, filter, sev])

  const typeCounts = data?.by_type ?? {}

  if (isError) return <div role="alert" className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">Peluang penjualan tidak bisa dimuat. <button className="underline" onClick={() => refetch()}>Coba lagi</button></div>
  if (!data) return <p className="p-4 text-sm text-ink-3">Memuat peluang penjualan…</p>

  return (
    <div className="page-wide px-4 py-4 sm:py-6 space-y-4 sm:space-y-6">
      <h1 className="text-xl font-medium text-ink flex items-center gap-2">
        <Target size={22} className="text-accent" /> Peluang Penjualan
      </h1>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <KpiCard label="Total Peluang" value={String(data?.total ?? 0)} />
        <KpiCard label="Prioritas Tinggi" value={String(data?.by_severity.high ?? 0)} danger />
        <KpiCard label="Prioritas Sedang" value={String(data?.by_severity.medium ?? 0)} warning />
        <KpiCard label="Potensi Omzet/bln" value={fmtRp(data?.potensi_total_bulan ?? 0)} accent />
      </div>

      <div className="bg-gradient-to-br from-accent/5 to-transparent rounded-xl border border-accent/20 p-4">
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-2">
            <Sparkles size={18} className="text-accent" />
            <span className="font-medium text-ink">Briefing AI</span>
          </div>
          <button
            onClick={() => aiMut.mutate()}
            disabled={aiMut.isPending}
            className="flex items-center gap-1.5 text-sm px-3 py-1.5 rounded-lg bg-accent/10 text-accent border border-accent/30 hover:bg-accent/20 disabled:opacity-50"
          >
            <Sparkles size={14} className={aiMut.isPending ? 'animate-pulse' : ''} />
            {aiMut.isPending ? 'Menganalisis…' : aiMut.data ? 'Buat ulang' : 'Buat briefing'}
          </button>
        </div>
        {aiMut.data && !aiMut.data.enabled && (
          <p className="text-sm text-ink-3 mt-3">
            Briefing AI belum tersedia, coba lagi sebentar.
          </p>
        )}
        {aiMut.data?.enabled && aiMut.data.briefing && (
          <div className="mt-3">
            <MarkdownLite text={aiMut.data.briefing} />
            <p className="text-[11px] text-ink-3/60 mt-2">Model: {aiMut.data.model}</p>
          </div>
        )}
        {aiMut.isError && (
          <p className="text-sm text-danger mt-3">Gagal memuat briefing. Coba lagi.</p>
        )}
      </div>

      <div className="tabbar !gap-2 sm:!flex-wrap sm:items-center">
        <FilterChip active={filter === 'all'} onClick={() => setFilter('all')}>
          Semua ({data?.total ?? 0})
        </FilterChip>
        {(Object.keys(TYPE_META) as OpportunityType[]).filter(t => (typeCounts[t] ?? 0) > 0 || filter === t).map(t => (
          <FilterChip key={t} active={filter === t} onClick={() => setFilter(t)}>
            {TYPE_META[t].label} ({typeCounts[t] ?? 0})
          </FilterChip>
        ))}
        <div className="mx-1 hidden h-5 w-px bg-ink-3/20 sm:block" />
        {(['all', 'high', 'medium'] as const).map(s => (
          <FilterChip key={s} active={sev === s} onClick={() => setSev(s)}>
            {s === 'all' ? 'Semua level' : SEV_META[s].label}
          </FilterChip>
        ))}
      </div>

      {filtered.length === 0 ? (
        <div className="text-center py-16 text-ink-3">
          {isFetching ? 'Memuat…' : 'Tidak ada peluang untuk filter ini'}
        </div>
      ) : (
        <div className="space-y-3">
          {filtered.slice(0, tampil).map((o, i) => {
            const { can, reason } = canExecuteOpp(o, isStaff, isSuperadmin)
            return (
              <OppCard
                key={i}
                o={o}
                onExecute={can ? () => setExecOpp(o) : undefined}
                disabledReason={o.executable && !can ? reason : undefined}
              />
            )
          })}
          {filtered.length > tampil && (
            <button onClick={() => setTampil(n => n + 15)}
              className="w-full rounded-xl border border-ink-3/10 bg-bg-2 py-3 text-sm text-ink-2">
              Muat lagi ({filtered.length - tampil} tersisa)
            </button>
          )}
        </div>
      )}

      {execOpp && (
        <ExecuteModal
          opp={execOpp}
          shopId={shopIds[execOpp.exec!.marketplace] ?? null}
          onClose={() => setExecOpp(null)}
          onDone={() => { setExecOpp(null); refetch() }}
        />
      )}

      {data?.generated_at && (
        <p className="text-xs text-ink-3/70 text-right">
          Diperbarui {new Date(data.generated_at).toLocaleString('id-ID')} · marketplace terhubung: {data.connected.map(m => MP_LABEL[m] ?? m).join(', ')}
        </p>
      )}
    </div>
  )
}

function canExecuteOpp(o: Opportunity, isStaff: boolean, isSuperadmin: boolean): { can: boolean; reason?: string } {
  if (!o.executable || !o.exec) return { can: false }
  if (o.exec.marketplace === 'lazada') {
    return isSuperadmin ? { can: true } : { can: false, reason: 'Khusus superadmin' }
  }
  if (o.exec.marketplace === 'tiktok') {
    return isStaff ? { can: true } : { can: false, reason: 'Khusus staff' }
  }
  return { can: false, reason: 'Marketplace tidak didukung' }
}

function OppCard({
  o,
  onExecute,
  disabledReason,
}: {
  o: Opportunity
  onExecute?: () => void
  disabledReason?: string
}) {
  const tm = TYPE_META[o.type] ?? TYPE_FALLBACK
  const sm = SEV_META[o.severity] ?? SEV_META.low
  const Icon = tm.Icon
  const [buka, setBuka] = useState(false)
  return (
    <div onClick={() => setBuka(b => !b)} className="bg-bg-2 rounded-xl border border-ink-3/10 p-3.5 sm:p-4 flex gap-4">
      <div className={`hidden sm:flex shrink-0 w-10 h-10 rounded-lg bg-bg-3 flex items-center justify-center ${tm.cls}`}>
        <Icon size={20} />
      </div>
      <div className="flex-1 min-w-0">
        <div className="flex items-start justify-between gap-3 flex-wrap">
          <h3 className="font-medium text-ink" title={o.product_name ?? undefined}>{o.product_name ? o.title.replace(o.product_name, namaPendek(o.product_name)) : o.title}</h3>
          <div className="flex items-center gap-2 shrink-0">
            <span className={`text-[11px] px-2 py-0.5 rounded-[6px] border ${sm.cls}`}>{sm.label}</span>
            <span className="text-[11px] px-2 py-0.5 rounded-[6px] bg-bg-3 text-ink-3 border border-ink-3/10">
              {MP_LABEL[o.marketplace] ?? o.marketplace}
            </span>
          </div>
        </div>
        <p className={`text-sm text-ink-2 mt-1 ${buka ? '' : 'line-clamp-2 sm:line-clamp-none'}`}>{o.detail}</p>
        <div className="flex items-center justify-between gap-3 mt-2 flex-wrap">
          <p className="text-sm text-accent font-medium">→ {o.action}</p>
          <div className="flex items-center gap-3">
            {onExecute ? (
              <button
                onClick={(e) => { e.stopPropagation(); onExecute() }}
                className="flex items-center gap-1 text-xs px-2.5 py-1 rounded-lg bg-accent text-white hover:bg-accent/90 font-medium"
              >
                <Zap size={13} /> Setujui & Terapkan
              </button>
            ) : disabledReason ? (
              <button
                disabled
                title={disabledReason}
                onClick={(e) => e.stopPropagation()}
                className="flex items-center gap-1 text-xs px-2.5 py-1 rounded-lg bg-ink-3/15 text-ink-3 font-medium cursor-not-allowed"
              >
                <Zap size={13} /> {disabledReason}
              </button>
            ) : null}
            <span className="text-sm font-medium text-ink whitespace-nowrap">
              {fmtRp(o.potensi_omzet_bulan)}<span className="text-ink-3 font-normal text-xs">/bln</span>
            </span>
          </div>
        </div>
      </div>
    </div>
  )
}

function ExecuteModal({ opp, shopId, onClose, onDone }: {
  opp: Opportunity; shopId: string | null; onClose: () => void; onDone: () => void
}) {
  const toast = useToast()
  const isStaff = useAuthStore((s) => s.isStaffOrAbove())
  const isSuperadmin = useAuthStore((s) => s.user?.role === 'superadmin')
  const ex = opp.exec!
  const mp = ex.marketplace
  const mpLabel = MP_LABEL[mp] ?? mp
  const [price, setPrice] = useState(ex.suggested_price)
  const [preview, setPreview] = useState<PratinjauTulis | null>(null)
  const [busy, setBusy] = useState(false)
  const [executeError, setExecuteError] = useState('')

  async function runPreview() {
    if (!shopId) { toast.error(`Shop ${mpLabel} tak terhubung`); return }
    if (mp !== 'lazada' && mp !== 'tiktok') { toast.error('Marketplace tidak didukung'); return }
    if (mp === 'lazada' && !isSuperadmin) { toast.error('Hanya superadmin yang dapat mengubah harga Lazada'); return }
    if (mp === 'tiktok' && !isStaff) { toast.error('Perlu akses staff untuk mengubah harga TikTok'); return }
    setBusy(true); setPreview(null); setExecuteError('')
    try {
      const res = mp === 'lazada'
        ? await previewLazadaPrice(shopId, [{ seller_sku: ex.seller_sku, sale_price: price }])
        : await previewPriceUpdate(shopId, [{ seller_sku: ex.seller_sku, new_price: price }])
      setPreview(res.data)
    } catch (e) {
      toast.error(detailGalat(e, 'Preview gagal'))
    } finally { setBusy(false) }
  }

  async function runExecute() {
    if (!preview?.confirmation_token || !shopId || (mp !== 'lazada' && mp !== 'tiktok')) return
    if (mp === 'lazada' && !isSuperadmin) { toast.error('Hanya superadmin yang dapat mengubah harga Lazada'); return }
    if (mp === 'tiktok' && !isStaff) { toast.error('Perlu akses staff untuk mengubah harga TikTok'); return }
    setBusy(true)
    try {
      const res = mp === 'lazada'
        ? await executeLazadaPrice(shopId, preview.confirmation_token)
        : await executePriceUpdate(shopId, preview.confirmation_token)
      if (!hasilHargaPeluang(mp, res.data, ex.seller_sku)) {
        setExecuteError(`Hasil ${mpLabel} belum memastikan perubahan berhasil. Periksa harga di marketplace sebelum mencoba lagi.`)
        return
      }
      toast.success(`Permintaan perubahan harga ${mpLabel} diterima. Periksa harga di marketplace.`)
      onDone()
    } catch {
      setExecuteError(`Hasil ${mpLabel} tidak dapat dipastikan. Periksa harga di marketplace sebelum mencoba lagi.`)
    } finally {
      setPreview(null)
      setBusy(false)
    }
  }

  const item = preview?.items?.[0]
  const errors: string[] = preview?.errors ?? []
  const warnings: string[] = preview?.warnings ?? []
  // margin: Lazada kirim margin_pct; TikTok hitung dari hpp
  const margin = item
    ? (item.margin_pct ?? (item.hpp && price ? Math.round((price - item.hpp) / price * 100) : null))
    : null
  const priceLabel = mp === 'lazada' ? 'Harga diskon (tampil ke pembeli)' : 'Harga baru'

  return (
    <Lapisan className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={onClose}>
      <div className="bg-bg-2 rounded-xl border border-ink-3/15 w-full max-w-md p-5" onClick={e => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-3">
          <div>
            <h3 className="font-medium text-ink flex items-center gap-1.5">
              <Zap size={16} className="text-accent" /> Terapkan Harga {mpLabel}
            </h3>
            <p className="text-xs text-ink-3 mt-0.5">{opp.product_name} · {ex.seller_sku}</p>
          </div>
          <button aria-label="Tutup" onClick={onClose} className="text-ink-3 hover:text-ink"><X size={18} /></button>
        </div>

        <label className="block text-sm text-ink-2 mt-4 mb-1">{priceLabel}</label>
        <input
          type="number"
          value={price}
          onChange={e => { setPrice(Number(e.target.value)); setPreview(null) }}
          className="w-full px-3 py-2 rounded-lg bg-bg-3 border border-ink-3/15 text-ink"
        />
        <p className="text-xs text-ink-3 mt-1">Saran: {fmtRp(ex.suggested_price)} (dari peluang ini)</p>

        {item && (
          <div className="mt-3 text-sm bg-bg-3 rounded-lg p-3 space-y-1">
            <div className="flex justify-between"><span className="text-ink-3">Harga sekarang</span><span className="text-ink">{fmtRp(item.current_price)}</span></div>
            <div className="flex justify-between"><span className="text-ink-3">Harga baru</span><span className="text-ink font-medium">{fmtRp(price)}</span></div>
            {item.hpp != null && <div className="flex justify-between"><span className="text-ink-3">HPP</span><span className="text-ink">{fmtRp(item.hpp)}</span></div>}
            {margin != null && <div className="flex justify-between"><span className="text-ink-3">Selisih harga − HPP (sebelum biaya marketplace)</span><span className="text-ink-2">{margin}%</span></div>}
          </div>
        )}
        {errors.length > 0 && <p className="text-sm text-danger mt-2">{errors.join('; ')}</p>}
        {warnings.length > 0 && <p className="text-sm text-warning mt-2">{warnings.join('; ')}</p>}
        {executeError && <p role="alert" className="text-sm text-danger mt-2">{executeError}</p>}

        <div className="flex gap-2 mt-4">
          {!preview?.confirmation_token ? (
            <button onClick={runPreview} disabled={busy || !price}
              className="flex-1 py-2 rounded-lg bg-bg-3 text-ink-2 border border-ink-3/15 hover:bg-bg-2 disabled:opacity-50">
              {busy ? 'Memeriksa…' : 'Cek harga'}
            </button>
          ) : (
            <button onClick={runExecute} disabled={busy}
              className="flex-1 py-2 rounded-lg bg-accent text-white hover:bg-accent/90 font-medium disabled:opacity-50">
              {busy ? 'Menerapkan…' : `Konfirmasi & Terapkan ke ${mpLabel}`}
            </button>
          )}
          <button onClick={onClose} className="px-4 py-2 rounded-lg text-ink-3 hover:text-ink">Batal</button>
        </div>
      </div>
    </Lapisan>
  )
}

function KpiCard({ label, value, danger, warning, accent }: {
  label: string; value: string; danger?: boolean; warning?: boolean; accent?: boolean
}) {
  const cls = danger ? 'text-danger' : warning ? 'text-warning' : accent ? 'text-accent' : 'text-ink'
  return (
    <div className="bg-bg-2 rounded-xl border border-ink-3/10 p-3">
      <div className="text-xs text-ink-3">{label}</div>
      <div className={`text-lg font-medium mt-0.5 ${cls}`}>{value}</div>
    </div>
  )
}

function MarkdownLite({ text }: { text: string }) {
  const bold = (s: string) =>
    s.split(/(\*\*[^*]+\*\*)/g).map((p, i) =>
      p.startsWith('**') && p.endsWith('**')
        ? <strong key={i} className="text-ink font-medium">{p.slice(2, -2)}</strong>
        : <span key={i}>{p}</span>)

  const lines = text.split('\n')
  const out: React.ReactNode[] = []
  let list: string[] = []
  const flush = () => {
    if (list.length) {
      out.push(
        <ul key={`ul${out.length}`} className="list-disc pl-5 space-y-1 my-1.5 text-sm text-ink-2">
          {list.map((li, i) => <li key={i}>{bold(li)}</li>)}
        </ul>)
      list = []
    }
  }
  lines.forEach((raw, i) => {
    const line = raw.trim()
    if (!line) { flush(); return }
    if (line.startsWith('## ')) {
      flush()
      out.push(<h3 key={i} className="text-sm font-medium text-ink mt-3 mb-1">{line.slice(3)}</h3>)
    } else if (line.startsWith('# ')) {
      flush()
      out.push(<h3 key={i} className="text-base font-medium text-ink mt-3 mb-1">{line.slice(2)}</h3>)
    } else if (/^[-*]\s/.test(line)) {
      list.push(line.replace(/^[-*]\s/, ''))
    } else if (/^\d+\.\s/.test(line)) {
      list.push(line.replace(/^\d+\.\s/, ''))
    } else {
      flush()
      out.push(<p key={i} className="text-sm text-ink-2 my-1">{bold(line)}</p>)
    }
  })
  flush()
  return <div>{out}</div>
}

function FilterChip({ active, onClick, children }: {
  active: boolean; onClick: () => void; children: React.ReactNode
}) {
  return (
    <button
      onClick={onClick}
      className={`text-sm px-3 py-1.5 rounded-lg border transition-colors ${
        active
          ? 'bg-accent/10 text-accent border-accent/30'
          : 'bg-bg-3 text-ink-2 border-ink-3/10 hover:bg-bg-2'
      }`}
    >
      {children}
    </button>
  )
}
