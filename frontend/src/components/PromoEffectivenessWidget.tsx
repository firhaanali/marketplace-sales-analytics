import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getPromoEffectiveness } from '@/api'
import type { PromoLiftVerdict, PromoEffectivenessStatus } from '@/api'
import { TrendingUp } from 'lucide-react'
import { fmtRp } from '@/utils/formatters'

const VERDICT_META: Record<PromoLiftVerdict, { label: string; cls: string }> = {
  effective:    { label: 'Efektif',         cls: 'bg-success-bg/50 text-success border-success/30' },
  no_impact:    { label: 'Tanpa dampak',      cls: 'bg-bg-3 text-ink-3 border-border' },
  harmful:      { label: 'Merugikan',        cls: 'bg-danger-bg/50 text-danger border-danger/30' },
  cannibalize:  { label: 'Margin tergerus',  cls: 'bg-warning-bg/50 text-warning border-warning/30' },
  mixed:        { label: 'Campuran',         cls: 'bg-bg-3 text-ink-2 border-border' },
  no_baseline:  { label: 'Tanpa pembanding',      cls: 'bg-bg-3 text-ink-3 border-border' },
}

const STATUS_META: Record<PromoEffectivenessStatus, { label: string; cls: string }> = {
  upcoming: { label: 'Upcoming', cls: 'text-accent' },
  running:  { label: 'Running',  cls: 'text-success' },
  ended:    { label: 'Ended',    cls: 'text-ink-3' },
  inactive: { label: 'Inactive', cls: 'text-ink-3' },
}

// Verdict/status baru dari backend tampil netral, bukan mematikan widget.
const VERDICT_FALLBACK = { label: '—', cls: 'bg-bg-3 text-ink-3 border-border' }
const STATUS_FALLBACK  = { label: '—', cls: 'text-ink-3' }

export default function PromoEffectivenessWidget() {
  const [expanded, setExpanded] = useState(false)
  const [verdictFilter, setVerdictFilter] = useState<PromoLiftVerdict | 'all'>('all')

  const { data } = useQuery({
    queryKey: ['promo-effectiveness'],
    queryFn: () => getPromoEffectiveness({ limit: 20 }).then(r => r.data),
    retry: 1,
    staleTime: 15 * 60 * 1000,
  })

  if (!data || data.items.length === 0) return null

  const filtered = verdictFilter === 'all'
    ? data.items
    : data.items.filter(i => i.lift?.verdict === verdictFilter)

  const withLift = data.items.filter(i => i.lift && i.lift.verdict !== 'no_baseline')
  const effectiveCount = withLift.filter(i => i.lift?.verdict === 'effective').length
  const totalIncrementalSales = withLift.reduce((sum, i) => sum + (i.lift?.net_incremental_sales ?? 0), 0)

  return (
    <div className="rounded-[10px] border border-border bg-bg-2 overflow-hidden fade-up">
      <button
        type="button"
        onClick={() => setExpanded(e => !e)}
        className="w-full px-4 py-2.5 flex items-center justify-between hover:bg-bg-3/40 transition-colors"
      >
        <div className="flex items-center gap-2.5">
          <TrendingUp size={16} strokeWidth={1.5} className="text-ink-3" />
          <span className="text-sm font-medium text-ink">Efektivitas promo</span>
          <span className="text-[11px] text-ink-3 tabular-nums">
            {effectiveCount}/{withLift.length} efektif
          </span>
          {totalIncrementalSales > 0 && (
            <span className="text-[11px] text-success font-medium">
              +{fmtRp(totalIncrementalSales)}
            </span>
          )}
        </div>
        <span className="text-[11px] text-ink-3">{expanded ? 'Tutup' : 'Lihat'}</span>
      </button>

      {expanded && (
        <div className="border-t border-border">
          <div className="flex flex-wrap gap-1 px-3 py-2 bg-bg-3/30 border-b border-border">
            <FilterChip label="Semua" count={data.items.length} active={verdictFilter === 'all'} onClick={() => setVerdictFilter('all')} />
            {(['effective', 'no_impact', 'cannibalize', 'harmful'] as PromoLiftVerdict[]).map(v => {
              const c = data.items.filter(i => i.lift?.verdict === v).length
              if (c === 0) return null
              return <FilterChip key={v} label={(VERDICT_META[v] ?? VERDICT_FALLBACK).label} count={c} active={verdictFilter === v} onClick={() => setVerdictFilter(v)} />
            })}
          </div>

          <div className="max-h-[500px] overflow-y-auto">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-bg-3 border-b border-border">
                <tr>
                  {['Promo', 'Status', 'SKU', 'Penjualan Δ', 'Laba Δ', 'Tambahan', 'Hasil'].map(h => (
                    <th key={h} className="px-3 py-2 text-left text-xs text-ink-3 font-medium whitespace-nowrap">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {filtered.map(p => {
                  const v = p.lift?.verdict ?? 'no_baseline'
                  const verdictMeta = VERDICT_META[v] ?? VERDICT_FALLBACK
                  const statusMeta = STATUS_META[p.status] ?? STATUS_FALLBACK
                  return (
                    <tr key={p.promo_id} className="hover:bg-bg-3/40">
                      <td className="px-3 py-2">
                        <div className="text-xs font-medium text-ink truncate max-w-[200px]" title={p.nama}>{p.nama}</div>
                        <div className="text-[11px] text-ink-3">
                          {new Date(p.mulai_at).toLocaleDateString('id-ID', { day: '2-digit', month: 'short' })}
                          {' → '}
                          {new Date(p.berakhir_at).toLocaleDateString('id-ID', { day: '2-digit', month: 'short' })}
                          {p.source !== 'manual' && <span className="ml-1 text-accent">[{p.source}]</span>}
                        </div>
                      </td>
                      <td className="px-3 py-2">
                        <span className={`text-[11px] font-medium ${statusMeta.cls}`}>{statusMeta.label}</span>
                      </td>
                      <td className="px-3 py-2 text-xs text-ink-2">{p.target_skus_count}</td>
                      <td className="px-3 py-2 whitespace-nowrap">
                        <LiftBadge value={p.lift?.sales_lift_pct} />
                      </td>
                      <td className="px-3 py-2 whitespace-nowrap">
                        <LiftBadge value={p.lift?.laba_lift_pct} />
                      </td>
                      <td className="px-3 py-2 whitespace-nowrap text-xs">
                        {p.lift?.net_incremental_sales != null ? (
                          <span className={p.lift.net_incremental_sales >= 0 ? 'text-success font-medium tabular-nums' : 'text-danger font-medium tabular-nums'}>
                            {p.lift.net_incremental_sales >= 0 ? '+' : ''}{fmtRp(p.lift.net_incremental_sales)}
                          </span>
                        ) : '—'}
                      </td>
                      <td className="px-3 py-2 whitespace-nowrap">
                        <span className={`text-[11px] px-1.5 py-0.5 rounded-[6px] border font-medium ${verdictMeta.cls}`}>
                          {verdictMeta.label}
                        </span>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          <div className="px-4 py-2 bg-bg-3/30 border-t border-border text-[11px] text-ink-3">
            Flash sale: dibanding jam yang sama minggu-minggu sebelumnya tanpa flash sale. Promo lain: rata-rata 28 hari sebelum.
          </div>
        </div>
      )}
    </div>
  )
}

function LiftBadge({ value }: { value: number | null | undefined }) {
  if (value == null) return <span className="text-[11px] text-ink-3">—</span>
  const cls = value > 5 ? 'text-success' : value < -5 ? 'text-danger' : 'text-ink-3'
  const arrow = value > 0 ? '▲' : value < 0 ? '▼' : '—'
  return (
    <span className={`text-[11px] font-medium ${cls}`}>
      {arrow} {value > 0 ? '+' : ''}{value.toFixed(1)}%
    </span>
  )
}

function FilterChip({ label, count, active, onClick }: {
  label: string; count: number; active: boolean; onClick: () => void
}) {
  return (
    <button
      onClick={onClick}
      className={`text-[11px] px-2 py-0.5 rounded-[6px] border font-medium transition-colors ${
        active
          ? 'bg-accent text-white border-accent'
          : 'bg-bg-2 text-ink-3 border-border hover:text-ink hover:bg-bg-3'
      }`}
    >
      {label} ({count})
    </button>
  )
}
