import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { createShopeeFlash, deleteShopeeFlash, getSyncOverview } from '@/api'
import { useToast } from '@/components/ui/Toast'
import { Button } from '@/components/ui'
import { Zap } from 'lucide-react'
import { detailGalat } from '@/utils/galat'

export default function FlashSaleShopee() {
  const toast = useToast()
  const [topN, setTopN] = useState(15)
  const [slot, setSlot] = useState<'evening' | 'noon' | 'next'>('evening')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<{ status: 'ok' | 'error'; flash_sale_id?: number; slot_wib?: string; items_count?: number; failed?: unknown[]; error?: string } | null>(null)

  const { data: sync } = useQuery({ queryKey: ['sync-overview'], queryFn: () => getSyncOverview().then(r => r.data), staleTime: 60_000 })
  const shopId: string | null = sync?.shops?.find((s) => s.marketplace === 'shopee')?.shop_id ?? null

  async function run() {
    if (!shopId) { toast.error('Shop Shopee tak terhubung'); return }
    if (!window.confirm(`Buat Flash Sale ${topN} produk laris di slot ${slot === 'evening' ? 'malam (18/21)' : slot === 'noon' ? 'siang (12)' : 'terdekat'}?`)) return
    setBusy(true); setResult(null)
    try {
      const res = await createShopeeFlash(shopId, { top_n: topN, slot })
      setResult(res.data)
      if (res.data.status === 'ok') toast.success(`Flash Sale dibuat: ${res.data.slot_wib}`)
      else toast.error(res.data.error ?? 'Gagal')
    } catch (e) { toast.error(detailGalat(e, 'Gagal')) }
    finally { setBusy(false) }
  }

  async function del() {
    if (!shopId || !result?.flash_sale_id) return
    if (!window.confirm('Batalkan flash sale ini?')) return
    setBusy(true)
    try {
      const res = await deleteShopeeFlash(shopId, result.flash_sale_id)
      if (res.data.status === 'ok') {
        toast.success('Flash sale dibatalkan')
        setResult(null)
      } else {
        toast.error(res.data.error ?? 'Gagal batal')
      }
    } catch (e) {
      toast.error(detailGalat(e, 'Gagal membatalkan flash sale'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="p-6 lg:p-8 page-wide space-y-5">
      <header>
        <h1 className="text-2xl font-medium text-ink flex items-center gap-2"><Zap size={22} className="text-accent" /> Flash Sale Shopee</h1>
        <p className="hidden sm:block text-sm text-ink-3 mt-1">Flash sale di slot peak Shopee (12/18/21 WIB) berisi produk laris; harga turun 5–10rb dan tidak pernah di bawah HPP.</p>
      </header>

      {!shopId && <div className="bg-warning-bg border border-warning/30 rounded-[10px] p-3 text-sm text-warning">Shop Shopee belum terhubung.</div>}

      <section className="bg-bg-2 border border-border rounded-[12px] p-4 flex flex-wrap items-end gap-4">
        <div>
          <label className="block text-xs font-medium text-ink-2 mb-1.5">Jumlah produk laris</label>
          <input type="number" min={1} max={50} value={topN} onChange={e => setTopN(Number(e.target.value))}
            className="w-24 px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-base md:text-sm text-ink" />
        </div>
        <div>
          <label className="block text-xs font-medium text-ink-2 mb-1.5">Slot</label>
          <select value={slot} onChange={e => setSlot(e.target.value as typeof slot)} className="px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-sm text-ink">
            <option value="evening">Malam (18:00 / 21:00), peak</option>
            <option value="noon">Siang (12:00)</option>
            <option value="next">Terdekat</option>
          </select>
        </div>
        <Button size="sm" onClick={run} disabled={busy}>{busy ? 'Membuat…' : 'Buat Flash Sale'}</Button>
      </section>

      {result?.status === 'ok' && (
        <section className="bg-bg-2 border border-success/30 rounded-[12px] p-4 space-y-2">
          <div className="flex items-center justify-between">
            <div className="text-sm text-ink">Flash sale dibuat · slot <strong>{result.slot_wib} WIB</strong> · {result.items_count} varian</div>
            <button onClick={del} className="text-xs text-danger hover:underline">Batalkan</button>
          </div>
          {!!result.failed?.length && <p className="text-[11px] text-warning">{result.failed?.length} varian gagal (stok tak cukup), sisanya masuk.</p>}
          <p className="text-[11px] text-ink-3">Lihat & atur di Seller Center → Flash Sale Saya. Bisa kasih foto/urutan di sana.</p>
        </section>
      )}
      {result?.status === 'error' && <div className="bg-danger-bg border border-danger/30 rounded-[10px] p-3 text-sm text-danger">{result.error}</div>}

      <p className="text-[11px] text-ink-3">Satu sesi per jalan. Event platform (9.9, 11.11) didaftarkan manual di Seller Center.</p>
    </div>
  )
}
