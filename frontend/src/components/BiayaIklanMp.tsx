import { useQueries } from '@tanstack/react-query'
import { getProfitSummary } from '@/api'
import { fmtRp } from '@/utils/formatters'
import { LABEL_MP } from '@/config/marketplace'

const MP = ['tiktok', 'shopee', 'lazada'] as const

function bulanIni() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

export default function BiayaIklanMp() {
  const bulan = bulanIni()
  const hasil = useQueries({
    queries: MP.map(mp => ({
      queryKey: ['profit-summary', bulan, mp],
      queryFn: () => getProfitSummary(bulan, mp).then(r => r.data),
      staleTime: 5 * 60_000,
    })),
  })
  return (
    <section className="space-y-2">
      <h2 className="text-base font-medium text-ink">Biaya iklan bulan ini</h2>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {MP.map((mp, i) => {
          const d = hasil[i].data as { total_gmv_ads?: number; omzet?: number } | undefined
          const iklan = Math.abs(d?.total_gmv_ads ?? 0)
          const omzet = d?.omzet ?? 0
          return (
            <div key={mp} className="rounded-xl border border-border bg-bg-2 p-4">
              <div className="text-sm text-ink-3">{LABEL_MP[mp] ?? mp}</div>
              <div className="text-xl font-medium tabular-nums text-ink">{hasil[i].isLoading ? '…' : fmtRp(iklan)}</div>
              <div className="text-xs text-ink-3">
                {omzet > 0 ? `${((iklan / omzet) * 100).toFixed(1)}% dari omzet ${fmtRp(omzet)}` : 'belum ada omzet'}
              </div>
            </div>
          )
        })}
      </div>
      <p className="text-xs text-ink-3">TikTok tercatat saat statement GMV Max terbit; Shopee dan Lazada dari laporan iklan harian.</p>
    </section>
  )
}
