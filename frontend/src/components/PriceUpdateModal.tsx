import { X as IkonX, CheckCircle2 as IkonCheckCircle2 } from 'lucide-react'
import { useState, useEffect } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Button } from '@/components/ui'
import { useToast } from '@/components/ui/Toast'
import { previewHargaMp, executeHargaMp, type MpTulis } from '@/api'
import { fmtRp } from '@/utils/formatters'
import { LABEL_MP } from '@/config/marketplace'
import Lapisan from '@/components/ui/Lapisan'

interface SKUChange {
  seller_sku: string
  current_price?: number | null
  nama_produk?: string | null
}

const NAMA_MP = LABEL_MP as Record<MpTulis, string>

interface Props {
  marketplace?: MpTulis
  shopId: string
  initialChanges: SKUChange[]
  onClose: () => void
  onSuccess?: () => void
}

export default function PriceUpdateModal({ marketplace = 'tiktok', shopId, initialChanges, onClose, onSuccess }: Props) {
  const toast = useToast()

  const [step, setStep] = useState<'input' | 'review' | 'done'>('input')
  const [changes, setChanges] = useState(
    initialChanges.map(c => ({
      seller_sku: c.seller_sku,
      nama_produk: c.nama_produk ?? null,
      current_price_hint: c.current_price ?? null,
      new_price: '' as string,
    }))
  )
  const [preview, setPreview] = useState<Awaited<ReturnType<typeof previewHargaMp>> | null>(null)
  const [confirmedAccept, setConfirmedAccept] = useState(false)
  const [remainingSec, setRemainingSec] = useState(0)

  useEffect(() => {
    if (!preview || step !== 'review') return
    setRemainingSec(preview.valid_until_seconds)
    const interval = setInterval(() => {
      setRemainingSec(s => {
        if (s <= 1) {
          clearInterval(interval)
          toast.warning('Token confirmation kedaluwarsa, klik Preview ulang')
          setStep('input')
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
      const payload = changes
        .filter(c => c.new_price && Number(c.new_price) > 0)
        .map(c => ({ seller_sku: c.seller_sku, new_price: Number(c.new_price) }))
      if (!payload.length) throw new Error('Isi minimal 1 harga baru')
      return previewHargaMp(marketplace, shopId, payload)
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
      return executeHargaMp(marketplace, shopId, preview.confirmation_token)
    },
    onSuccess: (data) => {
      const okCount = data.ok
      const errCount = data.gagal
      if (errCount === 0) {
        toast.success(`${okCount} produk berhasil di-update di ${NAMA_MP[marketplace]}`)
      } else {
        toast.warning(`${okCount} sukses, ${errCount} gagal, cek detail di Audit Log`)
      }
      setStep('done')
      onSuccess?.()
      setTimeout(onClose, 1500)
    },
    onError: (e: Error) => toast.error(e.message ?? 'Execute gagal'),
  })

  return (
    <Lapisan className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40 backdrop-blur-sm">
      <div className="bg-bg-2 w-full max-w-2xl max-h-[90vh] flex flex-col rounded-2xl border border-border shadow-2xl">

        <div className="flex items-center justify-between px-5 py-3.5 border-b border-border">
          <div>
            <h3 className="font-medium text-ink">Update Harga di {NAMA_MP[marketplace]}</h3>
            <p className="text-xs text-ink-3 mt-0.5">
              {step === 'input' && 'Isi harga baru per SKU, lalu klik Preview'}
              {step === 'review' && `Review perubahan sebelum kirim ke ${NAMA_MP[marketplace]}`}
              {step === 'done' && 'Selesai'}
            </p>
          </div>
          <button onClick={onClose} className="text-ink-3 hover:text-ink p-1 rounded"><IkonX size={14} strokeWidth={1.5} /></button>
        </div>

        <div className="overflow-y-auto p-5 flex-1">
          {step === 'input' && (
            <div className="space-y-3">
              <div className="px-3 py-2 bg-accent/5 border border-accent/20 rounded-[8px] text-xs text-ink-2">
                <strong>Strict mode:</strong> harga baru harus ≥ 50% HPP dan ≤ 5x harga saat ini, jika tidak ditolak.
                Max 10 SKU per batch.
              </div>

              <table className="w-full text-sm">
                <thead>
                  <tr>
                    <th className="text-left text-[11px] text-ink-3 font-medium py-2">SKU / produk</th>
                    <th className="text-right text-[11px] text-ink-3 font-medium py-2">Harga saat ini</th>
                    <th className="text-right text-[11px] text-ink-3 font-medium py-2">Harga baru</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {changes.map((c, idx) => (
                    <tr key={c.seller_sku}>
                      <td className="py-2.5">
                        <div className="text-xs font-medium text-ink">{c.seller_sku}</div>
                        {c.nama_produk && <div className="text-[11px] text-ink-3">{c.nama_produk.slice(0, 40)}</div>}
                      </td>
                      <td className="py-2.5 text-right text-xs text-ink-2">
                        {c.current_price_hint ? fmtRp(c.current_price_hint) : '—'}
                      </td>
                      <td className="py-2.5 text-right">
                        <input
                          type="number"
                          value={c.new_price}
                          onChange={e => {
                            const v = e.target.value
                            setChanges(prev => prev.map((it, i) => i === idx ? { ...it, new_price: v } : it))
                          }}
                          placeholder="0"
                          className="w-32 px-2 py-1 text-sm text-right bg-bg-3 border border-border rounded text-ink focus:outline-none focus:ring-1 focus:ring-accent/30"
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {step === 'review' && preview && (
            <div className="space-y-4">
              {preview.errors.length > 0 && (
                <div className="rounded-[8px] border border-danger/30 bg-danger-bg/40 p-3">
                  <div className="text-xs font-medium text-danger mb-1.5">Error, Tidak bisa lanjut</div>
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
                    {['SKU', 'Saat ini', '→', 'Baru', 'Δ%'].map(h => (
                      <th key={h} className="px-3 py-2 text-left text-[11px] text-ink-3 font-medium">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {preview.items.map(it => {
                    const hasIssues = (it.issues ?? []).length > 0
                    return (
                      <tr key={it.seller_sku} className={hasIssues ? 'bg-danger-bg/20' : ''}>
                        <td className="px-3 py-2">
                          <div className="text-xs font-medium text-ink">{it.seller_sku}</div>
                          {it.tiktok_sku_id && <div className="text-[11px] text-ink-3 font-mono">tt:{it.tiktok_sku_id.slice(0, 10)}…</div>}
                          {it.issues?.map((iss, i) => (
                            <div key={i} className="text-[11px] text-danger mt-0.5">{iss}</div>
                          ))}
                        </td>
                        <td className="px-3 py-2 text-xs text-ink-2">{it.current_price ? fmtRp(it.current_price) : '—'}</td>
                        <td className="px-3 py-2 text-ink-3">→</td>
                        <td className="px-3 py-2 text-xs font-medium text-ink">{fmtRp(it.new_price)}</td>
                        <td className="px-3 py-2">
                          {it.delta_pct != null && (
                            <span className={`text-[11px] font-medium ${it.delta_pct > 0 ? 'text-success' : it.delta_pct < 0 ? 'text-danger' : 'text-ink-3'}`}>
                              {it.delta_pct > 0 ? '+' : ''}{it.delta_pct.toFixed(1)}%
                            </span>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>

              {preview.ready_to_execute && (
                <div className="space-y-3 pt-2 border-t border-border">
                  <label className="flex items-start gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={confirmedAccept}
                      onChange={e => setConfirmedAccept(e.target.checked)}
                      className="mt-0.5"
                    />
                    <span className="text-xs text-ink-2">
                      Saya yakin perubahan harga di atas BENAR dan ingin meng-update {preview.items.length} SKU di {NAMA_MP[marketplace]} secara real.
                      Aksi ini akan mengubah data live marketplace dan dicatat di audit log.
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
              <div className="text-sm font-medium text-success">Update terkirim ke {NAMA_MP[marketplace]}</div>
              <div className="text-xs text-ink-3">Data sinkron di {NAMA_MP[marketplace]} dalam beberapa menit.</div>
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 px-5 py-3 border-t border-border">
          {step === 'input' && (
            <>
              <Button variant="outline" onClick={onClose}>Batal</Button>
              <Button
                onClick={() => previewMut.mutate()}
                loading={previewMut.isPending}
                disabled={!changes.some(c => c.new_price && Number(c.new_price) > 0)}
              >
                Preview →
              </Button>
            </>
          )}
          {step === 'review' && (
            <>
              <Button variant="outline" onClick={() => { setStep('input'); setPreview(null) }}>← Edit</Button>
              <Button
                variant="danger"
                onClick={() => executeMut.mutate()}
                loading={executeMut.isPending}
                disabled={!confirmedAccept || !preview?.ready_to_execute || remainingSec === 0}
              >
                Kirim ke {NAMA_MP[marketplace]}
              </Button>
            </>
          )}
          {step === 'done' && (
            <Button onClick={onClose}>Tutup</Button>
          )}
        </div>
      </div>
    </Lapisan>
  )
}
