import { ChevronRight as IkonChevronRight } from 'lucide-react'
import { useState, useMemo } from 'react'
import { useBatasHP } from '@/hooks/useBatasHP'
import MuatLagi from '@/components/MuatLagi'
import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { getPriceUplift, type PriceUpliftItem } from '@/api'
import { fmtRp, fmtNum, bulanLabel, getLast6Months } from '@/utils/formatters'

type View = 'sku' | 'produk'

type ProdGroup = {
  name: string
  rows: PriceUpliftItem[]
  qty: number
  avg_net_w: number
  margin_now_pct: number
}

export default function AnalisisHarga() {
  const [bulan, setBulan]         = useState('')
  const [marketplace, setMp]      = useState('')
  const [target, setTarget]       = useState(25)
  const [voucher, setVoucher]     = useState(6)
  const [view, setView]           = useState<View>('produk')
  const [expanded, setExpanded]   = useState<Set<string>>(new Set())

  const months = useMemo(() => getLast6Months(), [])

  const { data, isFetching, isError, refetch } = useQuery({
    queryKey: ['price-uplift', bulan, marketplace, target, voucher],
    queryFn: () => getPriceUplift({
      bulan: bulan || undefined,
      marketplace: marketplace || undefined,
      target_margin_pct: target,
      voucher_pct: voucher,
    }).then(r => r.data),
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  })

  const items = useMemo(() => data?.items ?? [], [data])

  const groups = useMemo<ProdGroup[]>(() => {
    const map = new Map<string, ProdGroup & { netSum: number }>()
    for (const r of items) {
      const key = r.nama_produk?.trim() || r.seller_sku
      let g = map.get(key)
      if (!g) { g = { name: key, rows: [], qty: 0, avg_net_w: 0, margin_now_pct: 0, netSum: 0 }; map.set(key, g) }
      g.rows.push(r); g.qty += r.qty; g.netSum += r.avg_net * r.qty
    }
    return Array.from(map.values()).map(g => ({
      ...g,
      avg_net_w: g.qty ? Math.round(g.netSum / g.qty) : 0,
      margin_now_pct: g.rows.reduce((s, r) => s + r.margin_now_pct * r.qty, 0) / (g.qty || 1),
    })).sort((a, b) => a.margin_now_pct - b.margin_now_pct)
  }, [items])
  const lihatGroups = useBatasHP(groups, 15, `${view}`)
  const lihatItems = useBatasHP(items, 15, `${view}`)

  const toggle = (n: string) => setExpanded(p => { const s = new Set(p); s.has(n) ? s.delete(n) : s.add(n); return s })

  const marginColor = (m: number) => m < 15 ? 'text-danger' : m < 25 ? 'text-warning' : 'text-success'

  if (isError) {
    return (
      <div className="p-6 lg:p-8 page-wide space-y-6">
        <div role="alert" className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">
          Analisis harga tidak bisa dimuat.{' '}
          <button className="underline font-medium hover:text-danger/80" onClick={() => refetch()}>Coba lagi</button>
        </div>
      </div>
    )
  }

  return (
    <div className="p-6 lg:p-8 page-wide space-y-6">
      <header>
        <h1 className="text-2xl font-medium text-ink">Analisis Harga</h1>
        <p className="hidden sm:block text-sm text-ink-3 mt-1">Harga set agar margin sehat, dari penjualan bulan penuh terakhir setelah fee marketplace.</p>
      </header>

      <section className="bg-bg-2 border border-border rounded-[12px] p-5 grid grid-cols-2 lg:grid-cols-5 gap-4">
        <div>
          <label className="block text-xs font-medium text-ink-2 mb-1.5">Bulan Acuan</label>
          <select value={bulan} onChange={e => setBulan(e.target.value)}
            className="w-full px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-sm text-ink focus:outline-none focus:border-accent">
            <option value="">Bulan penuh terakhir</option>
            {months.map(m => <option key={m} value={m}>{bulanLabel(m)}</option>)}
          </select>
        </div>
        <div>
          <label className="block text-xs font-medium text-ink-2 mb-1.5">Marketplace</label>
          <select value={marketplace} onChange={e => setMp(e.target.value)}
            className="w-full px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-sm text-ink focus:outline-none focus:border-accent">
            <option value="">Semua</option>
            <option value="tiktok">TikTok</option>
            <option value="shopee">Shopee</option>
            <option value="lazada">Lazada</option>
          </select>
        </div>
        <div>
          <label className="block text-xs font-medium text-ink-2 mb-1.5">Target Margin Net %</label>
          <input type="number" min={0} max={80} value={target} onChange={e => setTarget(Number(e.target.value))}
            className="w-full px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-base md:text-sm text-ink focus:outline-none focus:border-accent" />
        </div>
        <div>
          <label className="block text-xs font-medium text-ink-2 mb-1.5">Cadangan Voucher %</label>
          <input type="number" min={0} max={50} value={voucher} onChange={e => setVoucher(Number(e.target.value))}
            className="w-full px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-base md:text-sm text-ink focus:outline-none focus:border-accent" />
          <p className="text-[11px] text-ink-3 mt-1">Selisih harga set → net (voucher seller)</p>
        </div>
        <div className="flex items-end">
          <div className="text-xs text-ink-3">
            {data && <>Acuan: <strong className="text-ink">{bulanLabel(data.bulan)}</strong><br/>
              <span className="text-warning">{data.perlu_naik}</span> dari {data.total_sku} SKU perlu naik harga</>}
          </div>
        </div>
      </section>

      <section className="bg-bg-2 border border-border rounded-[12px] overflow-hidden">
        <div className="px-5 py-3 border-b border-border flex items-center justify-between">
          <h2 className="text-sm font-medium text-ink">
            Rekomendasi Harga {view === 'produk' ? 'per Produk' : 'per SKU'}
            {isFetching && <span className="ml-2 text-[11px] text-ink-3 animate-pulse">memuat…</span>}
          </h2>
          <div className="flex items-center gap-1 bg-bg-3 rounded-[8px] p-0.5">
            {(['sku', 'produk'] as const).map(m => (
              <button key={m} onClick={() => setView(m)}
                className={`px-3 py-1 text-[11px] font-medium rounded-[6px] ${view === m ? 'bg-accent text-ink' : 'text-ink-3 hover:text-ink'}`}>
                {m === 'sku' ? 'Per SKU' : 'Per Produk'}
              </button>
            ))}
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="kartu-hp w-full text-xs min-w-[820px]">
            <thead className="bg-bg-3/50">
              <tr className="text-left text-ink-3 text-[11px]">
                <th className="px-4 py-2 font-medium">{view === 'produk' ? 'Produk' : 'SKU'}</th>
                <th className="px-3 py-2 font-medium text-right">Qty</th>
                <th className="px-3 py-2 font-medium text-right">Harga Set (est)</th>
                <th className="px-3 py-2 font-medium text-right">Harga Laku (net)</th>
                <th className="px-3 py-2 font-medium text-right">HPP</th>
                <th className="px-3 py-2 font-medium text-right">Fee%</th>
                <th className="px-3 py-2 font-medium text-right">Margin Skrg</th>
                <th className="px-3 py-2 font-medium text-right">Saran Harga Set</th>
                <th className="px-3 py-2 font-medium text-right">Naik</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {items.length === 0 && (
                <tr><td colSpan={9} className="px-4 py-8 text-center text-ink-3">Belum ada data untuk acuan ini</td></tr>
              )}

              {view === 'produk' && lihatGroups.tampil.flatMap(g => {
                const open = expanded.has(g.name)
                const uniqPrices = Array.from(new Set(g.rows.filter(r => r.suggested_set_price).map(r => r.suggested_set_price)))
                const uniformPrice = uniqPrices.length === 1 ? uniqPrices[0] : null
                const head = (
                  <tr key={`g_${g.name}`} onClick={() => toggle(g.name)} className="cursor-pointer hover:bg-bg-3/40 bg-bg-3/20">
                    <td className="px-4 py-2.5 font-medium text-ink">
                      <IkonChevronRight size={14} strokeWidth={1.5} className={`inline-block text-ink-3 transition-transform ${open ? 'rotate-90' : ''}`} />
                      {g.name} <span className="text-[11px] text-ink-3">{g.rows.length} SKU</span>
                    </td>
                    <td className="px-3 py-2.5 text-right text-ink-2">{fmtNum(g.qty)}</td>
                    <td className="px-3 py-2.5 text-right text-ink-3">{fmtRp(Math.round(g.avg_net_w / (1 - voucher / 100)))}</td>
                    <td className="px-3 py-2.5 text-right text-ink-2">{fmtRp(g.avg_net_w)}</td>
                    <td className="px-3 py-2.5 text-right text-ink-3">—</td>
                    <td className="px-3 py-2.5 text-right text-ink-3">—</td>
                    <td className={`px-3 py-2.5 text-right font-medium ${marginColor(g.margin_now_pct)}`}>{g.margin_now_pct.toFixed(1)}%</td>
                    <td className="px-3 py-2.5 text-right font-medium text-warning">
                      {uniformPrice ? fmtRp(uniformPrice) : <span className="text-ink-3 font-normal">lihat per SKU</span>}
                    </td>
                    <td className="px-3 py-2.5 text-right text-ink-3">{uniformPrice ? 'seragam' : '—'}</td>
                  </tr>
                )
                if (!open) return [head]
                return [head, ...g.rows.map(r => rowSku(r, true))]
              })}

              {view === 'sku' && lihatItems.tampil.map(r => rowSku(r, false))}
            </tbody>
          </table>
        </div>
        <div className="p-3 md:hidden"><MuatLagi sisa={view === 'sku' ? lihatItems.sisa : lihatGroups.sisa} onClick={view === 'sku' ? lihatItems.lagi : lihatGroups.lagi} /></div>
      </section>

      <details className="bg-bg-2/50 border border-border rounded-[10px] text-xs text-ink-3">
        <summary className="px-4 py-2.5 cursor-pointer text-ink-2 font-medium select-none">Cara baca</summary>
        <div className="px-4 pb-3 space-y-1">
          <p><b>Harga Laku</b> = harga net setelah diskon (data nyata). <b>Saran Harga Set</b> = harga yg perlu dinaikkan agar margin capai target, <b className="text-success">hanya naik</b>, kalau cukup → "Pertahankan".</p>
          <p>Saran <b>seragam per produk</b> (HPP sama). Acuan = bulan penuh terakhir. Margin merah &lt;15% · kuning &lt;25% · hijau ≥25%. Kemahalan? Turunkan Target Margin.</p>
        </div>
      </details>
    </div>
  )

  function rowSku(r: PriceUpliftItem, indent: boolean) {
    const needsRaise = r.uplift_pct != null && r.uplift_pct > 0
    return (
      <tr key={`s_${r.seller_sku}`} className={indent ? 'bg-bg/20' : 'hover:bg-bg-3/30'}>
        <td className={`px-4 py-2 text-ink-2 ${indent ? 'pl-10 [font-size:0.95em]' : ''}`}>{r.seller_sku}</td>
        <td className="px-3 py-2 text-right text-ink-2">{r.qty}</td>
        <td className="px-3 py-2 text-right text-ink-3">{fmtRp(r.current_set_est)}</td>
        <td className="px-3 py-2 text-right text-ink-2">{fmtRp(r.avg_net)}</td>
        <td className="px-3 py-2 text-right text-ink-3">{r.hpp ? fmtRp(r.hpp) : '—'}</td>
        <td className="px-3 py-2 text-right text-ink-3">{r.fee_rate_pct}%</td>
        <td className={`px-3 py-2 text-right font-medium ${marginColor(r.margin_now_pct)}`}>{r.margin_now_pct.toFixed(1)}%</td>
        <td className="px-3 py-2 text-right font-medium">
          {r.no_hpp ? <span className="text-danger text-[11px]">HPP belum diset</span>
            : !r.feasible ? <span className="text-danger text-[11px]">tak feasible, turunkan target</span>
            : needsRaise ? <span className="text-warning">{fmtRp(r.suggested_set_price)}</span>
            : <span className="text-success text-[11px]">Pertahankan</span>}
        </td>
        <td className="px-3 py-2 text-right">
          {!r.feasible || r.no_hpp ? '—'
            : needsRaise ? <span className="text-warning font-medium">+{r.uplift_pct!.toFixed(0)}%</span>
            : <span className="text-success">—</span>}
        </td>
      </tr>
    )
  }
}
