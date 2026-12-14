import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getPembeliBerulang } from '@/api'
import { LABEL_MP } from '@/config/marketplace'
import { bulanLabel, fmtNum, fmtRp } from '@/utils/formatters'

export default function PembeliBerulang() {
  const [mp, setMp] = useState('tiktok')
  const { data, isLoading } = useQuery({ queryKey: ['pembeli-berulang'], queryFn: () => getPembeliBerulang(12), staleTime: 30 * 60_000 })
  const baris = (data?.bulan ?? []).filter(b => b.marketplace === mp).reverse()
  const ada = [...new Set((data?.bulan ?? []).map(b => b.marketplace))]

  return (
    <section className="space-y-3 rounded-xl border border-border bg-bg-2 p-3 sm:p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto text-base font-medium text-ink">Pembeli baru vs pembeli lama</h2>
        <div className="flex rounded-lg border border-border bg-bg-3 p-0.5 text-sm">
          {ada.map(k => (
            <button key={k} type="button" onClick={() => setMp(k)}
              className={`rounded-md px-3 py-1 ${mp === k ? 'bg-bg-2 text-ink shadow-sm' : 'text-ink-3 hover:text-ink'}`}>
              {LABEL_MP[k] ?? k}
            </button>
          ))}
        </div>
      </div>
      {isLoading ? <p className="text-sm text-ink-3">Memuat…</p> : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm tabular-nums">
            <thead className="text-left text-xs text-ink-3">
              <tr>
                <th className="py-1.5 pr-3 font-normal">Bulan</th>
                <th className="py-1.5 pr-3 text-right font-normal">Pesanan</th>
                <th className="py-1.5 pr-3 text-right font-normal">Dari pembeli lama</th>
                <th className="py-1.5 pr-3 text-right font-normal">Omzet pembeli lama</th>
                <th className="py-1.5 pr-3 text-right font-normal">Pembeli baru</th>
                <th className="py-1.5 text-right font-normal">Tanpa identitas</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border text-ink-2">
              {baris.map(b => (
                <tr key={b.bulan}>
                  <td className="py-1.5 pr-3 text-ink">{bulanLabel(b.bulan)}</td>
                  <td className="py-1.5 pr-3 text-right">{fmtNum(b.pesanan)}</td>
                  <td className="py-1.5 pr-3 text-right">{b.pesanan_lama_pct == null ? '—' : `${b.pesanan_lama_pct}%`} <span className="text-ink-3">({fmtNum(b.pesanan_lama)})</span></td>
                  <td className="py-1.5 pr-3 text-right">{fmtRp(b.omzet_lama)}</td>
                  <td className="py-1.5 pr-3 text-right">{fmtNum(b.pembeli_baru)}</td>
                  <td className="py-1.5 text-right text-ink-3">{fmtNum(b.tanpa_identitas)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
