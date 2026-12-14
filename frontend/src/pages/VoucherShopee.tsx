import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { createShopeeVoucher, getSyncOverview } from '@/api'
import { useToast } from '@/components/ui/Toast'
import { Button } from '@/components/ui'
import { Ticket } from 'lucide-react'
import { detailGalat } from '@/utils/galat'

export default function VoucherShopee() {
  const toast = useToast()
  const [name, setName] = useState('Voucher Toko')
  const [code, setCode] = useState('HEMAT')
  const [rewardType, setRewardType] = useState<1 | 2>(1)
  const [amount, setAmount] = useState(5000)
  const [maxDiscount, setMaxDiscount] = useState(20000)
  const [minSpend, setMinSpend] = useState(250000)
  const [quantity, setQuantity] = useState(200)
  const [days, setDays] = useState(30)
  const [busy, setBusy] = useState(false)

  const { data: sync } = useQuery({ queryKey: ['sync-overview'], queryFn: () => getSyncOverview().then(r => r.data), staleTime: 60_000 })
  const shopId: string | null = sync?.shops?.find((s) => s.marketplace === 'shopee')?.shop_id ?? null

  async function run() {
    if (!shopId) { toast.error('Shop Shopee tak terhubung'); return }
    if (!window.confirm(`Buat voucher "${name}" (${code.toUpperCase()})?`)) return
    setBusy(true)
    try {
      const res = await createShopeeVoucher(shopId, {
        name, code, reward_type: rewardType, amount,
        max_discount: rewardType === 2 ? maxDiscount : undefined,
        min_spend: minSpend, quantity, days,
      })
      if (res.data.status === 'ok') toast.success(`Voucher dibuat (id ${res.data.voucher_id})`)
      else toast.error(res.data.error ?? 'Gagal')
    } catch (e) { toast.error(detailGalat(e, 'Gagal')) }
    finally { setBusy(false) }
  }

  const F = ({ label, children }: { label: string; children: React.ReactNode }) => (
    <div><label className="block text-xs font-medium text-ink-2 mb-1.5">{label}</label>{children}</div>
  )
  const inp = "w-full px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-sm text-ink focus:outline-none focus:border-accent"

  return (
    <div className="p-6 lg:p-8 page-form space-y-5">
      <header>
        <h1 className="text-2xl font-medium text-ink flex items-center gap-2"><Ticket size={22} className="text-accent" /> Voucher Toko Shopee</h1>
      </header>

      {!shopId && <div className="bg-warning-bg border border-warning/30 rounded-[10px] p-3 text-sm text-warning">Shop Shopee belum terhubung.</div>}

      <section className="bg-bg-2 border border-border rounded-[12px] p-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
        <F label="Nama voucher"><input value={name} onChange={e => setName(e.target.value)} maxLength={30} className={inp} /></F>
        <F label="Kode voucher (huruf/angka)"><input value={code} onChange={e => setCode(e.target.value.toUpperCase())} maxLength={5} className={inp} /></F>
        <F label="Tipe">
          <select value={rewardType} onChange={e => setRewardType(Number(e.target.value) as 1 | 2)} className={inp}>
            <option value={1}>Potongan Rp</option>
            <option value={2}>Persentase %</option>
          </select>
        </F>
        <F label={rewardType === 1 ? 'Potongan (Rp)' : 'Persentase (%)'}>
          <input type="number" value={amount} onChange={e => setAmount(Number(e.target.value))} className={inp} />
        </F>
        {rewardType === 2 && (
          <F label="Maks potongan (Rp)"><input type="number" value={maxDiscount} onChange={e => setMaxDiscount(Number(e.target.value))} className={inp} /></F>
        )}
        <F label="Min. belanja (Rp)"><input type="number" value={minSpend} onChange={e => setMinSpend(Number(e.target.value))} className={inp} /></F>
        <F label="Jumlah kupon"><input type="number" value={quantity} onChange={e => setQuantity(Number(e.target.value))} className={inp} /></F>
        <F label="Durasi (hari)"><input type="number" value={days} onChange={e => setDays(Number(e.target.value))} className={inp} /></F>
      </section>

      <div className="flex justify-end">
        <Button size="sm" onClick={run} disabled={busy}>{busy ? 'Membuat…' : 'Buat Voucher di Shopee'}</Button>
      </div>

      <p className="text-[11px] text-ink-3">Voucher mulai ±1 jam setelah dibuat. Target lebih lanjut diatur di Seller Center.</p>
    </div>
  )
}
