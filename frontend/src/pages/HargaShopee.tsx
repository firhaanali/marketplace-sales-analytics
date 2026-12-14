import { useState, useMemo } from 'react'
import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { getShopeePriceList, previewShopeePrice, executeShopeePrice, getSyncOverview, type ShopeePriceRow, type PratinjauTulis } from '@/api'
import { fmtRp } from '@/utils/formatters'
import { useToast } from '@/components/ui/Toast'
import { Button } from '@/components/ui'
import { detailGalat } from '@/utils/galat'

export default function HargaShopee() {
  const toast = useToast()
  const [search, setSearch]   = useState('')
  const [tampil, setTampil]   = useState(20)
  const [edits, setEdits]     = useState<Record<string, number>>({})
  const [preview, setPreview] = useState<PratinjauTulis | null>(null)
  const [busy, setBusy]       = useState(false)

  const { data: sync } = useQuery({ queryKey: ['sync-overview'], queryFn: () => getSyncOverview().then(r => r.data), staleTime: 60_000 })
  const shopId: string | null = sync?.shops?.find((s) => s.marketplace === 'shopee')?.shop_id ?? null

  const { data, isFetching, refetch } = useQuery({
    queryKey: ['shopee-price-list'],
    queryFn : () => getShopeePriceList().then(r => r.data),
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  })

  const rows: ShopeePriceRow[] = useMemo(() => {
    const all = data?.items ?? []
    const q = search.toLowerCase().trim()
    return q ? all.filter(r => r.seller_sku.toLowerCase().includes(q) || (r.product_name ?? '').toLowerCase().includes(q)) : all
  }, [data, search])

  const changes = useMemo(() => {
    const out: Array<{ seller_sku: string; price: number }> = []
    for (const [seller_sku, price] of Object.entries(edits)) {
      const row = data?.items.find(r => r.seller_sku === seller_sku)
      if (price && price !== row?.current_price) out.push({ seller_sku, price })
    }
    return out
  }, [edits, data])

  const useAllSuggested = () => {
    const next: Record<string, number> = {}
    for (const r of rows) if (r.suggested_price) next[r.seller_sku] = Math.round(r.suggested_price)
    setEdits(e => ({ ...e, ...next }))
    toast.success('Diisi harga saran (kompetitif TikTok/Shopee)')
  }

  async function runPreview() {
    if (!shopId) { toast.error('Shop Shopee tak terhubung'); return }
    if (changes.length === 0) { toast.error('Belum ada perubahan harga'); return }
    setBusy(true)
    try {
      const res = await previewShopeePrice(shopId, changes)
      setPreview(res.data)
      if (res.data.errors?.length) toast.error(res.data.errors[0])
    } catch (e) { toast.error(detailGalat(e, 'Preview gagal')) }
    finally { setBusy(false) }
  }

  async function runExecute() {
    if (!preview?.confirmation_token || !shopId) return
    if (!window.confirm(`Terapkan ${preview.meta?.valid ?? 0} perubahan harga ke Shopee?`)) return
    setBusy(true)
    try {
      const res = await executeShopeePrice(shopId, preview.confirmation_token)
      const st = res.data?.status
      if (st === 'ok' || st === 'partial') {
        toast.success(`${res.data.updated} harga ter-update di Shopee${st === 'partial' ? ' (sebagian gagal)' : ''}.`)
        setPreview(null); setEdits({}); setTimeout(() => refetch(), 1500)
      } else { toast.error('Shopee menolak: ' + (res.data?.error ?? res.data?.errors?.[0] ?? '')) }
    } catch (e) { toast.error(detailGalat(e, 'Execute gagal')) }
    finally { setBusy(false) }
  }

  const margin = (price: number | null | undefined, hpp: number | null | undefined) =>
    (price && hpp) ? Math.round((price - hpp) / price * 100) : null

  return (
    <div className="p-4 pb-40 sm:p-6 md:pb-6 lg:p-8 page-wide space-y-4 sm:space-y-5">
      <header>
        <h1 className="text-2xl font-medium text-ink">Harga Shopee</h1>
        <p className="hidden sm:block text-sm text-ink-3 mt-1">Ubah harga promo yang dilihat pembeli; mengedit kampanye Diskon "Promo Toko" yang aktif.</p>
      </header>

      {!shopId && <div className="bg-warning-bg border border-warning/30 rounded-[10px] p-3 text-sm text-warning">Shop Shopee belum terhubung / token expired.</div>}

      <section className="bg-bg-2 border border-border rounded-[12px] p-3 sm:p-4 flex flex-wrap items-end gap-3">
        <div className="flex-1 min-w-[180px]">
          <label className="hidden sm:block text-xs font-medium text-ink-2 mb-1.5">Cari produk / SKU</label>
          <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Cari"
            className="w-full px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-base sm:text-sm text-ink focus:outline-none focus:border-accent" />
        </div>
        <button onClick={useAllSuggested} className="px-3 py-2 text-xs font-medium text-accent border border-accent/30 rounded-[8px] hover:bg-accent/10">
          Pakai semua harga saran
        </button>
      </section>

      <section className="bg-bg-2 border border-border rounded-[12px] overflow-hidden">
        <div className="px-5 py-3 border-b border-border flex items-center justify-between">
          <h2 className="text-sm font-medium text-ink">{rows.length} SKU · {changes.length} akan diubah</h2>
          {isFetching && <span className="text-[11px] text-ink-3 animate-pulse">memuat…</span>}
        </div>
        <div className="md:hidden divide-y divide-border">
          {rows.length === 0 && <div className="px-4 py-8 text-center text-sm text-ink-3">Tidak ada SKU</div>}
          {rows.slice(0, tampil).map(r => {
            const e = edits[r.seller_sku]
            const m = margin(e ?? r.current_price, r.hpp)
            return (
              <div key={r.seller_sku} className="flex items-start gap-3 px-3 py-3">
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-medium text-ink">{r.seller_sku}</div>
                  <div className="mt-0.5 text-[11px] text-ink-3">
                    Skrg {r.current_price != null ? fmtRp(r.current_price) : '-'} · stok {r.stock} · HPP {r.hpp != null ? fmtRp(r.hpp) : '-'}
                    {m != null && <> · <span className={m >= 20 ? 'text-success' : m >= 0 ? 'text-warning' : 'text-danger'}>margin {m}%</span></>}
                  </div>
                  {r.suggested_price && (
                    <button onClick={() => setEdits(x => ({ ...x, [r.seller_sku]: Math.round(r.suggested_price!) }))} className="mt-1 text-xs text-accent">
                      Saran {fmtRp(r.suggested_price)}
                    </button>
                  )}
                </div>
                <input type="number" inputMode="numeric" value={e || ''} placeholder={r.current_price ? String(Math.round(r.current_price)) : '0'}
                  onChange={ev => setEdits(x => ({ ...x, [r.seller_sku]: Number(ev.target.value) }))}
                  className="w-24 shrink-0 rounded-[8px] border border-border bg-bg-3 px-2 py-2 text-right text-base text-ink focus:outline-none focus:border-accent" />
              </div>
            )
          })}
          {rows.length > tampil && (
            <button onClick={() => setTampil(n => n + 20)} className="w-full py-3 text-sm text-ink-2">Muat lagi ({rows.length - tampil} tersisa)</button>
          )}
        </div>
        <div className="hidden md:block overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="bg-bg-3/50">
              <tr className="text-left text-ink-3 text-[11px]">
                <th className="px-4 py-2 font-medium">Produk / SKU</th>
                <th className="px-3 py-2 font-medium text-right">Harga skrg</th>
                <th className="px-3 py-2 font-medium text-right">Stok</th>
                <th className="px-3 py-2 font-medium text-right">HPP</th>
                <th className="px-3 py-2 font-medium text-right">Saran</th>
                <th className="px-3 py-2 font-medium text-right">Harga baru</th>
                <th className="px-3 py-2 font-medium text-right">Margin</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.length === 0 && <tr><td colSpan={7} className="px-4 py-8 text-center text-ink-3">Tidak ada SKU</td></tr>}
              {rows.map(r => {
                const e = edits[r.seller_sku]
                const m = margin(e ?? r.current_price, r.hpp)
                return (
                  <tr key={r.seller_sku} className="hover:bg-bg-3/30">
                    <td className="px-4 py-2">
                      <div className="text-ink font-medium">{r.seller_sku}</div>
                      {r.product_name && <div className="text-[11px] text-ink-3 truncate max-w-[220px]">{r.product_name}</div>}
                    </td>
                    <td className="px-3 py-2 text-right text-ink-2">{r.current_price != null ? fmtRp(r.current_price) : '-'}</td>
                    <td className="px-3 py-2 text-right text-ink-3">{r.stock}</td>
                    <td className="px-3 py-2 text-right text-ink-3">{r.hpp != null ? fmtRp(r.hpp) : '-'}</td>
                    <td className="px-3 py-2 text-right">
                      {r.suggested_price
                        ? <button onClick={() => setEdits(x => ({ ...x, [r.seller_sku]: Math.round(r.suggested_price!) }))} className="text-accent hover:underline">{fmtRp(r.suggested_price)}</button>
                        : <span className="text-ink-3">-</span>}
                    </td>
                    <td className="px-3 py-2 text-right">
                      <input type="number" value={e || ''} placeholder={r.current_price ? String(Math.round(r.current_price)) : '0'}
                        onChange={ev => setEdits(x => ({ ...x, [r.seller_sku]: Number(ev.target.value) }))}
                        className="w-28 px-2 py-1 text-right rounded-[6px] bg-bg-3 border border-border text-sm text-ink focus:outline-none focus:border-accent" />
                    </td>
                    <td className={`px-3 py-2 text-right font-medium ${m == null ? 'text-ink-3' : m >= 20 ? 'text-success' : m >= 0 ? 'text-warning' : 'text-danger'}`}>
                      {m == null ? '-' : `${m}%`}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="fixed inset-x-0 bottom-[calc(4rem+env(safe-area-inset-bottom))] z-20 border-t border-border bg-bg-2 p-3 md:static md:z-auto md:border md:rounded-[12px] md:p-4 flex items-center justify-end gap-3 flex-wrap">
        {preview?.warnings?.map((w: string, i: number) => <span key={i} className="text-[11px] text-warning mr-auto">{w}</span>)}
        {preview?.errors?.map((er: string, i: number) => <span key={i} className="text-[11px] text-danger mr-auto">{er}</span>)}
        {!preview || !!preview.errors?.length
          ? <Button size="sm" onClick={runPreview} disabled={busy || changes.length === 0}>{busy ? 'Memproses…' : `Preview (${changes.length})`}</Button>
          : <>
              <button onClick={() => setPreview(null)} className="text-[11px] text-ink-3 hover:text-ink">Ubah lagi</button>
              <Button size="sm" onClick={runExecute} disabled={busy || !preview.ready_to_execute}>
                {busy ? 'Mengirim…' : `Terapkan ke Shopee (${preview.meta?.valid ?? 0})`}
              </Button>
            </>}
      </section>

      <p className="hidden sm:block text-[11px] text-ink-3">Tidak boleh di bawah HPP; perubahan di atas 50% diperingatkan. Butuh satu kampanye Diskon aktif.</p>
    </div>
  )
}
