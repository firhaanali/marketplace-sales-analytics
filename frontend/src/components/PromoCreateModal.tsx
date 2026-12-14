import { X as IkonX, CheckCircle2 as IkonCheckCircle2 } from 'lucide-react'
import { useState, useEffect } from 'react'
import { useMutation, useQuery, keepPreviousData } from '@tanstack/react-query'
import { Button } from '@/components/ui'
import { useToast } from '@/components/ui/Toast'
import { previewPromoCreate, executePromoCreate, expandPromoSkus, previewPromoCreateShopee, executePromoCreateShopee } from '@/api'
import { fmtRp } from '@/utils/formatters'
import { LABEL_MP } from '@/config/marketplace'
import Lapisan from '@/components/ui/Lapisan'

const NAMA_MP = LABEL_MP as Record<'tiktok' | 'shopee', string>

interface Props {
  marketplace?: 'tiktok' | 'shopee'
  shopId: string
  initialSkus: Array<{ seller_sku: string; nama_produk?: string | null }>
  onClose: () => void
  onSuccess?: () => void
}

export default function PromoCreateModal({ marketplace = 'tiktok', shopId, initialSkus, onClose, onSuccess }: Props) {
  const nmp = NAMA_MP[marketplace]
  const toast = useToast()

  const [step, setStep] = useState<'config' | 'review' | 'done'>('config')
  const [nama, setNama] = useState(`Promo ${new Date().toLocaleDateString('id-ID')}`)
  const [discountPct, setDiscountPct] = useState(15)
  const tomorrow = new Date()
  tomorrow.setDate(tomorrow.getDate() + 1)
  tomorrow.setHours(0, 0, 0, 0)
  const weekLater = new Date(tomorrow)
  weekLater.setDate(weekLater.getDate() + 7)
  const [beginDate, setBeginDate] = useState(toLocalDateTimeString(tomorrow))
  const [endDate, setEndDate]     = useState(toLocalDateTimeString(weekLater))
  const [wholeProduct, setWholeProduct] = useState(marketplace === 'tiktok')

  const { data: expandData, isFetching: expandLoading } = useQuery({
    queryKey: ['promo-expand', initialSkus.map(s => s.seller_sku).sort().join(',')],
    queryFn: () => expandPromoSkus(initialSkus.map(s => s.seller_sku)).then(r => r.data),
    enabled: wholeProduct && initialSkus.length > 0,
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  })
  const displaySkus = wholeProduct && expandData ? expandData.items : initialSkus

  const [preview, setPreview] = useState<Awaited<ReturnType<typeof previewPromoCreate>>['data'] | null>(null)
  const [confirmedAccept, setConfirmedAccept] = useState(false)
  const [remainingSec, setRemainingSec] = useState(0)

  useEffect(() => {
    if (!preview || step !== 'review') return
    setRemainingSec(preview.valid_until_seconds)
    const interval = setInterval(() => {
      setRemainingSec(s => {
        if (s <= 1) {
          clearInterval(interval)
          toast.warning('Token kedaluwarsa, preview ulang')
          setStep('config')
          setPreview(null)
          return 0
        }
        return s - 1
      })
    }, 1000)
    return () => clearInterval(interval)
  }, [preview, step, toast])

  const previewMut = useMutation({
    mutationFn: async () => {
      const begin = Math.floor(new Date(beginDate).getTime() / 1000)
      const end   = Math.floor(new Date(endDate).getTime() / 1000)
      const r = await (marketplace === 'shopee' ? previewPromoCreateShopee : previewPromoCreate)({
        shop_id:      shopId,
        nama,
        seller_skus:  initialSkus.map(s => s.seller_sku),
        discount_pct: Number(discountPct),
        begin_time:   begin,
        end_time:     end,
        whole_product: wholeProduct,
      })
      return r.data
    },
    onSuccess: (data) => {
      setPreview(data)
      setStep('review')
      setConfirmedAccept(false)
    },
    onError: (e: Error) => toast.error(e.message ?? 'Preview gagal'),
  })

  const executeMut = useMutation({
    mutationFn: async () => {
      if (!preview?.confirmation_token) throw new Error('Token tidak ada')
      const r = await (marketplace === 'shopee' ? executePromoCreateShopee : executePromoCreate)(shopId, preview.confirmation_token)
      return r.data
    },
    onSuccess: (data) => {
      if (data.status === 'ok') {
        toast.success(`Promo "${preview?.meta.nama}" dibuat di ${nmp}`)
      } else {
        toast.warning(`Create promo gagal: ${data.error?.slice(0, 80)}`)
      }
      setStep('done')
      onSuccess?.()
      setTimeout(onClose, 2000)
    },
    onError: (e: Error) => toast.error(e.message ?? 'Execute gagal'),
  })

  return (
    <Lapisan className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40 backdrop-blur-sm">
      <div className="bg-bg-2 w-full max-w-2xl max-h-[90vh] flex flex-col rounded-2xl border border-border shadow-2xl">

        <div className="flex items-center justify-between px-5 py-3.5 border-b border-border">
          <div>
            <h3 className="font-medium text-ink">Create Promo di {nmp}</h3>
            <p className="text-xs text-ink-3 mt-0.5">
              {step === 'config' && `${initialSkus.length} SKU dipilih dari rekomendasi`}
              {step === 'review' && 'Review sebelum kirim'}
              {step === 'done' && 'Selesai'}
            </p>
          </div>
          <button onClick={onClose} className="text-ink-3 hover:text-ink p-1 rounded"><IkonX size={14} strokeWidth={1.5} /></button>
        </div>

        <div className="overflow-y-auto p-5 flex-1">
          {step === 'config' && (
            <div className="space-y-4">
              <div className="px-3 py-2 bg-accent/5 border border-accent/20 rounded-[8px] text-xs text-ink-2">
                <strong>Strict mode:</strong> diskon 5-80%, durasi 1 jam - 90 hari, max 50 SKU.
                Activity type: <code>DIRECT_DISCOUNT</code>.
              </div>

              <div>
                <label className="text-[11px] font-medium text-ink-3 block mb-1.5">Nama promo *</label>
                <input
                  type="text"
                  value={nama}
                  onChange={e => setNama(e.target.value)}
                  maxLength={50}
                  className="w-full px-3 py-2 text-sm bg-bg-3 border border-border rounded text-ink focus:outline-none focus:ring-1 focus:ring-accent/30"
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="text-[11px] font-medium text-ink-3 block mb-1.5">Diskon % *</label>
                  <input
                    type="number"
                    min="5" max="80"
                    value={discountPct}
                    onChange={e => setDiscountPct(Number(e.target.value))}
                    className="w-full px-3 py-2 text-sm bg-bg-3 border border-border rounded text-ink focus:outline-none focus:ring-1 focus:ring-accent/30"
                  />
                </div>
                <div>
                  <label className="text-[11px] font-medium text-ink-3 block mb-1.5">Mulai *</label>
                  <input
                    type="datetime-local"
                    value={beginDate}
                    onChange={e => setBeginDate(e.target.value)}
                    className="w-full px-3 py-2 text-sm bg-bg-3 border border-border rounded text-ink focus:outline-none focus:ring-1 focus:ring-accent/30"
                  />
                </div>
                <div>
                  <label className="text-[11px] font-medium text-ink-3 block mb-1.5">Berakhir *</label>
                  <input
                    type="datetime-local"
                    value={endDate}
                    onChange={e => setEndDate(e.target.value)}
                    className="w-full px-3 py-2 text-sm bg-bg-3 border border-border rounded text-ink focus:outline-none focus:ring-1 focus:ring-accent/30"
                  />
                </div>
              </div>

              {marketplace === 'tiktok' && <label className="flex items-start gap-2.5 p-3 border border-border rounded-[8px] bg-bg-3/50 cursor-pointer">
                <input
                  type="checkbox"
                  checked={wholeProduct}
                  onChange={e => setWholeProduct(e.target.checked)}
                  className="accent-accent w-4 h-4 mt-0.5"
                />
                <span className="text-xs text-ink-2 leading-relaxed">
                  <span className="font-medium text-ink">Terapkan ke seluruh varian produk</span>, semua
                  warna/ukuran dari produk terpilih ikut diskon (bukan cuma varian ini). Disarankan supaya
                  harga promo rapi per produk. Jumlah SKU final terlihat di langkah preview.
                </span>
              </label>}

              <div className="border border-border rounded-[8px] overflow-hidden">
                <div className="bg-bg-3 px-3 py-2 text-[11px] text-ink-3 font-medium flex items-center justify-between">
                  <span>
                    {wholeProduct ? 'Varian yg akan diikutkan promo' : 'Varian dipilih'} ({displaySkus.length})
                  </span>
                  {wholeProduct && expandLoading && <span className="normal-case text-ink-3">menghitung…</span>}
                  {wholeProduct && expandData && expandData.count > initialSkus.length && (
                    <span className="normal-case text-accent">
                      {initialSkus.length} pilihan → {expandData.count} varian se-produk
                    </span>
                  )}
                </div>
                <div className="max-h-48 overflow-y-auto divide-y divide-border">
                  {displaySkus.map(s => (
                    <div key={s.seller_sku} className="px-3 py-1.5 text-xs">
                      <div className="font-medium text-ink">{s.seller_sku}</div>
                      {s.nama_produk && <div className="text-[11px] text-ink-3 truncate">{s.nama_produk}</div>}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {step === 'review' && preview && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                <Stat label="Nama" value={preview.meta.nama} />
                <Stat label="Diskon" value={`${preview.meta.discount_pct}%`} />
                <Stat label="Durasi" value={`${preview.meta.duration_hours}h`} />
                <Stat label="SKU Valid" value={`${preview.meta.valid_skus}/${preview.meta.total_skus}`} />
              </div>

              {preview.errors.length > 0 && (
                <div className="rounded-[8px] border border-danger/30 bg-danger-bg/40 p-3">
                  <div className="text-xs font-medium text-danger mb-1.5">Error</div>
                  <ul className="text-xs text-danger/90 space-y-0.5 list-disc list-inside">
                    {preview.errors.map((e, i) => <li key={i}>{e}</li>)}
                  </ul>
                </div>
              )}

              {preview.warnings.length > 0 && (
                <div className="rounded-[8px] border border-warning/30 bg-warning-bg/40 p-3">
                  <div className="text-xs font-medium text-warning mb-1.5">Peringatan</div>
                  <ul className="text-xs text-warning/90 space-y-0.5 list-disc list-inside">
                    {preview.warnings.map((w, i) => <li key={i}>{w}</li>)}
                  </ul>
                </div>
              )}

              <table className="w-full text-sm border border-border rounded-[8px] overflow-hidden">
                <thead className="bg-bg-3">
                  <tr>
                    {['SKU', 'Harga Normal', 'Harga Promo'].map(h => (
                      <th key={h} className="px-3 py-2 text-left text-[11px] text-ink-3 font-medium">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {preview.items.map(it => {
                    const hasIssue = (it.issues ?? []).length > 0
                    return (
                      <tr key={it.seller_sku} className={hasIssue ? 'bg-danger-bg/20' : ''}>
                        <td className="px-3 py-2">
                          <div className="text-xs font-medium text-ink">{it.seller_sku}</div>
                          {it.product_name && <div className="text-[11px] text-ink-3 truncate max-w-[300px]">{it.product_name.slice(0, 60)}</div>}
                          {it.issues?.map((iss, i) => <div key={i} className="text-[11px] text-danger mt-0.5">{iss}</div>)}
                        </td>
                        <td className="px-3 py-2 text-xs text-ink-2">{it.current_price ? fmtRp(it.current_price) : '—'}</td>
                        <td className="px-3 py-2 text-xs font-medium text-success">{it.discounted_price ? fmtRp(it.discounted_price) : '—'}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>

              {preview.ready_to_execute && (
                <div className="space-y-3 pt-2 border-t border-border">
                  <label className="flex items-start gap-2 cursor-pointer">
                    <input type="checkbox" checked={confirmedAccept} onChange={e => setConfirmedAccept(e.target.checked)} className="mt-0.5" />
                    <span className="text-xs text-ink-2">
                      Saya yakin ingin BUAT promo baru di {nmp} dengan {preview.meta.valid_skus} SKU,
                      diskon {preview.meta.discount_pct}%, durasi {preview.meta.duration_hours} jam.
                      Aksi ini live di marketplace dan dicatat di audit log.
                    </span>
                  </label>
                  <div className="text-[11px] text-ink-3">
                    Token valid {Math.floor(remainingSec / 60)}:{String(remainingSec % 60).padStart(2, '0')}
                  </div>
                </div>
              )}
            </div>
          )}

          {step === 'done' && (
            <div className="py-10 text-center space-y-2">
              <IkonCheckCircle2 size={32} strokeWidth={1.5} className="mx-auto text-success" />
              <div className="text-sm font-medium text-success">Promo terkirim ke {nmp}</div>
              <div className="text-xs text-ink-3">Cek di Seller Center {nmp}. Akan ke-sync ke web app saat sync promo berikutnya.</div>
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 px-5 py-3 border-t border-border">
          {step === 'config' && (
            <>
              <Button variant="outline" onClick={onClose}>Batal</Button>
              <Button onClick={() => previewMut.mutate()} loading={previewMut.isPending}>Preview →</Button>
            </>
          )}
          {step === 'review' && (
            <>
              <Button variant="outline" onClick={() => { setStep('config'); setPreview(null) }}>← Edit</Button>
              <Button
                variant="danger"
                onClick={() => executeMut.mutate()}
                loading={executeMut.isPending}
                disabled={!confirmedAccept || !preview?.ready_to_execute || remainingSec === 0}
              >
                Buat Promo di {nmp}
              </Button>
            </>
          )}
          {step === 'done' && <Button onClick={onClose}>Tutup</Button>}
        </div>
      </div>
    </Lapisan>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="bg-bg-3 border border-border rounded-[8px] px-2.5 py-2">
      <div className="text-[11px] text-ink-3">{label}</div>
      <div className="text-sm font-medium text-ink truncate">{value}</div>
    </div>
  )
}

function toLocalDateTimeString(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}
