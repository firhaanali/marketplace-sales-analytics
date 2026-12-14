import { useState, useMemo } from 'react'
import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { getShopeePriceList, previewShopeeAddon, executeShopeeAddon, getSyncOverview, type ShopeePriceRow, type PratinjauTulis } from '@/api'
import { fmtRp } from '@/utils/formatters'
import { useToast } from '@/components/ui/Toast'
import { Button } from '@/components/ui'
import { X, Plus } from 'lucide-react'
import { detailGalat } from '@/utils/galat'

type Sub = { seller_sku: string; price: number }

export default function BundleShopee() {
  const toast = useToast()
  const [name, setName]   = useState(`Bundle ${new Date().toLocaleDateString('id-ID')}`)
  const [days, setDays]   = useState(30)
  const [anchor, setAnchor] = useState('')
  const [subs, setSubs]   = useState<Sub[]>([])
  const [pick, setPick]   = useState('')
  const [search, setSearch] = useState('')
  const [preview, setPreview] = useState<PratinjauTulis | null>(null)
  const [busy, setBusy]   = useState(false)

  const { data: sync } = useQuery({ queryKey: ['sync-overview'], queryFn: () => getSyncOverview().then(r => r.data), staleTime: 60_000 })
  const shopId: string | null = sync?.shops?.find((s) => s.marketplace === 'shopee')?.shop_id ?? null

  const { data } = useQuery({ queryKey: ['shopee-price-list'], queryFn: () => getShopeePriceList().then(r => r.data), placeholderData: keepPreviousData, staleTime: 60_000 })
  const items: ShopeePriceRow[] = useMemo(() => data?.items ?? [], [data])
  const bySku = useMemo(() => Object.fromEntries(items.map(i => [i.seller_sku, i])), [items])

  const pickable = useMemo(() => {
    const q = search.toLowerCase().trim()
    return items.filter(i => !q || i.seller_sku.toLowerCase().includes(q) || (i.product_name ?? '').toLowerCase().includes(q)).slice(0, 30)
  }, [items, search])

  const addSub = () => {
    if (!pick || subs.some(s => s.seller_sku === pick)) return
    const row = bySku[pick]
    setSubs(s => [...s, { seller_sku: pick, price: row?.hpp ? Math.round(row.hpp * 1.3) : Math.round((row?.current_price ?? 0) * 0.7) }])
    setPick('')
  }

  async function runPreview() {
    if (!shopId) { toast.error('Shop Shopee tak terhubung'); return }
    if (!anchor || subs.length === 0) { toast.error('Pilih produk utama + minimal 1 add-on'); return }
    setBusy(true)
    try {
      const res = await previewShopeeAddon(shopId, { name, main_seller_skus: [anchor], sub_items: subs, days })
      setPreview(res.data)
      if (res.data.errors?.length) toast.error(res.data.errors[0])
    } catch (e) { toast.error(detailGalat(e, 'Preview gagal')) }
    finally { setBusy(false) }
  }

  async function runExecute() {
    if (!preview?.confirmation_token || !shopId) return
    if (!window.confirm(`Buat bundle "${name}" di Shopee?`)) return
    setBusy(true)
    try {
      const res = await executeShopeeAddon(shopId, preview.confirmation_token)
      if (res.data?.status === 'ok') {
        toast.success(`Bundle dibuat di Shopee (id ${res.data.add_on_deal_id}). Mulai ~2 jam lagi.`)
        setPreview(null); setSubs([]); setAnchor('')
      } else { toast.error('Gagal: ' + (res.data?.error ?? '')) }
    } catch (e) { toast.error(detailGalat(e, 'Execute gagal')) }
    finally { setBusy(false) }
  }

  return (
    <div className="p-6 lg:p-8 page-wide space-y-5">
      <header>
        <h1 className="text-2xl font-medium text-ink">Bundle Shopee (Add-on Deal)</h1>
        <p className="hidden sm:block text-sm text-ink-3 mt-1">Produk laris (utama) + stok mati (add-on murah) dalam satu promo.</p>
      </header>

      {!shopId && <div className="bg-warning-bg border border-warning/30 rounded-[10px] p-3 text-sm text-warning">Shop Shopee belum terhubung.</div>}

      <section className="bg-bg-2 border border-border rounded-[12px] p-4 space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div className="sm:col-span-2">
            <label className="block text-xs font-medium text-ink-2 mb-1.5">Nama bundle</label>
            <input value={name} onChange={e => setName(e.target.value)} maxLength={40}
              className="w-full px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-base md:text-sm text-ink focus:outline-none focus:border-accent" />
          </div>
          <div>
            <label className="block text-xs font-medium text-ink-2 mb-1.5">Durasi (hari)</label>
            <input type="number" min={1} max={180} value={days} onChange={e => setDays(Number(e.target.value))}
              className="w-full px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-base md:text-sm text-ink focus:outline-none focus:border-accent" />
          </div>
        </div>

        <div>
          <label className="block text-xs font-medium text-ink-2 mb-1.5">Produk utama (anchor laris)</label>
          <input list="anchor-list" value={anchor} onChange={e => setAnchor(e.target.value)} placeholder="cth: Edelweis-Broken White-XXL"
            className="w-full px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-base md:text-sm text-ink focus:outline-none focus:border-accent" />
          <datalist id="anchor-list">{items.map(i => <option key={i.seller_sku} value={i.seller_sku}>{i.product_name ?? ''}</option>)}</datalist>
        </div>

        <div>
          <label className="block text-xs font-medium text-ink-2 mb-1.5">Tambah add-on (produk stok mati, harga murah)</label>
          <div className="flex gap-2">
            <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Cari" className="w-32 px-2 py-2 bg-bg-3 border border-border rounded-[8px] text-base md:text-sm text-ink" />
            <select value={pick} onChange={e => setPick(e.target.value)} className="flex-1 px-2 py-2 bg-bg-3 border border-border rounded-[8px] text-sm text-ink">
              <option value="">— pilih produk —</option>
              {pickable.map(i => <option key={i.seller_sku} value={i.seller_sku}>{i.seller_sku} ({i.current_price ? fmtRp(i.current_price) : '-'}, hpp {i.hpp ? fmtRp(i.hpp) : '-'})</option>)}
            </select>
            <button aria-label="Tambah" onClick={addSub} className="px-3 py-2 rounded-[8px] bg-accent/10 text-accent border border-accent/30 text-sm"><Plus size={14} /></button>
          </div>
        </div>

        {subs.length > 0 && (
          <div className="border border-border rounded-[8px] divide-y divide-border">
            {subs.map((s, idx) => {
              const row = bySku[s.seller_sku]
              const m = row?.hpp ? Math.round((s.price - row.hpp) / s.price * 100) : null
              return (
                <div key={s.seller_sku} className="flex items-center gap-2 px-3 py-2 text-sm">
                  <div className="flex-1 min-w-0">
                    <div className="text-ink truncate">{s.seller_sku}</div>
                    <div className="text-[11px] text-ink-3">HPP {row?.hpp ? fmtRp(row.hpp) : '-'} · harga skrg {row?.current_price ? fmtRp(row.current_price) : '-'}</div>
                  </div>
                  <input type="number" value={s.price} onChange={e => setSubs(x => x.map((y, i) => i === idx ? { ...y, price: Number(e.target.value) } : y))}
                    className="w-28 px-2 py-1 text-right rounded-[6px] bg-bg-3 border border-border text-base md:text-sm text-ink" />
                  <span className={`text-xs w-12 text-right ${m == null ? 'text-ink-3' : m >= 0 ? 'text-success' : 'text-danger'}`}>{m == null ? '-' : `${m}%`}</span>
                  <button onClick={() => setSubs(x => x.filter((_, i) => i !== idx))} className="text-ink-3 hover:text-danger"><X size={14} /></button>
                </div>
              )
            })}
          </div>
        )}
      </section>

      <section className="bg-bg-2 border border-border rounded-[12px] p-4 flex items-center justify-end gap-3 flex-wrap">
        {preview?.errors?.map((er: string, i: number) => <span key={i} className="text-[11px] text-danger mr-auto">{er}</span>)}
        {!preview?.confirmation_token
          ? <Button size="sm" onClick={runPreview} disabled={busy || !anchor || subs.length === 0}>{busy ? 'Memproses…' : 'Preview'}</Button>
          : <>
              <button onClick={() => setPreview(null)} className="text-[11px] text-ink-3 hover:text-ink">Ubah lagi</button>
              <Button size="sm" onClick={runExecute} disabled={busy}>{busy ? 'Membuat…' : 'Buat Bundle di Shopee'}</Button>
            </>}
      </section>

      <p className="text-[11px] text-ink-3">Bundle mulai ±2 jam setelah dibuat. Harga add-on tidak boleh di bawah HPP.</p>
    </div>
  )
}
