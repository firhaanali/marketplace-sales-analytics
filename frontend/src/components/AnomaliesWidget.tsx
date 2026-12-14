import { Search } from 'lucide-react'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getAnomalies } from '@/api'
import { fmtRp } from '@/utils/formatters'

export default function AnomaliesWidget() {
  const [expanded, setExpanded] = useState(false)
  const [activeTab, setActiveTab] = useState<'price' | 'buyer' | 'negative'>('price')

  const { data } = useQuery({
    queryKey: ['anomalies'],
    queryFn:  () => getAnomalies().then(r => r.data),
    retry:    1,
    staleTime: 10 * 60 * 1000,
  })

  if (!data || data.total === 0) return null

  const tabs = [
    { key: 'price'    as const, label: 'Harga Outlier',  count: data.price_outliers.length },
    { key: 'buyer'    as const, label: 'Buyer Burst',     count: data.buyer_bursts.length },
    { key: 'negative' as const, label: 'Net Sales <0',     count: data.negative_sales.length },
  ].filter(t => t.count > 0)

  return (
    <div className="rounded-[10px] border border-warning/30 bg-warning-bg/20 overflow-hidden">
      <button
        type="button"
        onClick={() => setExpanded(e => !e)}
        className="w-full px-4 py-2.5 flex items-center justify-between hover:bg-warning-bg/30 transition-colors"
      >
        <div className="flex items-center gap-2.5">
          <Search size={16} strokeWidth={1.5} className="text-warning" />
          <span className="text-sm font-medium text-warning">Transaksi perlu review</span>
          <span className="text-[11px] text-ink-3 tabular-nums">
            {data.total} anomali
          </span>
        </div>
        <span className="text-[11px] text-ink-3">{expanded ? 'Tutup' : 'Lihat'}</span>
      </button>

      {expanded && (
        <div className="border-t border-warning/30 bg-bg-2">
          <div className="flex gap-1 px-2 border-b border-border">
            {tabs.map(t => (
              <button
                key={t.key}
                onClick={() => setActiveTab(t.key)}
                className={`px-3 py-2 text-xs transition-colors -mb-px border-b-2 ${
                  activeTab === t.key
                    ? 'text-warning border-warning font-medium'
                    : 'text-ink-3 border-transparent hover:text-ink'
                }`}
              >
                {t.label} <span className="text-[11px] opacity-70">({t.count})</span>
              </button>
            ))}
          </div>

          <div className="max-h-[400px] overflow-y-auto">
            {activeTab === 'price' && data.price_outliers.length > 0 && (
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-bg-3 border-b border-border">
                  <tr>
                    {['Order', 'SKU', 'Qty', 'Unit Price', 'Median', 'Ratio', 'Tgl'].map(h => (
                      <th key={h} className="px-3 py-2 text-left text-xs text-ink-3 font-medium">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {data.price_outliers.map(o => (
                    <tr key={o.order_item_key} className={o.severity === 'high' ? 'bg-danger-bg/20' : ''}>
                      <td className="px-3 py-2 font-mono text-[11px] text-ink-3">{o.order_id.slice(-10)}</td>
                      <td className="px-3 py-2 text-xs">
                        <div className="font-medium text-ink">{o.seller_sku}</div>
                        {o.product_name && <div className="text-[11px] text-ink-3 truncate max-w-[200px]">{o.product_name.slice(0, 40)}</div>}
                      </td>
                      <td className="px-3 py-2 text-xs text-ink-2">{o.quantity}</td>
                      <td className="px-3 py-2 text-xs font-medium text-ink tabular-nums">{fmtRp(o.unit_price)}</td>
                      <td className="px-3 py-2 text-xs text-ink-2">{fmtRp(o.median_price)}</td>
                      <td className="px-3 py-2">
                        <span className={`text-[11px] font-medium tabular-nums ${o.ratio >= 1 ? 'text-danger' : 'text-warning'}`}>
                          {o.ratio.toFixed(1)}x
                        </span>
                      </td>
                      <td className="px-3 py-2 text-[11px] text-ink-3 whitespace-nowrap">
                        {o.paid_time ? new Date(o.paid_time).toLocaleDateString('id-ID', { day:'2-digit', month:'short' }) : '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}

            {activeTab === 'buyer' && data.buyer_bursts.length > 0 && (
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-bg-3 border-b border-border">
                  <tr>
                    {['Buyer', 'Order Count', 'Durasi', 'Dari', 'Sampai'].map(h => (
                      <th key={h} className="px-3 py-2 text-left text-xs text-ink-3 font-medium">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {data.buyer_bursts.map(b => (
                    <tr key={b.buyer_username} className={b.severity === 'high' ? 'bg-danger-bg/20' : ''}>
                      <td className="px-3 py-2 text-xs font-mono text-ink">{b.buyer_username}</td>
                      <td className="px-3 py-2">
                        <span className={`text-[11px] font-medium tabular-nums ${b.severity === 'high' ? 'text-danger' : 'text-warning'}`}>
                          {b.order_count} order
                        </span>
                      </td>
                      <td className="px-3 py-2 text-xs text-ink-2">{b.duration_hours}h</td>
                      <td className="px-3 py-2 text-[11px] text-ink-3 whitespace-nowrap">
                        {new Date(b.first_paid).toLocaleString('id-ID', { day:'2-digit', month:'short', hour:'2-digit', minute:'2-digit' })}
                      </td>
                      <td className="px-3 py-2 text-[11px] text-ink-3 whitespace-nowrap">
                        {new Date(b.last_paid).toLocaleString('id-ID', { day:'2-digit', month:'short', hour:'2-digit', minute:'2-digit' })}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}

            {activeTab === 'negative' && data.negative_sales.length > 0 && (
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-bg-3 border-b border-border">
                  <tr>
                    {['Order', 'SKU', 'Qty', 'Net Sales', 'Tgl'].map(h => (
                      <th key={h} className="px-3 py-2 text-left text-xs text-ink-3 font-medium">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {data.negative_sales.map(n => (
                    <tr key={n.order_item_key} className="bg-danger-bg/20">
                      <td className="px-3 py-2 font-mono text-[11px] text-ink-3">{n.order_id.slice(-10)}</td>
                      <td className="px-3 py-2 text-xs">
                        <div className="font-medium text-ink">{n.seller_sku}</div>
                        {n.product_name && <div className="text-[11px] text-ink-3 truncate max-w-[200px]">{n.product_name.slice(0, 40)}</div>}
                      </td>
                      <td className="px-3 py-2 text-xs text-ink-2">{n.quantity}</td>
                      <td className="px-3 py-2 text-xs font-medium text-danger tabular-nums">{fmtRp(n.net_sales)}</td>
                      <td className="px-3 py-2 text-[11px] text-ink-3 whitespace-nowrap">
                        {n.paid_time ? new Date(n.paid_time).toLocaleDateString('id-ID', { day:'2-digit', month:'short' }) : '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
