import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getBusinessAnalysis } from '@/api'
import { fmtRp, fmtPct, fmtNum, bulanLabel, getLast6Months } from '@/utils/formatters'
import MarketplaceSwitcher from '@/components/MarketplaceSwitcher'
import { useSettingsStore } from '@/store/settingsStore'
import PembeliBerulang from '@/components/PembeliBerulang'
import type { BusinessAnalysis, InsightType, RecommendationPriority } from '@/types'

const MONTHS = getLast6Months()

export default function AnalisisBisnis() {
  const [bulan, setBulan] = useState<string>(MONTHS[0])
  const [marketplace, setMarketplace] = useState<string>('')
  const includeFake = useSettingsStore(s => s.includeFake)
  const showFakeOrderMenu = useSettingsStore(s => s.showFakeOrderMenu)

  const periodeParam = bulan === 'all' ? undefined : bulan
  const marketplaceParam = marketplace || undefined

  const { data, isLoading, error } = useQuery({
    queryKey: ['business-analysis', bulan, marketplace, includeFake],
    queryFn: () => getBusinessAnalysis(periodeParam, marketplaceParam, includeFake).then(res => res.data),
  })

  return (
    <div className="w-full space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between fade-up">
        <div>
          <h1 className="font-display text-3xl text-ink">Analisis Bisnis</h1>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <MarketplaceSwitcher value={marketplace} onChange={setMarketplace} />

          <select
            value={bulan}
            onChange={e => setBulan(e.target.value)}
            className="rounded-[10px] border border-border-2 bg-bg-2 px-3.5 py-2 text-sm text-ink"
          >
            <option value="all">All Data</option>
            {MONTHS.map(month => (
              <option key={month} value={month}>
                {bulanLabel(month)}
              </option>
            ))}
          </select>
        </div>
      </div>

      {isLoading && (
        <div className="rounded-[10px] border border-border bg-bg-2 p-6 text-sm text-ink-3">
          Memuat analisis bisnis...
        </div>
      )}

      {error && (
        <div className="rounded-[10px] border border-danger/30 bg-danger-bg p-6 text-sm text-danger">
          Gagal memuat analisis bisnis.
        </div>
      )}

      {!isLoading && data && (
        <>
          <HealthOverview data={data} showFakeOrderMenu={showFakeOrderMenu} />
          <ProfitBridge data={data} />
          <LossDrivers data={data} showFakeOrderMenu={showFakeOrderMenu} />
          <InsightsAndRecommendations data={data} />
          <ProductHealth data={data} />
        </>
      )}

      <PembeliBerulang />
    </div>
  )
}

function HealthOverview({ data, showFakeOrderMenu }: { data: BusinessAnalysis; showFakeOrderMenu: boolean }) {
  const statusLabel = {
    sehat: 'Sehat',
    cukup: 'Cukup',
    waspada: 'Waspada',
    bahaya: 'Bahaya',
    tidak_ada_data: 'Tidak ada data',
    belum_ada_penjualan: 'Belum ada penjualan',
  }[data.business_status]

  const statusClass = {
    sehat: 'text-success bg-success-bg border-success/30',
    cukup: 'text-ink bg-bg-2 border-border',
    waspada: 'text-warning bg-warning-bg border-warning/30',
    bahaya: 'text-danger bg-danger-bg border-danger/30',
    tidak_ada_data: 'text-ink-3 bg-bg-2 border-border',
    belum_ada_penjualan: 'text-warning bg-warning-bg border-warning/30',
  }[data.business_status]

  const statusHint = data.business_status === 'tidak_ada_data'
    ? 'Belum ada aktivitas pada filter ini'
    : data.business_status === 'belum_ada_penjualan'
      ? 'Ada biaya tercatat, tapi penjualan belum settle'
      : `Health score ${data.business_health_score}/100`

  const cols = showFakeOrderMenu ? 'xl:grid-cols-5' : 'xl:grid-cols-4'

  return (
    <div className={`grid grid-cols-1 gap-3.5 ${cols} fade-up-1`}>
      <div className={`rounded-[10px] border p-4 ${statusClass}`}>
        <div className="text-[11px] opacity-70">Status bisnis</div>
        <div className="mt-1 text-2xl font-medium">{statusLabel}</div>
        <div className="mt-1 text-xs opacity-75">{statusHint}</div>
      </div>

      <MetricCard
        label="Laba Bersih SKU"
        value={fmtRp(data.summary.laba_bersih_sku)}
        sub={`Margin SKU ${fmtPct(data.summary.margin_sku_pct)}`}
        positive={data.summary.laba_bersih_sku >= 0}
      />

      <MetricCard
        label="Laba Bisnis Bersih"
        value={fmtRp(data.summary.laba_bisnis)}
        sub={`Margin bisnis ${fmtPct(data.summary.margin_bisnis_pct)}`}
        positive={data.summary.laba_bisnis >= 0}
      />

      <MetricCard
        label="Biaya Iklan + Retur"
        value={fmtRp(data.costs.total_gmv_ads + data.costs.total_retur)}
        sub={`Ads ${fmtRp(data.costs.total_gmv_ads)} · Retur ${fmtRp(data.costs.total_retur)}`}
        positive={false}
      />

      {showFakeOrderMenu && (
        <MetricCard
          label="Fake Order Fee"
          value={fmtRp(data.costs.fake_order_fee_applied)}
          sub={`${fmtNum(data.fake_order.jumlah_fake_order)} fake order terdeteksi`}
          positive={data.costs.fake_order_fee_applied === 0}
        />
      )}
    </div>
  )
}

function ProfitBridge({ data }: { data: BusinessAnalysis }) {
  return (
    <section className="rounded-[10px] border border-border bg-bg-2 fade-up-2">
      <div className="border-b border-border px-5 py-3.5">
        <h2 className="text-sm font-medium text-ink">Profit Bridge</h2>
        <p className="mt-1 text-xs text-ink-3">
          Alur dari laba SKU sampai laba bisnis bersih.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-3 p-5 md:grid-cols-3 xl:grid-cols-6">
        {data.profit_bridge.map(item => (
          <div
            key={item.label}
            className={`rounded-[10px] border p-4 ${
              item.type === 'result'
                ? item.amount >= 0
                  ? 'border-success/30 bg-success-bg'
                  : 'border-danger/30 bg-danger-bg'
                : 'border-border bg-bg-3'
            }`}
          >
            <div className="text-[11px] text-ink-3">{item.label}</div>
            <div
              className={`mt-1 text-lg font-medium ${
                item.type === 'negative'
                  ? 'text-danger'
                  : item.type === 'result'
                    ? item.amount >= 0 ? 'text-success' : 'text-danger'
                    : 'text-success'
              }`}
            >
              {item.type === 'negative' ? '− ' : ''}
              {fmtRp(item.amount)}
            </div>
            <div className="mt-1 text-xs text-ink-3">{item.description}</div>
          </div>
        ))}
      </div>
    </section>
  )
}

function LossDrivers({ data, showFakeOrderMenu }: { data: BusinessAnalysis; showFakeOrderMenu: boolean }) {
  const drivers = showFakeOrderMenu
    ? data.loss_drivers
    : data.loss_drivers.filter(d => d.key !== 'fake_order')

  return (
    <section className="rounded-[10px] border border-border bg-bg-2 fade-up-2">
      <div className="border-b border-border px-5 py-3.5">
        <h2 className="text-sm font-medium text-ink">Penyebab Utama Kerugian</h2>
        <p className="mt-1 text-xs text-ink-3">
          Komponen biaya yang paling menggerus laba.
        </p>
      </div>

      <div className="divide-y divide-border">
        {drivers.map(driver => (
          <div key={driver.key} className="grid grid-cols-1 gap-2 px-5 py-4 md:grid-cols-[1fr_180px_160px] md:items-center">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <div className="font-medium text-ink">{driver.label}</div>
                <SeverityBadge severity={driver.severity} />
              </div>
              <div className="mt-1 text-xs text-ink-3">{driver.description}</div>
            </div>

            <div className="font-medium text-danger">
              − {fmtRp(driver.amount)}
            </div>

            <div className="text-sm text-ink-2">
              {fmtPct(driver.ratio_to_laba_sku_pct)} dari laba SKU
            </div>
          </div>
        ))}
      </div>
    </section>
  )
}

function InsightsAndRecommendations({ data }: { data: BusinessAnalysis }) {
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 fade-up-3">
      <section className="rounded-[10px] border border-border bg-bg-2">
        <div className="border-b border-border px-5 py-3.5">
          <h2 className="text-sm font-medium text-ink">Insight Otomatis</h2>
        </div>

        <div className="space-y-3 p-5">
          {data.insights.map((item, index) => (
            <div key={`${item.title}-${index}`} className={`rounded-[10px] border p-4 ${insightClass(item.type)}`}>
              <div className="font-medium">{item.title}</div>
              <div className="mt-1 text-xs opacity-80">{item.message}</div>
            </div>
          ))}
        </div>
      </section>

      <section className="rounded-[10px] border border-border bg-bg-2">
        <div className="border-b border-border px-5 py-3.5">
          <h2 className="text-sm font-medium text-ink">Rekomendasi Tindakan</h2>
        </div>

        <div className="space-y-3 p-5">
          {data.recommendations.map((item, index) => (
            <div key={`${item.title}-${index}`} className="rounded-[10px] border border-border bg-bg-3 p-4">
              <div className="flex flex-wrap items-center gap-2">
                <PriorityBadge priority={item.priority} />
                <div className="font-medium text-ink">{item.title}</div>
              </div>
              <div className="mt-1 text-xs leading-relaxed text-ink-3">{item.action}</div>
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}

function ProductHealth({ data }: { data: BusinessAnalysis }) {
  const products = data.product_health.danger_products.length
    ? data.product_health.danger_products
    : data.product_health.top_profit_products.slice(0, 8)

  return (
    <section className="rounded-[10px] border border-border bg-bg-2 fade-up-3">
      <div className="border-b border-border px-5 py-3.5">
        <h2 className="text-sm font-medium text-ink">Kesehatan Produk</h2>
        <p className="mt-1 text-xs text-ink-3">
          Produk dengan margin berbahaya/rugi ditampilkan lebih dulu.
        </p>
      </div>

      <div className="space-y-3 p-4 md:hidden">
        {products.map(product => (
          <div key={`${product.bulan}-${product.seller_sku}`} className="space-y-1 rounded-[10px] border border-border p-3 text-sm [overflow-wrap:anywhere]">
            <div className="font-medium text-ink">{product.seller_sku}</div>
            <ProductStatusBadge status={product.status} />
            <div className="text-ink-2">Qty: {fmtNum(product.qty)}</div>
            <div className="text-ink-2">Net Sales: {fmtRp(product.net_sales)}</div>
            <div className="text-ink-2">HPP: {fmtRp(product.hpp_total)}</div>
            <div className={`font-medium ${product.laba_bersih >= 0 ? 'text-success' : 'text-danger'}`}>Laba: {fmtRp(product.laba_bersih)}</div>
            <div className="text-ink-2">Margin: {fmtPct(product.margin_pct)}</div>
          </div>
        ))}
      </div>
      <div className="hidden overflow-x-auto md:block">
        <table className="kartu-hp w-full min-w-[900px] border-collapse text-sm">
          <thead>
            <tr>
              {['SKU', 'Qty', 'Net Sales', 'HPP', 'Laba', 'Margin', 'Status'].map(header => (
                <th
                  key={header}
                  className="border-b border-border px-4 py-3 text-left text-[11px] font-medium text-ink-3"
                >
                  {header}
                </th>
              ))}
            </tr>
          </thead>

          <tbody>
            {products.map(product => (
              <tr key={`${product.bulan}-${product.seller_sku}`} className="border-b border-border">
                <td className="px-4 py-3 font-medium text-ink">{product.seller_sku}</td>
                <td className="px-4 py-3 text-ink-2">{fmtNum(product.qty)}</td>
                <td className="px-4 py-3 text-ink-2">{fmtRp(product.net_sales)}</td>
                <td className="px-4 py-3 text-ink-2">{fmtRp(product.hpp_total)}</td>
                <td className={`px-4 py-3 font-medium ${product.laba_bersih >= 0 ? 'text-success' : 'text-danger'}`}>
                  {fmtRp(product.laba_bersih)}
                </td>
                <td className="px-4 py-3">{fmtPct(product.margin_pct)}</td>
                <td className="px-4 py-3">
                  <ProductStatusBadge status={product.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function MetricCard({
  label,
  value,
  sub,
  positive,
}: {
  label: string
  value: string
  sub?: string
  positive?: boolean
}) {
  return (
    <div className="rounded-[10px] border border-border bg-bg-2 p-4">
      <div className="text-[11px] text-ink-3">{label}</div>
      <div className={`mt-1 text-xl font-medium ${positive ? 'text-success' : 'text-danger'}`}>
        {value}
      </div>
      {sub && <div className="mt-1 text-xs text-ink-3">{sub}</div>}
    </div>
  )
}

function SeverityBadge({ severity }: { severity: string }) {
  const cls =
    severity === 'high'
      ? 'bg-danger-bg text-danger'
      : severity === 'medium'
        ? 'bg-warning-bg text-warning'
        : severity === 'low'
          ? 'bg-bg-3 text-ink-3'
          : 'bg-bg-3 text-ink-3'

  const label =
    severity === 'high'
      ? 'Tinggi'
      : severity === 'medium'
        ? 'Sedang'
        : severity === 'low'
          ? 'Rendah'
          : 'Tidak ada'

  return (
    <span className={`rounded-[6px] px-2 py-0.5 text-[11px] ${cls}`}>
      {label}
    </span>
  )
}

function PriorityBadge({ priority }: { priority: RecommendationPriority }) {
  const cls =
    priority === 'high'
      ? 'bg-danger-bg text-danger'
      : priority === 'medium'
        ? 'bg-warning-bg text-warning'
        : 'bg-bg-3 text-ink-3'

  const label =
    priority === 'high'
      ? 'Prioritas tinggi'
      : priority === 'medium'
        ? 'Prioritas sedang'
        : 'Prioritas rendah'

  return (
    <span className={`rounded-[6px] px-2 py-0.5 text-[11px] ${cls}`}>
      {label}
    </span>
  )
}

function ProductStatusBadge({ status }: { status: string }) {
  const cls =
    status === 'rugi' || status === 'bahaya'
      ? 'bg-danger-bg text-danger'
      : status === 'tipis'
        ? 'bg-warning-bg text-warning'
        : 'bg-success-bg text-success'

  const labelMap: Record<string, string> = {
    rugi: 'Rugi',
    bahaya: 'Bahaya',
    tipis: 'Tipis',
    cukup: 'Cukup',
    sehat: 'Sehat',
    sangat_sehat: 'Sangat Sehat',
  }

  return (
    <span className={`rounded-[6px] px-2 py-0.5 text-[11px] ${cls}`}>
      {labelMap[status] ?? status}
    </span>
  )
}

function insightClass(type: InsightType) {
  if (type === 'danger') return 'border-danger/30 bg-danger-bg text-danger'
  if (type === 'warning') return 'border-warning/30 bg-warning-bg text-warning'
  if (type === 'success') return 'border-success/30 bg-success-bg text-success'
  return 'border-border bg-bg-3 text-ink-2'
}