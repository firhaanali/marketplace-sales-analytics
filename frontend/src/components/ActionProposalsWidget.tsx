import { Lightbulb } from 'lucide-react'
import { useState, useEffect, useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getActionProposals, getSyncOverview } from '@/api'
import type { ActionProposal, PriceUpdateSuggestion, PromoCreateSuggestion } from '@/api'
import PriceUpdateModal from '@/components/PriceUpdateModal'
import PromoCreateModal from '@/components/PromoCreateModal'
import { useAuthStore } from '@/store/authStore'
import { LABEL_MP_PENDEK } from '@/config/marketplace'

type Mp = 'tiktok' | 'shopee' | 'lazada'
const NAMA_MP = LABEL_MP_PENDEK as Record<Mp, string>
const mpDari = (p: ActionProposal): Mp => p.marketplace ?? 'tiktok'

const SNOOZE_STORAGE_KEY = 'action_proposals_snooze_v1'

interface SnoozeEntry {
  snoozeUntil: string
}
type SnoozeMap = Record<string, SnoozeEntry>

function makeProposalKey(p: ActionProposal): string {
  // Hash dari id + sorted target_skus → kalau target SKU berubah, snooze tidak match
  const skus = [...p.target_skus].sort().join(',')
  return `${p.id}::${skus}`
}

function loadSnoozes(): SnoozeMap {
  try {
    const raw = localStorage.getItem(SNOOZE_STORAGE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as SnoozeMap
    const now = new Date()
    const cleaned: SnoozeMap = {}
    for (const [k, v] of Object.entries(parsed)) {
      if (new Date(v.snoozeUntil) > now) cleaned[k] = v
    }
    return cleaned
  } catch {
    return {}
  }
}

function saveSnoozes(map: SnoozeMap) {
  try {
    localStorage.setItem(SNOOZE_STORAGE_KEY, JSON.stringify(map))
  } catch {}
}

export default function ActionProposalsWidget() {
  const [expanded, setExpanded] = useState(false)
  const [activeProposal, setActiveProposal] = useState<ActionProposal | null>(null)
  const [snoozes, setSnoozes] = useState<SnoozeMap>(() => loadSnoozes())
  const [showHidden, setShowHidden] = useState(false)

  const { data } = useQuery({
    queryKey: ['action-proposals'],
    queryFn: () => getActionProposals().then(r => r.data),
    retry: 1,
    staleTime: 10 * 60 * 1000,
  })

  const { data: syncOverview } = useQuery({
    queryKey: ['sync-overview-proposals'],
    queryFn: () => getSyncOverview().then(r => r.data),
    staleTime: 5 * 60 * 1000,
  })
  const tokoDari = (mp: Mp) => syncOverview?.shops.find(s => s.marketplace === mp)?.shop_id ?? null
  const superadmin = useAuthStore(s => s.user?.role) === 'superadmin'
  // Jalur tulis Shopee/Lazada khusus superadmin di backend.
  const alasanTerkunci = (p: ActionProposal): string | null => {
    const mp = mpDari(p)
    if (!tokoDari(mp)) return `Toko ${NAMA_MP[mp]} belum terhubung`
    if (mp !== 'tiktok' && !superadmin) return `Eksekusi di ${NAMA_MP[mp]} khusus superadmin`
    return null
  }
  const shopAktif = activeProposal ? tokoDari(mpDari(activeProposal)) : null

  const { visibleProposals, hiddenCount } = useMemo(() => {
    if (!data?.proposals) return { visibleProposals: [], hiddenCount: 0 }
    const visible: ActionProposal[] = []
    let hidden = 0
    for (const p of data.proposals) {
      const key = makeProposalKey(p)
      if (snoozes[key]) hidden++
      else visible.push(p)
    }
    return { visibleProposals: visible, hiddenCount: hidden }
  }, [data?.proposals, snoozes])

  useEffect(() => {
    setSnoozes(loadSnoozes())
  }, [])

  function dismiss(proposal: ActionProposal, days: number) {
    const key = makeProposalKey(proposal)
    const until = new Date()
    until.setDate(until.getDate() + days)
    const next = { ...snoozes, [key]: { snoozeUntil: until.toISOString() } }
    setSnoozes(next)
    saveSnoozes(next)
  }

  function unhideAll() {
    setSnoozes({})
    saveSnoozes({})
    setShowHidden(false)
  }

  if (!data || data.total === 0) return null

  const shownProposals = showHidden ? data.proposals : visibleProposals
  if (!shownProposals.length && hiddenCount === 0) return null

  return (
    <>
      <div className="rounded-[10px] border border-border bg-bg-2 overflow-hidden">
        <button
          type="button"
          onClick={() => setExpanded(e => !e)}
          className="w-full px-4 py-2.5 flex items-center justify-between hover:bg-bg-3/40 transition-colors"
        >
          <div className="flex items-center gap-2.5">
            <Lightbulb size={16} strokeWidth={1.5} className="text-ink-3" />
            <span className="text-sm font-medium text-ink">Saran otomatis</span>
            <span className="text-[11px] text-ink-3 tabular-nums">
              {visibleProposals.length}{hiddenCount > 0 ? ` + ${hiddenCount} disembunyikan` : ''}
            </span>
          </div>
          <span className="text-[11px] text-ink-3">{expanded ? 'Tutup' : 'Lihat'}</span>
        </button>

        {expanded && (
          <>
            {hiddenCount > 0 && (
              <div className="px-4 py-2 bg-bg-3/40 border-t border-border flex items-center justify-between gap-3">
                <span className="text-[11px] text-ink-3">
                  {hiddenCount} proposal disembunyikan (snoozed)
                </span>
                <div className="flex gap-2">
                  <button
                    onClick={() => setShowHidden(s => !s)}
                    className="text-[11px] text-accent hover:underline"
                  >
                    {showHidden ? 'Sembunyikan lagi' : 'Tampilkan semua'}
                  </button>
                  <button
                    onClick={unhideAll}
                    className="text-[11px] text-ink-3 hover:text-ink"
                  >
                    Reset snooze
                  </button>
                </div>
              </div>
            )}
            <div className="border-t border-border divide-y divide-border">
              {shownProposals.length === 0 ? (
                <div className="px-4 py-6 text-center text-xs text-ink-3">
                  Semua proposal sudah di-snooze. Klik "Tampilkan semua" untuk lihat.
                </div>
              ) : (
                shownProposals.map(p => (
                  <ProposalCard
                    key={makeProposalKey(p)}
                    proposal={p}
                    terkunci={alasanTerkunci(p)}
                    isSnoozed={!!snoozes[makeProposalKey(p)]}
                    onActivate={() => setActiveProposal(p)}
                    onDismiss={(days) => dismiss(p, days)}
                  />
                ))
              )}
            </div>
          </>
        )}
      </div>

      {activeProposal && shopAktif && activeProposal.suggested_action.kind === 'price_update' && (
        <PriceUpdateModal
          marketplace={mpDari(activeProposal)}
          shopId={shopAktif}
          initialChanges={(activeProposal.suggested_action as PriceUpdateSuggestion).changes.map(c => {
            const preview = activeProposal.preview_table.find(p => p.seller_sku === c.seller_sku) as
              { nama_produk?: string | null; current_price?: number | null } | undefined
            return {
              seller_sku:   c.seller_sku,
              nama_produk:  preview?.nama_produk ?? null,
              current_price: preview?.current_price ?? null,
            }
          })}
          onClose={() => setActiveProposal(null)}
          onSuccess={() => setActiveProposal(null)}
        />
      )}

      {activeProposal && shopAktif && activeProposal.suggested_action.kind === 'promo_create' && mpDari(activeProposal) !== 'lazada' && (
        <PromoCreateModalPreset
          shopId={shopAktif}
          proposal={activeProposal}
          suggestion={activeProposal.suggested_action as PromoCreateSuggestion}
          onClose={() => setActiveProposal(null)}
        />
      )}
    </>
  )
}

function ProposalCard({ proposal, terkunci, isSnoozed, onActivate, onDismiss }: {
  proposal: ActionProposal
  terkunci: string | null
  isSnoozed: boolean
  onActivate: () => void
  onDismiss: (days: number) => void
}) {
  const [showDismissMenu, setShowDismissMenu] = useState(false)
  const isHigh = proposal.severity === 'high'
  const isMedium = proposal.severity === 'medium'

  return (
    <div className={`px-4 py-3 ${isSnoozed ? 'opacity-50' : ''} ${isHigh ? 'bg-danger-bg/20' : isMedium ? 'bg-warning-bg/20' : ''}`}>
      <div className="flex items-start justify-between gap-3">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 mb-0.5">
            <span className={`text-[11px] px-1.5 py-0.5 rounded-[6px] border font-medium ${
              isHigh ? 'bg-danger-bg text-danger border-danger/30'
              : isMedium ? 'bg-warning-bg text-warning border-warning/30'
              : 'bg-bg-3 text-ink-3 border-border'
            }`}>
              {proposal.type.replace(/_/g, ' ')}
            </span>
            <span className="text-[11px] px-1.5 py-0.5 rounded-[6px] border border-border bg-bg-3 text-ink-2 font-medium">
              {NAMA_MP[mpDari(proposal)]}
            </span>
            <span className="text-sm font-medium text-ink truncate">{proposal.title}</span>
            {isSnoozed && <span className="text-[11px] text-ink-3">(snoozed)</span>}
          </div>
          <div className="text-xs text-ink-3 leading-relaxed line-clamp-2">{proposal.rationale}</div>
        </div>
        <div className="shrink-0 flex items-center gap-1.5 relative">
          <button
            onClick={onActivate}
            disabled={!!terkunci}
            className="px-2.5 py-1 text-[11px] font-medium rounded-[6px] bg-accent text-white hover:opacity-90 transition-opacity disabled:opacity-40 disabled:cursor-not-allowed"
            title={terkunci ?? 'Buka modal preview'}
          >
            Tindak Lanjuti →
          </button>
          <button
            onClick={() => setShowDismissMenu(m => !m)}
            className="p-1 text-ink-3 hover:text-ink hover:bg-bg-3 rounded transition-colors"
            title="Tunda / sembunyikan"
          >
            <span className="text-base leading-none">⋯</span>
          </button>
          {showDismissMenu && (
            <>
              <div className="fixed inset-0 z-30" onClick={() => setShowDismissMenu(false)} />
              <div className="absolute right-0 top-8 z-40 min-w-[140px] bg-bg-2 border border-border rounded-[8px] shadow-lg overflow-hidden">
                {[
                  { label: 'Tunda 1 hari', days: 1 },
                  { label: 'Tunda 1 minggu', days: 7 },
                  { label: 'Tidak relevan (30h)', days: 30 },
                ].map(opt => (
                  <button
                    key={opt.days}
                    onClick={() => { onDismiss(opt.days); setShowDismissMenu(false) }}
                    className="w-full text-left px-3 py-1.5 text-xs text-ink-2 hover:bg-bg-3 hover:text-ink transition-colors"
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

function PromoCreateModalPreset({ shopId, proposal, suggestion, onClose }: {
  shopId: string
  proposal: ActionProposal
  suggestion: PromoCreateSuggestion
  onClose: () => void
}) {
  const initialSkus = (proposal.preview_table as Array<{ seller_sku: string; nama_produk?: string | null }>).map((p) => ({
    seller_sku:  p.seller_sku,
    nama_produk: p.nama_produk ?? null,
  }))

  void suggestion

  return (
    <PromoCreateModal
      marketplace={mpDari(proposal) === 'shopee' ? 'shopee' : 'tiktok'}
      shopId={shopId}
      initialSkus={initialSkus}
      onClose={onClose}
      onSuccess={onClose}
    />
  )
}
