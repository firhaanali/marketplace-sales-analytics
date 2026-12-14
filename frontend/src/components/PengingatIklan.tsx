import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { getAdsCalendar } from '@/api'
import { fmtRp } from '@/utils/formatters'
import { Megaphone, ArrowRight } from 'lucide-react'

export default function PengingatIklan() {
  const { data } = useQuery({
    queryKey: ['ads-calendar-reminder'],
    queryFn: () => getAdsCalendar().then(r => r.data),
    staleTime: 30 * 60_000,
  })

  if (!data?.besok_iklan) return null

  const besok = data.hari.find(h => h.tanggal === data.besok)
  const ev = besok?.events.map(e => e.label).join(' · ')

  return (
    <Link
      to="/kalender-iklan"
      className="flex items-start gap-3 bg-accent/10 border border-accent/30 rounded-[10px] p-3.5
                 hover:bg-accent/15 transition-colors"
    >
      <Megaphone size={16} strokeWidth={1.5} className="text-accent shrink-0 mt-0.5" />
      <div className="flex-1 min-w-0">
        <p className="text-sm font-medium text-ink">
          Besok hari beriklan, nyalakan jam {data.jam.mulai}–{data.jam.selesai}
        </p>
        <p className="text-xs text-ink-2 mt-0.5">
          Anggaran {fmtRp(data.budget_per_hari)}
          {besok?.order_hari ? ` · rata-rata ${besok.order_hari} order/hari` : ''}
          {ev ? ` · ${ev}` : ''}
        </p>
      </div>
      <ArrowRight size={16} className="text-accent shrink-0 mt-0.5" />
    </Link>
  )
}
