import type { LucideIcon } from 'lucide-react'
import { Ban as IkonBan, Undo2 as IkonUndo2, UserX as IkonUserX, Megaphone as IkonMegaphone, Star as IkonStar, Tag as IkonTag, TrendingDown as IkonTrendingDown, Gift as IkonGift, Check as IkonCheck, Circle as IkonCircle } from 'lucide-react'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getMarketplaceRecommendations, getSyncOverview, type MarketplaceRecommendation } from '@/api'
import { fmtRp, fmtPct } from '@/utils/formatters'
import PromoCreateModal from '@/components/PromoCreateModal'
import { useAuthStore } from '@/store/authStore'

const PRIORITY_BADGE: Record<MarketplaceRecommendation['priority'], string> = {
  high:   'bg-danger-bg text-danger border-danger/30',
  medium: 'bg-warning-bg text-warning border-warning/30',
  low:    'bg-bg-3 text-ink-3 border-border',
}

const PRIORITY_LABEL: Record<MarketplaceRecommendation['priority'], string> = {
  high: 'Tinggi', medium: 'Sedang', low: 'Rendah',
}

const CATEGORY_ICON: Record<string, LucideIcon> = {
  cancel: IkonBan,
  retur: IkonUndo2,
  fake_order: IkonUserX,
  ads: IkonMegaphone,
  promote: IkonStar,
  pricing: IkonTag,
  margin: IkonTrendingDown,
  promo: IkonGift,
  stable: IkonCheck,
}

export default function Rekomendasi() {
  const [marketplace, setMarketplace] = useState<'tiktok' | 'shopee' | 'lazada'>('tiktok')
  const [months, setMonths] = useState(3)
  const [selectedSkus, setSelectedSkus] = useState<Set<string>>(new Set())
  const [promoModalOpen, setPromoModalOpen] = useState(false)

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['marketplace-recommendations', marketplace, months],
    queryFn: () => getMarketplaceRecommendations(marketplace, months).then(r => r.data),
    retry: 1,
  })

  const { data: syncOverview } = useQuery({
    queryKey: ['sync-overview-rek'],
    queryFn:  () => getSyncOverview().then(r => r.data),
    staleTime: 5 * 60 * 1000,
  })
  const shopId = syncOverview?.shops.find(s => s.marketplace === marketplace)?.shop_id ?? null
  // Promo Shopee lewat jalur tulis Shopee yang khusus superadmin.
  const superadmin = useAuthStore(s => s.user?.role) === 'superadmin'
  const canCreatePromo = shopId !== null && marketplace !== 'lazada' && (marketplace === 'tiktok' || superadmin)

  function toggleSku(sku: string) {
    setSelectedSkus(prev => {
      const next = new Set(prev)
      next.has(sku) ? next.delete(sku) : next.add(sku)
      return next
    })
  }

  function changeMarketplace(mp: 'tiktok' | 'shopee' | 'lazada') {
    setMarketplace(mp)
    setSelectedSkus(new Set())
  }

  return (
    <div className="w-full px-4 py-6 sm:px-6 lg:px-8 space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between fade-up">
        <div>
          <h1 className="font-display text-3xl text-ink">Rekomendasi Marketplace</h1>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <select
            value={marketplace}
            onChange={e => changeMarketplace(e.target.value as 'tiktok' | 'shopee' | 'lazada')}
            className="bg-bg-2 border border-border-2 text-ink text-sm rounded-[10px] px-3.5 py-2 cursor-pointer"
          >
            <option value="tiktok">TikTok Shop</option>
            <option value="shopee">Shopee</option>
            <option value="lazada">Lazada</option>
          </select>

          <select
            value={months}
            onChange={e => setMonths(parseInt(e.target.value))}
            className="bg-bg-2 border border-border-2 text-ink text-sm rounded-[10px] px-3.5 py-2 cursor-pointer"
          >
            {[1, 3, 6, 12].map(m => (
              <option key={m} value={m}>{m} bulan</option>
            ))}
          </select>

          <button
            onClick={() => refetch()}
            className="px-3.5 py-2 text-sm rounded-[10px] border border-border bg-bg-2 text-ink-2 hover:text-ink"
          >
            Refresh
          </button>
        </div>
      </div>

      {isError && (
        <div className="px-4 py-3 bg-danger-bg border border-danger/30 rounded-[10px] text-sm text-danger">
          Gagal memuat rekomendasi.
        </div>
      )}

      {isLoading && (
        <div className="px-4 py-10 text-center text-sm text-ink-3">Memuat analisis…</div>
      )}

      {data && !isLoading && (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 fade-up">
            <KpiCard label="Net Sales" value={fmtRp(data.summary.net_sales)} sub={`${data.summary.orders} order`} />
            <KpiCard label="Laba SKU" value={fmtRp(data.summary.laba_sku)} sub={`${data.summary.sku_count} SKU`} />
            <KpiCard
              label="Cancel Rate"
              value={fmtPct(data.summary.cancel_rate_pct)}
              sub={`${data.summary.cancelled_orders} cancel`}
              tone={data.summary.cancel_rate_pct >= 20 ? 'danger' : data.summary.cancel_rate_pct >= 10 ? 'warning' : undefined}
            />
            <KpiCard
              label="Kerugian Retur"
              value={fmtRp(data.summary.retur_loss)}
              sub={`${data.summary.retur_count} retur · ${fmtPct(data.summary.retur_rate_pct)}`}
              tone={data.summary.retur_loss > 0 ? 'warning' : undefined}
            />
            <KpiCard
              label="Fake Order"
              value={`${data.summary.fake_orders}`}
              sub={`${fmtPct(data.summary.fake_rate_pct)} · biaya ${fmtRp(data.summary.fake_fee_cost)}`}
              tone={data.summary.fake_rate_pct > 5 ? 'warning' : undefined}
            />
            <KpiCard label="Biaya Iklan" value={fmtRp(data.summary.ads_loss)} sub="GMV ads total" />
            <KpiCard label="Promo Aktif" value={`${data.summary.active_promo_count}`} sub="campaign + voucher" />
            <KpiCard label="Periode" value={data.periode} sub={`analisis ${data.months_analyzed} bulan`} />
          </div>

          <div className="space-y-3 fade-up">
            <h2 className="font-display text-xl text-ink">Saran Tindakan ({data.recommendations.length})</h2>

            {data.recommendations.map((rec, i) => (
              <div
                key={i}
                className={`rounded-[10px] border bg-bg-2 px-5 py-4 ${
                  rec.priority === 'high'
                    ? 'border-danger/30'
                    : rec.priority === 'medium'
                      ? 'border-warning/30'
                      : 'border-border'
                }`}
              >
                <div className="flex items-start gap-3">
                  {(() => { const Ik = CATEGORY_ICON[rec.category] ?? IkonCircle; return <Ik size={16} strokeWidth={1.5} className="mt-0.5 shrink-0 text-ink-3" /> })()}
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 mb-1">
                      <span className={`text-[11px] px-1.5 py-0.5 rounded-[6px] font-medium border ${PRIORITY_BADGE[rec.priority]}`}>
                        Prioritas {PRIORITY_LABEL[rec.priority] ?? rec.priority}
                      </span>
                      <span className="text-[11px] text-ink-3">{rec.category}</span>
                    </div>
                    <h3 className="text-sm font-medium text-ink">{rec.title}</h3>
                    <p className="text-sm text-ink-2 mt-1.5 leading-relaxed">{rec.action}</p>
                    {rec.skus && rec.skus.length > 0 && (
                      <div className="mt-2.5 grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                        {rec.skus.map(s => (
                          <div key={s.sku} className="text-xs px-2.5 py-1.5 bg-bg-3 rounded-md">
                            <span className="font-mono text-ink-2">{s.sku}</span>
                            {s.name && <span className="text-ink-3"> · {s.name}</span>}
                            <span className="text-ink-3">
                              {' · '}margin {s.margin_pct}%{s.qty != null && ` · qty ${s.qty}`}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            ))}
          </div>

          {data.top_profit_sku.length > 0 && (
            <div className="rounded-[10px] border border-border bg-bg-2 fade-up">
              <div className="px-5 py-3.5 border-b border-border flex items-center justify-between">
                <span className="text-sm font-medium text-ink">Top 5 SKU Profit Tertinggi</span>
                {canCreatePromo && selectedSkus.size > 0 && (
                  <button
                    onClick={() => setPromoModalOpen(true)}
                    disabled={selectedSkus.size > 50}
                    className="text-xs font-medium text-white bg-danger px-3 py-1.5 rounded-[8px] hover:opacity-90 transition-opacity disabled:opacity-40"
                  >
                    Buat promo TikTok ({selectedSkus.size})
                  </button>
                )}
              </div>
              <table className="kartu-hp w-full text-sm">
                <thead>
                  <tr>
                    {canCreatePromo && (
                      <th className="w-10 px-4 py-2 border-b border-border"></th>
                    )}
                    {['SKU', 'Nama Produk', 'Qty', 'Net Sales', 'Laba', 'Margin %'].map(h => (
                      <th key={h} className="px-4 py-2 text-left text-[11px] font-medium text-ink-3 border-b border-border">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.top_profit_sku.map(s => (
                    <tr key={s.sku} className="border-b border-border last:border-0">
                      {canCreatePromo && (
                        <td className="px-4 py-2">
                          <input
                            type="checkbox"
                            checked={selectedSkus.has(s.sku)}
                            onChange={() => toggleSku(s.sku)}
                            className="accent-accent w-3.5 h-3.5"
                          />
                        </td>
                      )}
                      <td className="px-4 py-2 font-mono text-xs text-ink-2">{s.sku}</td>
                      <td className="px-4 py-2 text-ink">{s.name ?? '—'}</td>
                      <td className="px-4 py-2 text-ink-2">{s.qty}</td>
                      <td className="px-4 py-2 text-ink-2">{fmtRp(s.net_sales)}</td>
                      <td className="px-4 py-2 font-medium text-success">{fmtRp(s.profit)}</td>
                      <td className="px-4 py-2 text-ink-2">{s.margin_pct.toFixed(1)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {promoModalOpen && shopId && marketplace !== 'lazada' && (
            <PromoCreateModal
              marketplace={marketplace}
              shopId={shopId}
              initialSkus={
                (data.top_profit_sku ?? [])
                  .filter(s => selectedSkus.has(s.sku))
                  .map(s => ({ seller_sku: s.sku, nama_produk: s.name ?? null }))
              }
              onClose={() => setPromoModalOpen(false)}
              onSuccess={() => setSelectedSkus(new Set())}
            />
          )}
        </>
      )}
    </div>
  )
}

function KpiCard({ label, value, sub, tone }: {
  label: string; value: string; sub?: string
  tone?: 'danger' | 'warning'
}) {
  const valueCls = tone === 'danger' ? 'text-danger' : tone === 'warning' ? 'text-warning' : 'text-ink'
  return (
    <div className="rounded-[10px] border border-border bg-bg-2 px-4 py-3">
      <div className="text-[11px] text-ink-3 font-medium">{label}</div>
      <div className={`mt-1 text-lg font-medium ${valueCls} tabular-nums`}>{value}</div>
      {sub && <div className="mt-0.5 text-[11px] text-ink-3">{sub}</div>}
    </div>
  )
}
