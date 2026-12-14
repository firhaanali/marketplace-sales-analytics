import { useState } from 'react'
import { useBatasHP } from '@/hooks/useBatasHP'
import MuatLagi from '@/components/MuatLagi'
import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { getBroadcastPlan, type BroadcastPlanItem } from '@/api'
import { useToast } from '@/components/ui/Toast'
import { MessageSquare, Copy, Clock, Check } from 'lucide-react'

const MAKS_JUDUL = 70
const MAKS_ISI = 500

export default function Broadcast() {
  const toast = useToast()
  const [hariData, setHariData] = useState(180)
  const [disalin, setDisalin] = useState<string | null>(null)

  const { data, isLoading } = useQuery({
    queryKey: ['broadcast-plan', hariData],
    queryFn: () => getBroadcastPlan(hariData).then(r => r.data),
    placeholderData: keepPreviousData,
    staleTime: 5 * 60_000,
  })

  async function salin(teks: string, tanda: string) {
    try {
      await navigator.clipboard.writeText(teks)
      setDisalin(tanda)
      setTimeout(() => setDisalin(null), 1500)
    } catch {
      toast.error('Gagal menyalin')
    }
  }

  const lihatRencana = useBatasHP(data?.rencana ?? [], 5)
  const jamMax = Math.max(1, ...(data?.histogram_jam ?? []).map(h => h.order))
  const hariMax = Math.max(1, ...(data?.histogram_hari ?? []).map(h => h.order))
  const jamTerbaik = [...(data?.histogram_jam ?? [])].sort((a, b) => b.order - a.order).slice(0, 3)

  return (
    <div className="p-6 lg:p-8 page-wide space-y-5">
      <header className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h1 className="text-2xl font-medium text-ink flex items-center gap-2">
            <MessageSquare size={22} className="text-accent" /> Rencana Broadcast
          </h1>
          <p className="hidden sm:block text-sm text-ink-3 mt-1">Tujuh kuota mingguan TikTok, dijadwalkan pada jam pembeli paling aktif.</p>
        </div>
        <select
          value={hariData}
          onChange={e => setHariData(Number(e.target.value))}
          className="px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-sm text-ink focus:outline-none focus:border-accent"
        >
          <option value={90}>Data 90 hari</option>
          <option value={180}>Data 180 hari</option>
          <option value={365}>Data 365 hari</option>
        </select>
      </header>

      {isLoading && <div className="text-sm text-ink-3">Memuat…</div>}

      {data && (
        <>
          <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="bg-bg-2 border border-border rounded-[12px] p-4">
              <h2 className="text-sm font-medium text-ink mb-3 flex items-center gap-1.5">
                <Clock size={15} className="text-accent" /> Transaksi per jam (WIB)
              </h2>
              <div className="flex items-end gap-[3px] h-28">
                {data.histogram_jam.map(h => {
                  const puncak = jamTerbaik.some(t => t.jam === h.jam)
                  return (
                    <div key={h.jam} className="flex-1 h-full flex flex-col justify-end group relative">
                      <div
                        className={`rounded-t-[2px] ${puncak ? 'bg-accent' : 'bg-ink-3/30'}`}
                        style={{ height: `${(h.order / jamMax) * 100}%` }}
                      />
                      <span className="absolute -top-5 left-1/2 -translate-x-1/2 text-[11px] text-ink whitespace-nowrap opacity-0 group-hover:opacity-100 bg-bg-3 px-1 rounded">
                        {String(h.jam).padStart(2, '0')}:00 · {h.order}
                      </span>
                    </div>
                  )
                })}
              </div>
              <div className="flex justify-between text-[11px] text-ink-3 mt-1">
                <span>00</span><span>06</span><span>12</span><span>18</span><span>23</span>
              </div>
              <p className="text-xs text-ink-3 mt-3">
                Puncak:{' '}
                <span className="text-ink font-medium">
                  {jamTerbaik.map(t => `${String(t.jam).padStart(2, '0')}:00`).join(' · ')}
                </span>
                . Broadcast dijadwalkan 1 jam sebelumnya agar pesan sudah dibaca saat mereka mulai belanja.
              </p>
            </div>

            <div className="bg-bg-2 border border-border rounded-[12px] p-4">
              <h2 className="text-sm font-medium text-ink mb-3">Transaksi per hari</h2>
              <div className="space-y-1.5">
                {data.histogram_hari.map(h => (
                  <div key={h.hari} className="flex items-center gap-2">
                    <span className="text-xs text-ink-2 w-14">{h.hari}</span>
                    <div className="flex-1 bg-bg-3 rounded-full h-2.5 overflow-hidden">
                      <div className="bg-accent h-full rounded-full" style={{ width: `${(h.order / hariMax) * 100}%` }} />
                    </div>
                    <span className="text-xs text-ink-3 w-9 text-right">{h.order}</span>
                  </div>
                ))}
              </div>
              <div className="mt-3 pt-3 border-t border-border text-xs text-ink-3 space-y-1">
                <p>Produk terlaris dipakai di chat: <span className="text-ink">{(data.konteks.terlaris ?? []).join(', ') || '—'}</span></p>
                <p>Produk baru diperkenalkan: <span className="text-ink">{(data.konteks.produk_baru ?? []).join(', ') || '—'}</span></p>
                <p>Stok lama didorong: <span className="text-ink">{(data.konteks.stok_lama ?? []).join(', ') || '—'}</span></p>
                <p>
                  Flash sale besok:{' '}
                  <span className="text-ink">
                    {data.konteks.flash_besok
                      ? `${data.konteks.flash_besok.mulai} · ${data.konteks.flash_besok.n_produk} produk`
                      : 'belum terjadwal'}
                  </span>
                </p>
              </div>
            </div>
          </section>

          <section className="space-y-3">
            {lihatRencana.tampil.map((r, i) => (
              <KartuHari key={r.tanggal} item={r} urutan={i + 1} onSalin={salin} disalin={disalin} />
            ))}
            <MuatLagi sisa={lihatRencana.sisa} onClick={lihatRencana.lagi} />
          </section>

          <p className="text-xs text-ink-3">
            Ketujuh templat TikTok dipakai bergiliran, satu per hari. Judul maks {MAKS_JUDUL} karakter, isi maks {MAKS_ISI}.
          </p>
        </>
      )}
    </div>
  )
}

function KartuHari({
  item, urutan, onSalin, disalin,
}: {
  item: BroadcastPlanItem
  urutan: number
  onSalin: (teks: string, tanda: string) => void
  disalin: string | null
}) {
  const TombolSalin = ({ teks, tanda }: { teks: string; tanda: string }) => (
    <button
      onClick={() => onSalin(teks, tanda)}
      className="shrink-0 p-1.5 rounded-[6px] text-ink-3 hover:text-accent hover:bg-bg-3 transition-colors"
      title="Salin"
    >
      {disalin === tanda ? <Check size={14} className="text-success" /> : <Copy size={14} />}
    </button>
  )

  return (
    <div className="bg-bg-2 border border-border rounded-[12px] p-4">
      <div className="flex items-start justify-between gap-3 flex-wrap mb-3">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-full bg-accent/10 text-accent grid place-items-center text-sm font-medium shrink-0">
            {urutan}
          </div>
          <div>
            <div className="text-sm font-medium text-ink">
              {item.hari} · kirim <span className="text-accent">{item.jam_kirim}</span>
            </div>
            <div className="text-xs text-ink-3">
              {item.tanggal}, puncak transaksi {item.jam_puncak} ({item.order_hari_ini} order)
            </div>
          </div>
        </div>
        <div className="text-right">
          <div className="text-xs font-medium text-ink">{item.segmen}</div>
          <div className="text-[11px] text-ink-3">{item.template}</div>
        </div>
      </div>

      <div className="space-y-2">
        <Baris label="Judul" teks={item.judul} maks={MAKS_JUDUL} tombol={<TombolSalin teks={item.judul} tanda={`${item.tanggal}-j`} />} />
        <Baris label="Isi chat" teks={item.isi} maks={MAKS_ISI} tombol={<TombolSalin teks={item.isi} tanda={`${item.tanggal}-i`} />} />
      </div>

      <p className="text-[11px] text-ink-3 mt-2.5 italic">{item.catatan}</p>
    </div>
  )
}

function Baris({
  label, teks, maks, tombol,
}: { label: string; teks: string; maks: number; tombol: React.ReactNode }) {
  return (
    <div className="bg-bg-3 rounded-[8px] p-2.5">
      <div className="flex items-center justify-between gap-2 mb-1">
        <span className="text-[11px] font-medium text-ink-3">{label}</span>
        <div className="flex items-center gap-1">
          <span className="text-[11px] text-ink-3">{teks.length}/{maks}</span>
          {tombol}
        </div>
      </div>
      <p className="text-sm text-ink leading-relaxed whitespace-pre-wrap">{teks}</p>
    </div>
  )
}
