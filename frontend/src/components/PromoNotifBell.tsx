import { LABEL_MP_PENDEK } from '@/config/marketplace'
import { useState, useRef, useEffect } from 'react'
import { Bell, X, ChevronRight } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { getExpiringPromotions } from '@/api'
import IkonPromo from '@/components/IkonPromo'
import type { PromoRow } from '@/types'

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

export default function PromoNotifBell() {
  const [open, setOpen] = useState(false)
  const panelRef = useRef<HTMLDivElement>(null)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const navigate = useNavigate()

  // Every 30 min: each poll is a DB query, and Neon only sleeps after 5 idle minutes — a 5-minute poll from
  // an open tab kept the database awake around the clock. Promo expiry is a day-scale event.
  const { data } = useQuery({
    queryKey:      ['promo-expiring'],
    queryFn:       () => getExpiringPromotions().then(r => r.data),
    refetchInterval: 30 * 60 * 1000,
    staleTime:     2 * 60 * 1000,
  })

  const expiring = data?.expiring ?? []
  const expired  = data?.expired  ?? []
  const totalCount = expiring.length + expired.length

  useEffect(() => {
    if (!open) return
    function handleClickOutside(e: MouseEvent) {
      if (
        panelRef.current && !panelRef.current.contains(e.target as Node) &&
        buttonRef.current && !buttonRef.current.contains(e.target as Node)
      ) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [open])

  function goToPromo() {
    setOpen(false)
    navigate('/promo')
  }

  return (
    <div className="relative">
      <button
        ref={buttonRef}
        onClick={() => setOpen(o => !o)}
        className="relative flex items-center justify-center w-8 h-8 rounded-full hover:bg-bg-3 text-ink-3 hover:text-ink transition-colors"
        title="Notifikasi promo"
      >
        <Bell size={16} strokeWidth={1.8} />
        {totalCount > 0 && (
          <span className="absolute -top-0.5 -right-0.5 flex items-center justify-center w-4 h-4 rounded-full bg-danger text-white text-[11px] font-medium leading-none">
            {totalCount > 9 ? '9+' : totalCount}
          </span>
        )}
      </button>

      {open && (
        <div
          ref={panelRef}
          className="absolute right-0 top-10 w-80 bg-bg-2 border border-border rounded-[12px] shadow-xl z-50 overflow-hidden"
        >
          <div className="flex items-center justify-between px-4 py-3 border-b border-border">
            <div className="flex items-center gap-2">
              <Bell size={14} className="text-ink-3" />
              <span className="text-sm font-semibold text-ink">Notifikasi Promo</span>
            </div>
            <button onClick={() => setOpen(false)} className="text-ink-3 hover:text-ink">
              <X size={14} />
            </button>
          </div>

          <div className="max-h-96 overflow-y-auto">
            {totalCount === 0 ? (
              <div className="py-10 text-center">
                                <div className="text-xs text-ink-3">Tidak ada promo yang hampir berakhir</div>
              </div>
            ) : (
              <>
                {expiring.length > 0 && (
                  <div>
                    <div className="px-4 py-2 text-xs font-medium text-warning bg-warning-bg border-b border-warning/20">
                      Segera berakhir ({expiring.length})
                    </div>
                    {expiring.map(p => (
                      <NotifItem
                        key={p.id}
                        promo={p}
                        urgency={p.sisa_hari !== null && p.sisa_hari <= 1 ? 'danger' : 'warning'}
                        onClick={goToPromo}
                      />
                    ))}
                  </div>
                )}

                {expired.length > 0 && (
                  <div>
                    <div className="px-4 py-2 text-xs font-medium text-ink-3 bg-bg-3 border-b border-border">
                      Sudah berakhir ({expired.length})
                    </div>
                    {expired.map(p => (
                      <NotifItem
                        key={p.id}
                        promo={p}
                        urgency="normal"
                        onClick={goToPromo}
                      />
                    ))}
                  </div>
                )}
              </>
            )}
          </div>

          <button
            onClick={goToPromo}
            className="w-full flex items-center justify-center gap-1.5 px-4 py-2.5 text-xs font-medium text-accent border-t border-border hover:bg-accent/5 transition-colors"
          >
            Lihat semua promo <ChevronRight size={12} />
          </button>
        </div>
      )}
    </div>
  )
}

function NotifItem({
  promo,
  urgency,
  onClick,
}: {
  promo: PromoRow
  urgency: 'danger' | 'warning' | 'normal'
  onClick: () => void
}) {
  const urgencyCls = {
    danger:  'text-danger',
    warning: 'text-warning',
    normal:  'text-ink-3',
  }[urgency]

  return (
    <button
      onClick={onClick}
      className="w-full flex items-start gap-3 px-4 py-3 hover:bg-bg-3 transition-colors text-left border-b border-border/50 last:border-0"
    >
      <IkonPromo tipe={promo.tipe} />
      <div className="flex-1 min-w-0">
        <div className="text-sm font-medium text-ink truncate">{promo.nama}</div>
        <div className="text-xs text-ink-3 mt-0.5">
          Berakhir: {formatDate(promo.berakhir_at)}
          {promo.marketplace && (
            <span className="ml-1.5 text-ink-3">· {LABEL_MP_PENDEK[promo.marketplace] ?? promo.marketplace}</span>
          )}
        </div>
      </div>
      <span className={`text-[11px] font-semibold shrink-0 mt-0.5 ${urgencyCls}`}>
        {sisaLabel(promo)}
      </span>
    </button>
  )
}
