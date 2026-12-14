import { useState } from 'react'
import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { AlertTriangle } from 'lucide-react'

import { getPenjualanHariIni } from '@/api'
import { fmtRp, fmtNum } from '@/utils/formatters'
import { LABEL_MP } from '@/config/marketplace'

const PILIHAN = [
  { hari: 1, label: 'Hari ini' },
  { hari: 7, label: '7 hari' },
  { hari: 30, label: '30 hari' },
]

const AMBANG_JAM = 6

function basi(syncTerakhir: string | null): boolean {
  if (!syncTerakhir) return true
  return (Date.now() - new Date(syncTerakhir).getTime()) / 3600000 > AMBANG_JAM
}

function jamLalu(iso: string | null): string {
  if (!iso) return 'belum pernah'
  const j = (Date.now() - new Date(iso).getTime()) / 3600000
  if (j < 1) return `${Math.max(1, Math.round(j * 60))} menit lalu`
  if (j < 24) return `${Math.round(j)} jam lalu`
  return `${Math.round(j / 24)} hari lalu`
}

export default function PenjualanHarianPage() {
  const [hari, setHari] = useState(1)

  const { data, isError, isLoading, refetch } = useQuery({
    queryKey: ['penjualan-harian', hari],
    queryFn: () => getPenjualanHariIni(hari).then((r) => r.data),
    placeholderData: keepPreviousData,
    refetchInterval: 15 * 60 * 1000,
  })

  if (isError) return <div role="alert" className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">Penjualan tidak bisa dimuat. <button className="underline" onClick={() => refetch()}>Coba lagi</button></div>
  if (!data) return <p className="p-4 text-sm text-ink-3">Memuat penjualan…</p>

  const kanal = data?.per_marketplace ?? []
  const adaBasi = kanal.some((k) => basi(k.sync_terakhir))

  return (
    <div className="w-full space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-ink">Penjualan</h1>
          <p className="hidden sm:block mt-1 max-w-2xl text-sm text-ink-3">Termasuk pesanan yang belum cair.</p>
        </div>
        <div className="flex gap-1">
          {PILIHAN.map((p) => (
            <button
              key={p.hari}
              onClick={() => setHari(p.hari)}
              className={`rounded-lg px-3 py-1.5 text-xs transition-colors ${
                hari === p.hari
                  ? 'bg-accent/15 text-accent'
                  : 'text-ink-3 hover:bg-bg-3 hover:text-ink-2'
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-3">
        <div className="rounded-xl border border-border bg-bg-2 p-5">
          <div className="text-xs text-ink-3">Omzet</div>
          <div className="mt-1.5 text-2xl font-semibold tabular-nums text-ink">
            {fmtRp(data?.total.omzet ?? 0)}
          </div>
        </div>
        <div className="rounded-xl border border-border bg-bg-2 p-5">
          <div className="text-xs text-ink-3">Pesanan</div>
          <div className="mt-1.5 text-2xl font-semibold tabular-nums text-ink">
            {fmtNum(data?.total.order ?? 0)}
            <span className="ml-2 text-base font-normal text-ink-3">
              {fmtNum(data?.total.item ?? 0)} item
            </span>
          </div>
        </div>
        <div className="rounded-xl border border-border bg-bg-2 p-5">
          <div className="text-xs text-ink-3">Dibatalkan</div>
          <div className="mt-1.5 text-2xl font-semibold tabular-nums text-ink-2">
            {fmtNum(data?.total.order_batal ?? 0)}
          </div>
          <div className="mt-1 text-xs text-ink-3">tidak dihitung dalam omzet</div>
        </div>
      </div>

      {adaBasi && (
        <div className="flex items-start gap-2 rounded-xl border border-warning/30 bg-warning-bg p-4 text-sm text-warning">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" />
          <p className="leading-relaxed">
            Ada kanal yang <span className="font-semibold">belum tersinkron</span>{' '}
            lebih dari {AMBANG_JAM} jam. Nol di kanal itu berarti belum diperiksa,
            bukan belum ada penjualan.
          </p>
        </div>
      )}

      <div className="rounded-xl border border-border bg-bg-2 p-5">
        <div className="text-sm font-medium text-ink">Per marketplace</div>
        {isLoading && <div className="mt-3 text-sm text-ink-3">Memuat…</div>}
        <div className="mt-4 overflow-x-auto">
          <table className="kartu-hp w-full min-w-[620px] text-sm">
            <thead>
              <tr className="text-left text-xs text-ink-3">
                <th className="pb-2 pr-4 font-normal">Marketplace</th>
                <th className="pb-2 pr-4 text-right font-normal">Omzet</th>
                <th className="pb-2 pr-4 text-right font-normal">Order</th>
                <th className="pb-2 pr-4 text-right font-normal">Item</th>
                <th className="pb-2 pr-4 text-right font-normal">Batal</th>
                <th className="pb-2 pr-4 font-normal">Sinkron terakhir</th>
                <th className="pb-2 font-normal">Penjualan terakhir</th>
              </tr>
            </thead>
            <tbody>
              {kanal.map((k) => {
                const tua = basi(k.sync_terakhir)
                return (
                  <tr key={k.marketplace} className="border-t border-border">
                    <td className="py-2.5 pr-4 text-ink-2">
                      {LABEL_MP[k.marketplace] ?? k.marketplace}
                    </td>
                    <td className="py-2.5 pr-4 text-right tabular-nums text-ink">
                      {fmtRp(k.omzet)}
                    </td>
                    <td className="py-2.5 pr-4 text-right tabular-nums text-ink-2">{k.order}</td>
                    <td className="py-2.5 pr-4 text-right tabular-nums text-ink-3">{k.item}</td>
                    <td className="py-2.5 pr-4 text-right tabular-nums text-ink-3">
                      {k.order_batal || '—'}
                    </td>
                    <td className={`py-2.5 pr-4 text-xs ${tua ? 'text-danger' : 'text-ink-3'}`}>
                      {jamLalu(k.sync_terakhir)}
                      {tua ? ' · tertinggal' : ''}
                    </td>
                    <td className="py-2.5 text-xs text-ink-3">
                      {k.pesanan_terakhir
                        ? new Date(k.pesanan_terakhir).toLocaleDateString('id-ID', {
                            day: '2-digit', month: 'short', year: 'numeric',
                          })
                        : 'belum ada'}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      {(data?.produk_teratas?.length ?? 0) > 0 && (
        <div className="rounded-xl border border-border bg-bg-2 p-5">
          <div className="text-sm font-medium text-ink">Produk terlaris</div>
          <div className="mt-4 overflow-x-auto">
            <table className="kartu-hp w-full min-w-[560px] text-sm">
              <thead>
                <tr className="text-left text-xs text-ink-3">
                  <th className="pb-2 pr-4 font-normal">SKU</th>
                  <th className="pb-2 pr-4 text-right font-normal">Qty</th>
                  <th className="pb-2 pr-4 text-right font-normal">Omzet</th>
                  <th className="pb-2 font-normal">Terjual di</th>
                </tr>
              </thead>
              <tbody>
                {data!.produk_teratas.map((p) => (
                  <tr key={(p.sku ?? '') + (p.produk ?? '')} className="border-t border-border">
                    <td className="py-2.5 pr-4 text-ink-2">{p.sku ?? p.produk ?? '—'}</td>
                    <td className="py-2.5 pr-4 text-right tabular-nums text-ink">{p.qty}</td>
                    <td className="py-2.5 pr-4 text-right tabular-nums text-ink-2">{fmtRp(p.omzet)}</td>
                    <td className="py-2.5 text-xs text-ink-3">
                      {p.marketplace.map((m) => LABEL_MP[m] ?? m).join(', ')}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
