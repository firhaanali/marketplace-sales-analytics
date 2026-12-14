import { useState, useRef, useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getSyncOverview } from '@/api'
import { LABEL_MP } from '@/config/marketplace'

// Cadangan bila API belum mengirim interval_menit (backend versi lama).
const JEDA_CADANGAN_MENIT = 120

export default function SyncFreshnessBadge() {
  const [open, setOpen] = useState(false)
  const panelRef = useRef<HTMLDivElement>(null)
  const buttonRef = useRef<HTMLButtonElement>(null)

  const { data } = useQuery({
    queryKey: ['sync-overview'],
    queryFn: () => getSyncOverview().then(r => r.data),
    retry: 1,
    staleTime: 60 * 1000,
    refetchInterval: 60 * 1000,
  })

  useEffect(() => {
    if (!open) return
    function handler(e: MouseEvent) {
      const t = e.target as Node
      if (
        panelRef.current && !panelRef.current.contains(t) &&
        buttonRef.current && !buttonRef.current.contains(t)
      ) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [open])

  if (!data || !data.shops.length) return null

  const minsAgo = data.minutes_since_oldest
  const jedaMenit = data.interval_menit ?? JEDA_CADANGAN_MENIT

  // Warna mengikuti jeda sinkron otomatis: hijau ≤ 3 putaran, kuning ≤ 6, merah lebih dari itu.
  function freshnessText(mins: number | null, gagal = false): { text: string; cls: string; dotCls: string } {
    const teks = mins == null ? 'Belum pernah'
      : mins < 60 ? `${mins} mnt` : mins < 60 * 24 ? `${Math.floor(mins / 60)}j ${mins % 60}m` : `${Math.floor(mins / 60 / 24)} hari`
    if (gagal || mins == null || mins > jedaMenit * 6) return { text: teks, cls: 'text-danger', dotCls: 'bg-danger' }
    if (mins > jedaMenit * 3) return { text: teks, cls: 'text-warning', dotCls: 'bg-warning' }
    return { text: teks, cls: 'text-success', dotCls: 'bg-success' }
  }

  const hasError = data.shops.some(s => s.last_sync_status === 'error')
  const fresh = freshnessText(minsAgo, hasError)

  return (
    <div className="relative">
      <button
        ref={buttonRef}
        onClick={() => setOpen(o => !o)}
        className={`flex items-center gap-1.5 px-2 py-1 rounded-[6px] hover:bg-bg-3/60 transition-colors text-[11px] ${
          hasError ? 'border border-danger/30' : ''
        }`}
        title="Klik untuk detail sync"
      >
        <span className={`w-1.5 h-1.5 rounded-full ${fresh.dotCls} animate-pulse`} />
        <span className={`font-medium ${fresh.cls}`}>
          <span className="hidden sm:inline">Sync {fresh.text} lalu</span>
          <span className="sm:hidden">{fresh.text}</span>
        </span>
        {hasError && <span className="text-danger text-xs leading-none">!</span>}
        <svg className={`w-2.5 h-2.5 text-ink-3 transition-transform ${open ? 'rotate-180' : ''}`} viewBox="0 0 20 20" fill="currentColor">
          <path fillRule="evenodd" d="M5.23 7.21a.75.75 0 011.06.02L10 11.06l3.71-3.83a.75.75 0 111.08 1.04l-4.25 4.39a.75.75 0 01-1.08 0L5.21 8.27a.75.75 0 01.02-1.06z" clipRule="evenodd" />
        </svg>
      </button>

      {open && (
        <div
          ref={panelRef}
          className="absolute right-0 top-9 w-72 bg-bg-2 border border-border rounded-[10px] shadow-xl z-50 overflow-hidden text-xs"
        >
          <div className="px-4 py-3 bg-bg-3/50 border-b border-border">
            <div className="flex items-center justify-between">
              <span className="font-medium text-ink">Sync marketplace</span>
            </div>
          </div>

          <div className="divide-y divide-border">
            {data.shops.map(s => {
              const shopFresh = freshnessText(s.minutes_ago, s.last_sync_status === 'error')
              return (
                <div key={`${s.marketplace}:${s.shop_id}`} className="px-4 py-2.5">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-1.5">
                    <span className={`w-1.5 h-1.5 rounded-full ${shopFresh.dotCls}`} />
                    <span className="text-xs font-medium text-ink">{LABEL_MP[s.marketplace] ?? s.marketplace}</span>
                  </div>
                  <span className={`text-[11px] ${shopFresh.cls}`}>
                    {s.last_sync_status === 'error' ? 'Gagal' : s.minutes_ago != null ? `${shopFresh.text} lalu` : shopFresh.text}
                  </span>
                </div>
                {s.last_error && <div className="mt-1 text-[11px] text-danger break-words line-clamp-3">{s.last_error}</div>}
                </div>
              )
            })}
          </div>
        </div>
      )}
    </div>
  )
}
