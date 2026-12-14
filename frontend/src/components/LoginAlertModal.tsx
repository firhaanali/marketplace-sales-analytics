import { LABEL_MP_PENDEK } from '@/config/marketplace'
import { useState, useEffect } from 'react'
import { AlertTriangle, X, ChevronRight, CalendarClock } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { getExpiringPromotions } from '@/api'
import IkonPromo from '@/components/IkonPromo'
import type { PromoRow } from '@/types'
import Lapisan from '@/components/ui/Lapisan'

const SEEN_KEY = 'tokocontoh_login_alert_seen'

function sisaLabel(p: PromoRow): string {
  if (p.sisa_hari === null) return 'Sudah berakhir'
  if (p.sisa_hari === 0)    return 'Berakhir hari ini!'
  if (p.sisa_hari === 1)    return 'Berakhir besok'
  return `Sisa ${p.sisa_hari} hari`
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleDateString('id-ID', {
      day: '2-digit', month: 'short', year: 'numeric',
    })
  } catch { return iso }
}

export default function LoginAlertModal() {
  const [open, setOpen] = useState(false)
  const navigate = useNavigate()

  const { data } = useQuery({
    queryKey:  ['promo-expiring'],
    queryFn:   () => getExpiringPromotions().then(r => r.data),
    staleTime: 2 * 60 * 1000,
  })

  const expiring = data?.expiring ?? []
  const expired  = data?.expired  ?? []

  useEffect(() => {
    if (!data) return
    if (expiring.length === 0 && expired.length === 0) return
    try { if (sessionStorage.getItem(SEEN_KEY)) return } catch {}
    setOpen(true)
  }, [data, expiring.length, expired.length])

  function dismiss() {
    try { sessionStorage.setItem(SEEN_KEY, '1') } catch {}
    setOpen(false)
  }

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') dismiss() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open])

  function goToPromo() {
    dismiss()
    navigate('/promo')
  }

  if (!open) return null

  return (
    // Klik di mana saja menutup popup, bukan hanya di tombol silang —
    // pengingat ini tidak menuntut keputusan, jadi memaksa membidik ikon
    // kecil di pojok hanya menambah langkah. Panel menghentikan rambatan
    // klik supaya memilih promo di dalamnya tidak ikut menutup.
    <Lapisan
      role="presentation"
      onClick={dismiss}
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-4"
    >
      <div
        role="dialog"
        aria-modal="true"
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md overflow-hidden rounded-[12px] border border-border bg-bg-2 shadow-xl"
      >
        <div className="flex items-center justify-between px-5 py-4 border-b border-border bg-warning-bg">
          <div className="flex items-center gap-2.5">
            <AlertTriangle size={18} className="text-warning" />
            <span className="text-sm font-semibold text-ink">Pengingat Promo &amp; Campaign</span>
          </div>
          <button onClick={dismiss} className="text-ink-3 hover:text-ink" title="Tutup" aria-label="Tutup">
            <X size={16} />
          </button>
        </div>

        <div className="px-5 pt-4 pb-2">
          <p className="text-xs text-ink-2 flex items-start gap-2">
            <CalendarClock size={14} className="text-warning shrink-0 mt-0.5" />
            <span>
              {expiring.length > 0 ? (
                <>
                  Ada <span className="font-semibold text-ink">{expiring.length}</span> promo/campaign yang{' '}
                  <span className="font-semibold text-warning">segera berakhir</span>
                  {expired.length > 0 && (
                    <> &amp; <span className="font-semibold text-ink-2">{expired.length}</span> sudah berakhir</>
                  )}
                  . Cek sebelum nonaktif otomatis.
                </>
              ) : (
                <>
                  Ada <span className="font-semibold text-ink">{expired.length}</span> promo/campaign yang{' '}
                  <span className="font-semibold text-ink-2">sudah berakhir</span>. Perlu dimatikan / diperpanjang?
                </>
              )}
            </span>
          </p>
        </div>

        <div className="max-h-72 overflow-y-auto px-2 pb-2">
          {expiring.map(p => {
            const danger = p.sisa_hari !== null && p.sisa_hari <= 1
            return (
              <button
                key={p.id}
                onClick={goToPromo}
                className="w-full flex items-start gap-3 px-3 py-2.5 rounded-[10px] hover:bg-bg-3 transition-colors text-left"
              >
                <IkonPromo tipe={p.tipe} />
                <div className="flex-1 min-w-0">
                  <div className="text-sm font-medium text-ink truncate">{p.nama}</div>
                  <div className="text-xs text-ink-3 mt-0.5">
                    Berakhir: {formatDate(p.berakhir_at)}
                    {p.marketplace && <span className="ml-1.5">· {LABEL_MP_PENDEK[p.marketplace] ?? p.marketplace}</span>}
                  </div>
                </div>
                <span className={`text-[11px] font-semibold shrink-0 mt-0.5 ${danger ? 'text-danger' : 'text-warning'}`}>
                  {sisaLabel(p)}
                </span>
              </button>
            )
          })}

          {expired.length > 0 && (
            <>
              <div className="px-3 pt-2 pb-1 text-xs font-medium text-ink-3">
                Sudah berakhir
              </div>
              {expired.map(p => (
                <button
                  key={p.id}
                  onClick={goToPromo}
                  className="w-full flex items-start gap-3 px-3 py-2.5 rounded-[10px] hover:bg-bg-3 transition-colors text-left opacity-75"
                >
                  <IkonPromo tipe={p.tipe} />
                  <div className="flex-1 min-w-0">
                    <div className="text-sm font-medium text-ink truncate">{p.nama}</div>
                    <div className="text-xs text-ink-3 mt-0.5">
                      Berakhir: {formatDate(p.berakhir_at)}
                      {p.marketplace && <span className="ml-1.5">· {LABEL_MP_PENDEK[p.marketplace] ?? p.marketplace}</span>}
                    </div>
                  </div>
                  <span className="text-[11px] font-semibold shrink-0 mt-0.5 text-ink-3">Berakhir</span>
                </button>
              ))}
            </>
          )}
        </div>

        <div className="flex items-center gap-2 px-5 py-3 border-t border-border">
          <button
            onClick={dismiss}
            className="flex-1 px-4 py-2 text-xs font-medium text-ink-2 rounded-[10px] border border-border hover:bg-bg-3 transition-colors"
          >
            Nanti saja
          </button>
          <button
            onClick={goToPromo}
            className="flex-1 flex items-center justify-center gap-1.5 px-4 py-2 text-xs font-semibold text-white bg-accent rounded-[10px] hover:opacity-90 transition-opacity"
          >
            Kelola promo <ChevronRight size={13} />
          </button>
        </div>
      </div>
    </Lapisan>
  )
}
