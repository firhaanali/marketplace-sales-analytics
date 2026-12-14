import { useQuery } from '@tanstack/react-query'
import { getCodPesananTerbuka } from '@/api'
import { fmtNum, fmtRp } from '@/utils/formatters'

const LEVEL: Record<string, string> = { high_risk: 'High Risk', mencurigakan: 'Mencurigakan', waspada: 'Waspada' }
const tgl = (v?: string | null) => v ? new Date(v).toLocaleDateString('id-ID', { day: '2-digit', month: 'short' }) : '—'

export default function CodPesananTerbuka({ marketplace, minScore }: { marketplace: string; minScore: number }) {
  const { data = [], isLoading, isError } = useQuery({
    queryKey: ['cod-pesanan-terbuka', marketplace, minScore],
    queryFn: () => getCodPesananTerbuka(marketplace || undefined, Math.max(minScore, 30)).then(r => r.data),
    staleTime: 60_000,
  })

  return <div className="rounded-xl border border-border bg-bg-2 p-4 space-y-3">
    <div>
      <h2 className="text-lg font-semibold text-ink">Perlu dicek sebelum dikirim</h2>
      <p className="text-sm text-ink-3">Pesanan COD yang belum dikirim, dari pembeli atau alamat dengan riwayat batal/gagal kirim. Skor dari riwayat, bukan vonis.</p>
    </div>
    {isError && <p className="text-sm text-danger">Daftar tidak bisa dimuat.</p>}
    {isLoading ? <p className="text-sm text-ink-3">Memuat…</p> : !isError && data.length === 0 ? <p className="text-sm text-ink-3">Tidak ada pesanan COD berisiko yang menunggu dikirim.</p> : null}
    {data.length > 0 && <div className="divide-y divide-border">
      {data.map(o => <div key={o.order_id} className="grid gap-1 py-3 text-sm text-ink-2 sm:grid-cols-[1.2fr_1fr_1fr_auto] sm:items-center [overflow-wrap:anywhere]">
        <div><div className="font-medium text-ink">{o.order_id}</div><div className="text-xs text-ink-3">{o.marketplace} · {o.buyer_username || '—'}</div></div>
        <div>{o.area_label ?? '—'}<div className="text-xs text-ink-3">{fmtRp(o.order_amount)} · batas kirim {tgl(o.shipping_due_time)}</div></div>
        <div className="text-xs">Pembeli {fmtNum(o.skor_pembeli)} ({fmtNum(o.cod_dibatalkan_pembeli)}/{fmtNum(o.total_cod_pembeli)} COD batal) · Alamat {fmtNum(o.skor_alamat)}</div>
        <span className={`w-fit rounded-full px-2 py-1 text-xs ${o.risk_level === 'waspada' ? 'bg-warning-bg text-warning' : 'bg-danger-bg text-danger'}`}>{LEVEL[o.risk_level ?? ''] ?? '—'} · {fmtNum(o.risk_score)}</span>
      </div>)}
    </div>}
  </div>
}
