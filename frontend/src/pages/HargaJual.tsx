import { useState, useMemo, useEffect, useRef } from 'react'
import { useBatasHP } from '@/hooks/useBatasHP'
import MuatLagi from '@/components/MuatLagi'
import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { ChevronRight, ChevronDown } from 'lucide-react'
import { getListedPrices, type ListedPriceItem } from '@/api'
import { fmtRp } from '@/utils/formatters'

type MP = 'tiktok' | 'shopee' | 'lazada'
const MARKETPLACES: { id: MP; label: string }[] = [
  { id: 'tiktok', label: 'TikTok' },
  { id: 'shopee', label: 'Shopee' },
  { id: 'lazada', label: 'Lazada' },
]

type Side = { price: number | null; original: number | null; stock: number; fromPromo: boolean
  promoSementara?: boolean; promoNama?: string; promoBerakhir?: string | null; normalized: boolean
  hargaTx?: number | null; txN?: number }
type PivotRow = { key: string; seller_sku: string; product_name: string; hpp: number | null; sides: Partial<Record<MP, Side>> }
type Range = { min: number; max: number; count: number }
type ProdRow = { key: string; product_name: string; ranges: Partial<Record<MP, Range>>; children: PivotRow[] }

type Mode = 'sku' | 'produk'
type StatusFilter = 'aktif' | 'nonaktif' | 'semua'

function fmtWaktu(iso: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  const diffMin = Math.round((Date.now() - d.getTime()) / 60000)
  if (diffMin < 60) return `${diffMin}m lalu`
  if (diffMin < 1440) return `${Math.round(diffMin / 60)}j lalu`
  return `${Math.round(diffMin / 1440)}h lalu`
}
const mean = (xs: number[]): number | null => xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null

export default function HargaJual() {
  const [search, setSearch]     = useState('')
  const [feeBuka, setFeeBuka]   = useState(false)
  const [mode, setMode]         = useState<Mode>('produk')
  const [status, setStatus]     = useState<StatusFilter>('aktif')
  const [tampilHabis, setTampilHabis] = useState(false)
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  const [aff, setAff]           = useState<Record<MP, number>>({ tiktok: 15, shopee: 5, lazada: 0 })
  const [fees, setFees]         = useState<Record<MP, number>>({ tiktok: 20, shopee: 11, lazada: 8 })

  const { data, isFetching } = useQuery({
    queryKey: ['listed-prices'],
    queryFn : () => getListedPrices().then(r => r.data),
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  })

  const feeInited = useRef(false)
  useEffect(() => {
    if (!feeInited.current && data?.fee_rates) {
      setFees(f => ({
        tiktok: data.fee_rates.tiktok ?? f.tiktok,
        shopee: data.fee_rates.shopee ?? f.shopee,
        lazada: data.fee_rates.lazada ?? f.lazada,
      }))
      setAff(a => ({
        tiktok: data.affiliate_rates?.tiktok ?? a.tiktok,
        shopee: data.affiliate_rates?.shopee ?? a.shopee,
        lazada: 0,
      }))
      feeInited.current = true
    }
  }, [data])

  const q = search.toLowerCase().trim()

  const laba = (harga: number | null | undefined, hpp: number | null | undefined, mp: MP): { v: number; m: number } | null => {
    if (harga == null || hpp == null) return null
    const v = harga - hpp - harga * ((fees[mp] + aff[mp]) / 100)
    return { v, m: harga > 0 ? (v / harga) * 100 : 0 }
  }

  const items = useMemo<ListedPriceItem[]>(() => {
    let arr = (data?.items ?? []) as ListedPriceItem[]
    if (status === 'aktif')    arr = arr.filter(i => i.is_active)
    if (status === 'nonaktif') arr = arr.filter(i => !i.is_active)
    if (q) arr = arr.filter(i => i.seller_sku.toLowerCase().includes(q) || i.product_name.toLowerCase().includes(q))
    return arr
  }, [data, q, status])

  const pivot = useMemo<PivotRow[]>(() => {
    const map = new Map<string, PivotRow>()
    for (const it of items) {
      const canon = it.canonical_sku || it.seller_sku
      const key = canon || `${it.marketplace}:prod:${it.product_name}`
      if (!map.has(key)) map.set(key, { key, seller_sku: canon, product_name: it.product_name, hpp: it.hpp, sides: {} })
      const row = map.get(key)!
      row.sides[it.marketplace as MP] = { price: it.price, original: it.original_price, stock: it.stock, fromPromo: it.from_promo, promoSementara: it.promo_sementara,
        promoNama: it.promo_nama, promoBerakhir: it.promo_berakhir, normalized: it.normalized,
        hargaTx: it.harga_transaksi, txN: it.transaksi_dipakai }
      if (row.hpp == null && it.hpp != null) row.hpp = it.hpp
      if (!row.product_name && it.product_name) row.product_name = it.product_name
    }
    return [...map.values()].sort((a, b) => (a.product_name || a.seller_sku).localeCompare(b.product_name || b.seller_sku))
  }, [items])

  const prodKey = (r: PivotRow): string => {
    const sku = (r.seller_sku || '').trim()
    if (sku) {
      const base = sku.split(/[-\s]/)[0].replace(/\d+$/, '').toLowerCase()
      if (base) return base
    }
    return 'n:' + (r.product_name || '').toLowerCase().trim()
  }
  const grouped = useMemo<ProdRow[]>(() => {
    const map = new Map<string, ProdRow>()
    for (const r of pivot) {
      const key = prodKey(r)
      if (!map.has(key)) map.set(key, { key, product_name: r.product_name || r.seller_sku, ranges: {}, children: [] })
      const g = map.get(key)!
      if (r.product_name && (!g.product_name || r.product_name.length < g.product_name.length)) g.product_name = r.product_name
      g.children.push(r)
      for (const { id } of MARKETPLACES) {
        const p = r.sides[id]?.price
        if (p == null) continue
        const cur = g.ranges[id]
        g.ranges[id] = cur ? { min: Math.min(cur.min, p), max: Math.max(cur.max, p), count: cur.count + 1 } : { min: p, max: p, count: 1 }
      }
    }
    return [...map.values()].sort((a, b) => a.product_name.localeCompare(b.product_name))
  }, [pivot])

  const stokSku = (r: PivotRow) => Object.values(r.sides).reduce((t, x) => t + (x?.stock ?? 0), 0)
  const pivotTampil = useMemo(() => (tampilHabis ? pivot : pivot.filter(r => stokSku(r) > 0)), [pivot, tampilHabis])
  const groupedTampil = useMemo(
    () => (tampilHabis ? grouped : grouped.filter(g => g.children.some(c => stokSku(c) > 0))), [grouped, tampilHabis])

  const multiCount = mode === 'sku'
    ? pivotTampil.filter(r => Object.values(r.sides).filter(s => s?.price != null).length >= 2).length
    : groupedTampil.filter(r => Object.keys(r.ranges).length >= 2).length
  const rowCount = mode === 'sku' ? pivotTampil.length : groupedTampil.length
  const lihatSku = useBatasHP(pivotTampil, 15, mode)
  const lihatProd = useBatasHP(groupedTampil, 15, mode)
  const jumlahHabis = mode === 'sku' ? pivot.length - pivotTampil.length : grouped.length - groupedTampil.length

  const toggle = (key: string) => setExpanded(prev => { const n = new Set(prev); n.has(key) ? n.delete(key) : n.add(key); return n })

  function labaLine(harga: number | null | undefined, hpp: number | null | undefined, mp: MP) {
    const l = laba(harga, hpp, mp)
    if (!l) return <div className="text-[11px] text-ink-3">laba: HPP belum diset</div>
    return <div className={`text-[11px] font-medium ${l.v >= 0 ? 'text-success' : 'text-danger'}`}>laba {fmtRp(l.v)} ({l.m.toFixed(0)}%)</div>
  }

  function priceCell(side: Side | undefined, hpp: number | null, mp: MP) {
    if (!side || side.price == null) return <span className="text-ink-3">—</span>
    return (
      <div>
        <div className="text-ink font-medium">
          {fmtRp(side.price)}
          {side.fromPromo && (
            side.promoSementara
              ? <span className="ml-1 text-[11px] font-medium text-warning align-middle"
                      title={`${side.promoNama ?? 'Flash sale'}, harga ini SEMENTARA`}>FLASH</span>
              : <span className="ml-1 text-[11px] font-medium text-accent align-middle"
                      title={side.promoNama ?? 'Promo aktif'}>DISKON</span>
          )}
          {side.normalized && <span className="ml-1 text-[11px] font-medium text-ink-3 align-middle" title="Harga disesuaikan ke harga diskon varian lain">≈</span>}
        </div>
        {side.original != null && side.original > side.price && (
          <div className="text-[11px] text-ink-3 line-through">{fmtRp(side.original)}</div>
        )}
        {side.hargaTx != null && (
          <div className="text-[11px] text-ink-2" title="Median net_sales/qty pesanan 90 hari terakhir, harga yang benar-benar dibayar pembeli">
            laku {fmtRp(side.hargaTx)} · {side.txN} pesanan
          </div>
        )}
        {labaLine(side.hargaTx ?? side.price, hpp, mp)}
        <div className={`text-[11px] ${side.stock > 0 ? 'text-ink-3' : 'text-danger'}`}>stok {side.stock}</div>
      </div>
    )
  }

  function rangeCell(r: ProdRow, mp: MP) {
    const range = r.ranges[mp]
    if (!range) return <span className="text-ink-3">—</span>
    const prices = r.children.map(c => c.sides[mp]?.hargaTx ?? c.sides[mp]?.price).filter((x): x is number => x != null)
    const hpps = r.children.map(c => c.hpp).filter((x): x is number => x != null)
    const totalStok = r.children.reduce((s, c) => s + (c.sides[mp]?.stock ?? 0), 0)
    return (
      <div>
        <div className="text-ink font-medium">{range.min === range.max ? fmtRp(range.min) : `${fmtRp(range.min)} – ${fmtRp(range.max)}`}</div>
        <div className="text-[11px] text-ink-3">{range.count} SKU · stok {totalStok}</div>
        {labaLine(mean(prices), mean(hpps), mp)}
      </div>
    )
  }

  function ekspor() {
    const hasil = (hrg: number | null, hpp: number | null, f: number) =>
      hrg == null || hpp == null || !hrg ? '' : Math.round(((hrg * (1 - f / 100) - hpp) / hrg) * 100)
    const kol = ['Produk', 'HPP rata-rata']
    for (const { label } of MARKETPLACES) kol.push(`${label} harga min`, `${label} harga maks`, `${label} stok`, `${label} laba %`)
    kol.push('Stok total')
    const baris = grouped.map(g => {
      const hpp = mean(g.children.map(c => c.hpp).filter((x): x is number => x != null))
      let total = 0
      const sel: (string | number)[] = [g.product_name, hpp != null ? Math.round(hpp) : '']
      for (const { id } of MARKETPLACES) {
        const sisi = g.children.map(c => c.sides[id]).filter((x): x is Side => !!x)
        const hrg = sisi.map(x => x.price).filter((x): x is number => x != null)
        const stok = sisi.reduce((t, x) => t + x.stock, 0)
        total += stok
        const rata = mean(hrg)
        sel.push(hrg.length ? Math.min(...hrg) : '', hrg.length ? Math.max(...hrg) : '', sisi.length ? stok : '',
          hasil(rata, hpp, fees[id] + aff[id]))
      }
      sel.push(total)
      return sel
    })
    const esc = (v: string | number) => `"${String(v).replace(/"/g, '""')}"`
    const csv = [kol, ...baris].map(r => r.map(esc).join(',')).join('\n')
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8' }))
    a.download = `harga-produk-${new Date().toISOString().slice(0, 10)}.csv`
    a.click()
    URL.revokeObjectURL(a.href)
  }

  const tabBtn = (m: Mode, label: string) => (
    <button onClick={() => setMode(m)}
      className={`px-3 py-1.5 text-xs font-medium rounded-[8px] transition-colors ${mode === m ? 'bg-accent text-ink' : 'text-ink-3 hover:text-ink-2'}`}>
      {label}
    </button>
  )

  const syncedAt: Record<MP, string | null> = {
    tiktok: data?.tiktok_synced_at ?? null,
    shopee: data?.shopee_synced_at ?? null,
    lazada: data?.lazada_synced_at ?? null,
  }

  return (
    <div className="p-4 md:p-6 lg:p-8 page-wide space-y-3 md:space-y-5">
      <header className="hidden md:block">
        <h1 className="text-2xl font-medium text-ink">Harga Jual &amp; Estimasi Laba</h1>
        <p className="text-sm text-ink-3 mt-1">
          
          <span className="text-accent font-medium">DISKON</span> = promo tetap,{' '}
          <span className="text-warning font-medium">FLASH</span> = flash sale yang habis dalam hitungan jam.
        </p>
      </header>

      <section className="bg-bg-2 border border-border rounded-[12px] p-3 md:p-4 flex flex-wrap items-end gap-2 md:gap-3">
        <div className="basis-full md:basis-auto md:flex-1 md:min-w-[160px]">
          <label className="hidden md:block text-xs font-medium text-ink-2 mb-1.5">Cari produk / SKU</label>
          <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Cari"
            className="w-full px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-base md:text-sm text-ink focus:outline-none focus:border-accent" />
        </div>
        <div className="flex-1 md:flex-none md:min-w-[130px]">
          <label className="hidden md:block text-xs font-medium text-ink-2 mb-1.5">Status</label>
          <select value={status} onChange={e => setStatus(e.target.value as StatusFilter)}
            className="w-full px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-sm text-ink focus:outline-none focus:border-accent">
            <option value="aktif">Produk Aktif</option>
            <option value="nonaktif">Nonaktif</option>
            <option value="semua">Semua Produk</option>
          </select>
        </div>
        <div className="flex items-center gap-1 bg-bg-3 rounded-[10px] p-1">
          {tabBtn('produk', 'Per Produk')}
          {tabBtn('sku', 'Per SKU')}
        </div>
      </section>

      <button onClick={() => setFeeBuka(x => !x)} aria-expanded={feeBuka}
        className="flex w-full items-center justify-between rounded-[12px] border border-border bg-bg-2 px-4 py-2.5 text-sm text-ink-2 md:hidden">
        <span>Asumsi fee &amp; affiliate</span>
        <ChevronDown size={16} className={`text-ink-3 transition-transform ${feeBuka ? 'rotate-180' : ''}`} />
      </button>
      <section className={`${feeBuka ? 'flex' : 'hidden'} md:flex bg-bg-2 border border-border rounded-[12px] p-4 flex-wrap items-center gap-5`}>
        {MARKETPLACES.map(({ id, label }) => (
          <div key={id} className="min-w-[100px]">
            <label className="block text-xs font-medium text-ink-2 mb-1.5">Fee {label} %</label>
            <input type="number" min={0} max={50} step={0.5} value={fees[id]}
              onChange={e => { feeInited.current = true; setFees(f => ({ ...f, [id]: Number(e.target.value) })) }}
              className="w-20 px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-base md:text-sm text-ink focus:outline-none focus:border-accent" />
            {id !== 'lazada' && (
              <>
                <label className="mt-2 block text-xs font-medium text-ink-2 mb-1.5">Affiliate {label} %</label>
                <input type="number" min={0} max={30} step={0.5} value={aff[id]}
                  onChange={e => { feeInited.current = true; setAff(a => ({ ...a, [id]: Number(e.target.value) })) }}
                  className="w-20 px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-base md:text-sm text-ink focus:outline-none focus:border-accent" />
              </>
            )}
            {id === 'lazada' && <div className="text-[11px] text-ink-3 mt-0.5">estimasi*</div>}
          </div>
        ))}
        <div className="text-[11px] text-warning md:hidden">Estimasi: voucher toko dan harga campaign belum dipotong.</div>
        <div
          className="hidden md:block text-[11px] text-warning max-w-[260px] leading-relaxed"
          title="Laba = harga − HPP − harga×(fee + affiliate), dari harga laku (median pesanan nyata 90 hari) bila ada, kalau tidak dari harga listing."
        >
          Estimasi: voucher toko dan harga campaign belum dipotong. Fee Lazada belum terukur. Untuk angka nyata, pakai Laporan Keuangan.
        </div>
      </section>

      <section className="bg-bg-2 border border-border rounded-[12px] overflow-hidden">
        <div className="px-5 py-3 border-b border-border flex items-center justify-between gap-3 flex-wrap">
          <h2 className="text-sm font-medium text-ink">{rowCount} {mode === 'sku' ? 'SKU' : 'produk'} · {multiCount} ada di ≥2 marketplace</h2>
          <div className="hidden md:flex text-[11px] text-ink-3 gap-3 flex-wrap">
            {MARKETPLACES.map(({ id, label }) => (
              <span key={id}>{label}: <strong className="text-ink-2">{fmtWaktu(syncedAt[id])}</strong></span>
            ))}
            {isFetching && <span className="animate-pulse">memuat…</span>}
          </div>
          <div className="flex items-center gap-3 text-xs">
            <label className="flex items-center gap-1.5 text-ink-2">
              <input type="checkbox" checked={tampilHabis} onChange={e => setTampilHabis(e.target.checked)} />
              Tampilkan stok habis{!tampilHabis && jumlahHabis > 0 ? ` (${jumlahHabis} disembunyikan)` : ''}
            </label>
            <button onClick={ekspor} className="rounded-md border border-border px-2.5 py-1 text-ink-2 hover:text-ink">Ekspor CSV</button>
          </div>
        </div>
        <div className="divide-y divide-border md:hidden">
          {rowCount === 0 && <p className="px-4 py-10 text-center text-xs text-ink-3">{data ? 'Tidak ada produk untuk filter ini.' : 'Memuat…'}</p>}
          {mode === 'sku' && lihatSku.tampil.map(r => (
            <div key={r.key} className="space-y-3 [overflow-wrap:anywhere] p-4 text-xs">
              <div>
                <div className="font-medium text-ink">{r.seller_sku || r.product_name}</div>
                {r.seller_sku && r.product_name && r.product_name !== r.seller_sku && <div className="text-ink-3">{r.product_name}</div>}
                <div className="text-ink-3">HPP: {r.hpp != null ? fmtRp(r.hpp) : '-'}</div>
              </div>
              <div className="grid grid-cols-3 gap-2">
                {MARKETPLACES.map(({ id, label }) => <div key={id}><div className="font-medium text-ink-2">{label}</div>{priceCell(r.sides[id], r.hpp, id)}</div>)}
              </div>
            </div>
          ))}
          {mode === 'produk' && lihatProd.tampil.map(r => {
            const isOpen = expanded.has(r.key)
            const multi = r.children.length > 1
            const avgHpp = mean(r.children.map(c => c.hpp).filter((x): x is number => x != null))
            return (
              <div key={r.key} className="space-y-3 [overflow-wrap:anywhere] p-4 text-xs">
                <div>
                  {multi ? (
                    <button onClick={() => toggle(r.key)} aria-expanded={isOpen} className="flex items-center gap-1.5 text-left font-medium text-ink">
                      {isOpen ? <ChevronDown size={13} className="shrink-0" /> : <ChevronRight size={13} className="shrink-0" />}{r.product_name}
                    </button>
                  ) : <div className="font-medium text-ink">{r.product_name}</div>}
                  <div className="text-ink-3">HPP rata-rata: {avgHpp != null ? fmtRp(avgHpp) : '-'}</div>
                </div>
                <div className="grid grid-cols-3 gap-2">
                  {MARKETPLACES.map(({ id, label }) => (
                    <div key={id}>
                      <div className="font-medium text-ink-2">{label}</div>
                      {rangeCell(r, id)}
                    </div>
                  ))}
                </div>
                {isOpen && r.children.map(c => (
                  <div key={c.key} className="space-y-2 rounded-lg bg-bg-3/20 p-3">
                    <div className="font-medium text-ink">{c.seller_sku || c.product_name}</div>
                    <div className="text-ink-3">HPP: {c.hpp != null ? fmtRp(c.hpp) : '-'}</div>
                    <div className="grid grid-cols-3 gap-2">
                      {MARKETPLACES.map(({ id, label }) => <div key={id}><div className="font-medium text-ink-2">{label}</div>{priceCell(c.sides[id], c.hpp, id)}</div>)}
                    </div>
                  </div>
                ))}
              </div>
            )
          })}
          <MuatLagi sisa={mode === 'sku' ? lihatSku.sisa : lihatProd.sisa} onClick={mode === 'sku' ? lihatSku.lagi : lihatProd.lagi} />
        </div>
        <div className="hidden overflow-x-auto md:block">
          <table className="w-full text-xs">
            <thead className="bg-bg-3/50">
              <tr className="text-left text-ink-3 text-[11px]">
                <th className="px-4 py-2 font-medium">{mode === 'sku' ? 'Produk / SKU' : 'Produk'}</th>
                <th className="px-3 py-2 font-medium text-right">HPP</th>
                {MARKETPLACES.map(({ id, label }) => <th key={id} className="px-3 py-2 font-medium text-right">{label}</th>)}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rowCount === 0 && (
                <tr><td colSpan={5} className="px-4 py-10 text-center text-ink-3">{data ? 'Tidak ada produk untuk filter ini.' : 'Memuat…'}</td></tr>
              )}

              {mode === 'sku' && pivotTampil.map(r => (
                <tr key={r.key} className="hover:bg-bg-3/30">
                  <td className="px-4 py-2">
                    <div className="text-ink font-medium">{r.seller_sku || r.product_name}</div>
                    {r.seller_sku && r.product_name && r.product_name !== r.seller_sku && (
                      <div className="text-[11px] text-ink-3 truncate max-w-[260px]">{r.product_name}</div>
                    )}
                  </td>
                  <td className="px-3 py-2 text-right text-ink-2">{r.hpp != null ? fmtRp(r.hpp) : '-'}</td>
                  {MARKETPLACES.map(({ id }) => <td key={id} className="px-3 py-2 text-right">{priceCell(r.sides[id], r.hpp, id)}</td>)}
                </tr>
              ))}

              {mode === 'produk' && groupedTampil.map(r => {
                const isOpen = expanded.has(r.key)
                const multi = r.children.length > 1
                const avgHpp = mean(r.children.map(c => c.hpp).filter((x): x is number => x != null))
                return [
                  <tr key={r.key} className={`hover:bg-bg-3/30 ${multi ? 'cursor-pointer' : ''}`} onClick={() => multi && toggle(r.key)}>
                    <td className="px-4 py-2">
                      <div className="flex items-center gap-1.5">
                        {multi ? (isOpen ? <ChevronDown size={13} className="text-ink-3 shrink-0" /> : <ChevronRight size={13} className="text-ink-3 shrink-0" />) : <span className="w-[13px] shrink-0" />}
                        <span className="text-ink font-medium truncate max-w-[280px]">{r.product_name}</span>
                      </div>
                    </td>
                    <td className="px-3 py-2 text-right text-ink-2">{avgHpp != null ? fmtRp(avgHpp) : '-'}</td>
                    {MARKETPLACES.map(({ id }) => <td key={id} className="px-3 py-2 text-right">{rangeCell(r, id)}</td>)}
                  </tr>,
                  ...(isOpen ? r.children.map(c => (
                    <tr key={r.key + '|' + c.key} className="bg-bg-3/20">
                      <td className="px-4 py-1.5 pl-10"><span className="text-ink-2">{c.seller_sku || c.product_name}</span></td>
                      <td className="px-3 py-1.5 text-right text-ink-3">{c.hpp != null ? fmtRp(c.hpp) : '-'}</td>
                      {MARKETPLACES.map(({ id }) => <td key={id} className="px-3 py-1.5 text-right">{priceCell(c.sides[id], c.hpp, id)}</td>)}
                    </tr>
                  )) : []),
                ]
              })}
            </tbody>
          </table>
        </div>
      </section>

      <p className="hidden md:block text-[11px] text-ink-3">
        Harga diperbarui tiap sinkron stok (±6 jam). {mode === 'produk'
          ? 'Per Produk: laba dari rata-rata harga dan HPP; klik baris untuk per SKU.'
          : 'Per SKU: laba dari harga dan HPP pasti.'} Laba belum dipotong ongkir dan retur.
      </p>
    </div>
  )
}
