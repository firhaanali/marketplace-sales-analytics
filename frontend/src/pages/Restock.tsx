import { useState } from 'react'
import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { getRestock, type RestockItem } from '@/api'
import { fmtRp, fmtNum } from '@/utils/formatters'
import { PackageX } from 'lucide-react'
import { LABEL_MP_PENDEK } from '@/config/marketplace'

const URG_META: Record<string, { label: string; cls: string }> = {
  high:   { label: 'Mendesak', cls: 'bg-danger-bg text-danger border-danger/30' },
  medium: { label: 'Segera',   cls: 'bg-warning-bg text-warning border-warning/30' },
  low:    { label: 'Pantau',   cls: 'bg-bg-3 text-ink-3 border-ink-3/20' },
}
const PO_META = { label: 'Pre-order', cls: 'bg-accent/10 text-accent border-accent/30' }
const URG_FALLBACK = { label: '—', cls: 'bg-bg-3 text-ink-3 border-ink-3/20' }
const MP_LABEL = LABEL_MP_PENDEK

export default function Restock({ embedded = false }: { embedded?: boolean }) {
  const [lead, setLead] = useState(14)
  const [coverage, setCoverage] = useState(45)
  const [safety, setSafety] = useState(7)
  const [showAll, setShowAll] = useState(false)

  const { data, isError, isFetching, refetch } = useQuery({
    queryKey: ['restock', lead, coverage, safety, showAll],
    queryFn: () => getRestock({ lead_time_days: lead, coverage_days: coverage, safety_days: safety, include_all: showAll }).then(r => r.data),
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  })

  if (isError) return <div role="alert" className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">Rekomendasi restock tidak bisa dimuat. <button className="underline" onClick={() => refetch()}>Coba lagi</button></div>
  if (!data) return <p className="p-4 text-sm text-ink-3">Memuat rekomendasi restock…</p>

  const items = data?.items ?? []

  return (
    <div className={embedded ? "space-y-6" : "page-wide px-4 py-6 space-y-6"}>
      {!embedded && (
        <h1 className="text-xl font-medium text-ink flex items-center gap-2">
          <PackageX size={22} className="text-accent" /> Rekomendasi Restock
        </h1>
      )}

      <div className={`grid grid-cols-2 gap-3 ${(data?.pre_order?.sku ?? 0) > 0 ? 'lg:grid-cols-5' : 'sm:grid-cols-4'}`}>
        <Kpi label="Perlu Restock" value={String(data?.total ?? 0)} />
        <Kpi label="Mendesak" value={String(data?.by_urgency.high ?? 0)} danger />
        <Kpi label="Segera" value={String(data?.by_urgency.medium ?? 0)} warning />
        <Kpi label="Estimasi Modal Beli" value={fmtRp(data?.reorder_value_total ?? 0)} accent />
        {(data?.pre_order?.sku ?? 0) > 0 && (
          <Kpi label="Pre-order menunggu dibuat" value={`${fmtNum(data!.pre_order!.menunggu_dibuat)} unit`} />
        )}
      </div>

      <div className="bg-bg-2 rounded-xl border border-ink-3/10 p-4 flex flex-wrap gap-4 items-end">
        <Param label="Lead time (hari)" value={lead} onChange={setLead} hint="Lama stok baru sampai" />
        <Param label="Target coverage (hari)" value={coverage} onChange={setCoverage} hint="Stok untuk berapa hari" />
        <Param label="Safety (hari)" value={safety} onChange={setSafety} hint="Buffer aman" />
        <label className="flex items-center gap-2 text-sm text-ink-2 ml-auto">
          <input type="checkbox" checked={showAll} onChange={e => setShowAll(e.target.checked)} />
          Tampilkan semua (termasuk stok aman)
        </label>
      </div>

      {items.length === 0 ? (
        <div className="text-center py-16 text-ink-3">
          {isFetching ? 'Memuat…' : 'Tidak ada produk yang perlu restock'}
        </div>
      ) : (
        <>
        <div className="md:hidden bg-bg-2 rounded-xl border border-ink-3/10 divide-y divide-ink-3/10">
          {items.map((r, i) => <Kartu key={i} r={r} />)}
        </div>
        <div className="hidden md:block bg-bg-2 rounded-xl border border-ink-3/10 overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-ink-3 border-b border-ink-3/10">
                <th className="px-3 py-2.5 font-medium">Produk</th>
                <th className="px-3 py-2.5 font-medium text-right">Stok</th>
                <th className="px-3 py-2.5 font-medium text-right">Jual/bln</th>
                <th className="px-3 py-2.5 font-medium text-right">Habis dalam</th>
                <th className="px-3 py-2.5 font-medium text-right">Saran beli</th>
                <th className="px-3 py-2.5 font-medium text-right">Est. modal</th>
                <th className="px-3 py-2.5 font-medium">Status</th>
              </tr>
            </thead>
            <tbody>
              {items.map((r, i) => <Row key={i} r={r} />)}
            </tbody>
          </table>
        </div>
        </>
      )}

      {data?.generated_at && (
        <p className="text-xs text-ink-3/70 text-right">
          Diperbarui {new Date(data.generated_at).toLocaleString('id-ID')} · reorder point = jual/hari × (lead + safety)
        </p>
      )}
    </div>
  )
}

function Row({ r }: { r: RestockItem }) {
  const um = URG_META[r.urgency] ?? URG_FALLBACK
  const mps = Object.entries(r.stock_per_mp)
  return (
    <tr className="border-b border-ink-3/5 last:border-0">
      <td className="px-3 py-2.5">
        <div className="text-ink font-medium">{r.product_name}</div>
        <div className="text-[11px] text-ink-3">
          {r.canonical_sku}
          {mps.length > 0 && <span> · {mps.map(([m, s]) => `${MP_LABEL[m] ?? m}:${s}`).join(' ')}</span>}
        </div>
      </td>
      <td className="px-3 py-2.5 text-right text-ink">
        {fmtNum(r.stock)}
        <SumberStok r={r} />
      </td>
      <td className="px-3 py-2.5 text-right text-ink-2">{r.qty_mo}</td>
      {r.pre_order ? (
        <td colSpan={3} className="px-3 py-2.5 text-right text-ink-2">
          {fmtNum(r.menunggu_dibuat ?? 0)} unit menunggu dibuat
        </td>
      ) : (
        <>
          <td className="px-3 py-2.5 text-right">
            <span className={r.days_left != null && r.days_left <= 14 ? 'text-danger font-medium' : 'text-ink'}>
              {r.days_left != null ? `${r.days_left} hr` : '—'}
            </span>
          </td>
          <td className="px-3 py-2.5 text-right font-medium text-ink">{fmtNum(r.reorder_qty)}</td>
          <td className="px-3 py-2.5 text-right text-ink-2">{r.reorder_value != null ? fmtRp(r.reorder_value) : '—'}</td>
        </>
      )}
      <td className="px-3 py-2.5">
        <span className={`text-[11px] px-2 py-0.5 rounded-[6px] border ${r.pre_order ? PO_META.cls : um.cls}`}>{r.pre_order ? PO_META.label : um.label}</span>
      </td>
    </tr>
  )
}

/** Asal angka stok: Stok Gudang (sudah dihitung) atau stok kanal aktif terbanyak. */
function SumberStok({ r }: { r: RestockItem }) {
  if (!r.stock_source) return null
  return (
    <div className={`text-[11px] ${r.stock_source === 'gudang' ? 'text-accent' : 'text-ink-3'}`}
         title={r.stock_source === 'gudang' ? 'Tersedia di Stok Gudang' : 'Belum dihitung di Stok Gudang, stok kanal aktif terbanyak'}>
      {r.stock_source === 'gudang' ? 'gudang' : 'kanal'}
    </div>
  )
}

function Kartu({ r }: { r: RestockItem }) {
  const um = URG_META[r.urgency] ?? URG_FALLBACK
  const mps = Object.entries(r.stock_per_mp)
  return (
    <div className="px-4 py-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-ink font-medium">{r.product_name}</div>
          <div className="text-[11px] text-ink-3 break-all">{r.canonical_sku}</div>
        </div>
        <span className={`shrink-0 text-[11px] px-2 py-0.5 rounded-[6px] border ${r.pre_order ? PO_META.cls : um.cls}`}>{r.pre_order ? PO_META.label : um.label}</span>
      </div>
      {r.pre_order ? (
        <div className="mt-1.5 text-xs text-ink-2 tabular-nums">
          {fmtNum(r.menunggu_dibuat ?? 0)} unit menunggu dibuat · {r.pre_order_pct}% penjualan pre-order
        </div>
      ) : (
      <div className="mt-1.5 grid grid-cols-3 gap-2 text-xs tabular-nums">
        <div><div className="text-ink-3">Stok</div><div className="text-ink">{fmtNum(r.stock)}</div><SumberStok r={r} /></div>
        <div><div className="text-ink-3">Habis dalam</div>
          <div className={r.days_left != null && r.days_left <= 14 ? 'text-danger font-medium' : 'text-ink'}>
            {r.days_left != null ? `${r.days_left} hr` : '—'}
          </div>
        </div>
        <div><div className="text-ink-3">Saran beli</div><div className="font-medium text-ink">{fmtNum(r.reorder_qty)}</div></div>
      </div>
      )}
      <div className="mt-1 text-[11px] text-ink-3">
        Jual {r.qty_mo}/bln{r.reorder_value != null && <> · est. modal {fmtRp(r.reorder_value)}</>}
        {mps.length > 0 && <> · {mps.map(([m, s]) => `${MP_LABEL[m] ?? m} ${s}`).join(' · ')}</>}
      </div>
    </div>
  )
}

function Kpi({ label, value, danger, warning, accent }: {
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

function Param({ label, value, onChange, hint }: {
  label: string; value: number; onChange: (n: number) => void; hint: string
}) {
  return (
    <div>
      <label className="block text-xs text-ink-3 mb-1">{label}</label>
      <input type="number" value={value} onChange={e => onChange(Number(e.target.value))}
        className="w-28 px-3 py-1.5 rounded-lg bg-bg-3 border border-ink-3/15 text-ink text-base md:text-sm" />
      <div className="text-[11px] text-ink-3/70 mt-0.5">{hint}</div>
    </div>
  )
}
