import { useState } from 'react'
import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { getWaktuRamai } from '@/api'
import { fmtNum, fmtRp } from '@/utils/formatters'

const MP = [{ k: 'tiktok', l: 'TikTok' }, { k: 'shopee', l: 'Shopee' }, { k: 'lazada', l: 'Lazada' }]
// Senin dulu; indeks data 0 = Minggu.
const URUT = [1, 2, 3, 4, 5, 6, 0]

function jendelaOrganik(perJam: number[], panjang = 7) {
  let terbaik = { mulai: 0, n: -1 }
  for (let m = 0; m <= 24 - panjang; m++) {
    const n = perJam.slice(m, m + panjang).reduce((a, b) => a + b, 0)
    if (n > terbaik.n) terbaik = { mulai: m, n }
  }
  return { mulai: terbaik.mulai, selesai: terbaik.mulai + panjang - 1 }
}

export default function WaktuRamai() {
  const [mp, setMp] = useState('tiktok')
  const [hari, setHari] = useState(60)
  const [organik, setOrganik] = useState(true)
  const { data, isLoading } = useQuery({
    queryKey: ['waktu-ramai', mp, hari],
    queryFn: () => getWaktuRamai(mp, hari),
    placeholderData: keepPreviousData, staleTime: 5 * 60_000,
  })
  const maksHari = Math.max(1, ...(data?.per_hari.map(h => h.pesanan) ?? [1]))
  const grid = data ? (organik ? data.grid_organik : data.grid) : []
  const maksSel = Math.max(1, ...(grid.flat().length ? grid.flat() : [1]))
  const jendela = data ? jendelaOrganik(data.per_jam_organik) : null
  const totalOrg = data ? data.per_jam_organik.reduce((a, b) => a + b, 0) : 0
  const peringkat = [...(data?.per_hari ?? [])].sort((a, b) => b.pesanan - a.pesanan).slice(0, 2).map(h => h.hari)

  return (
    <section className="space-y-3 rounded-xl border border-border bg-bg-2 p-3 sm:p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto text-base font-medium text-ink">Waktu ramai pembeli</h2>
        <div className="flex rounded-lg border border-border bg-bg-3 p-0.5 text-sm">
          {MP.map(m => (
            <button key={m.k} onClick={() => setMp(m.k)}
              className={`rounded-md px-3 py-1 ${mp === m.k ? 'bg-bg-2 text-ink' : 'text-ink-3 hover:text-ink'}`}>{m.l}</button>
          ))}
        </div>
        <select value={hari} onChange={e => setHari(Number(e.target.value))}
          className="rounded-lg border border-border bg-bg-3 px-2 py-1 text-base md:text-sm">
          {[30, 60, 90].map(h => <option key={h} value={h}>{h} hari</option>)}
        </select>
      </div>

      {isLoading && <p className="text-sm text-ink-3">Memuat…</p>}
      {data && data.total < 30 && <p className="text-sm text-warning">Baru {fmtNum(data.total)} pesanan, pola belum bisa diandalkan.</p>}

      {data && (
        <>
          <div className="space-y-1.5">
            {URUT.map(d => {
              const h = data.per_hari[d]
              const top = peringkat.includes(h.hari)
              return (
                <div key={h.hari} className="flex items-center gap-2 text-sm">
                  <div className={`w-16 shrink-0 ${top ? 'font-medium text-ink' : 'text-ink-2'}`}>{h.hari}</div>
                  <div className="h-5 flex-1 rounded bg-bg-3">
                    <div className={`h-5 rounded ${top ? 'bg-accent' : 'bg-accent/40'}`} style={{ width: `${(h.pesanan / maksHari) * 100}%` }} />
                  </div>
                  <div className="w-36 shrink-0 text-right tabular-nums text-ink-2">
                    {fmtNum(h.pesanan)} <span className="text-xs text-ink-3">(±{h.rata_rata}/hari · {fmtRp(h.omzet)})</span>
                  </div>
                </div>
              )
            })}
          </div>

          {jendela && data.total_cair >= 30 && (
            <div className="rounded-lg bg-bg-3 px-3 py-2 text-sm text-ink">
              Jam iklan terbaik (pembeli organik): <b>{String(jendela.mulai).padStart(2, '0')}.00–{String(jendela.selesai).padStart(2, '0')}.59</b>
              <span className="text-ink-3"> · organik {Math.round((totalOrg / data.total_cair) * 100)}% dari pesanan cair; di jam ramai affiliate, iklan sebagian besar membayari penjualan yang tetap terjadi</span>
            </div>
          )}
          <div className="flex rounded-lg border border-border bg-bg-3 p-0.5 text-xs w-fit">
            {[{ v: true, l: 'Organik (sudah cair)' }, { v: false, l: 'Semua pesanan' }].map(o => (
              <button key={o.l} onClick={() => setOrganik(o.v)}
                className={`rounded-md px-3 py-1 ${organik === o.v ? 'bg-bg-2 text-ink' : 'text-ink-3 hover:text-ink'}`}>{o.l}</button>
            ))}
          </div>
          <div className="overflow-x-auto">
            <table className="border-separate border-spacing-0.5 text-[10px] tabular-nums">
              <thead>
                <tr>
                  <th />
                  {Array.from({ length: 24 }, (_, j) => <th key={j} className="w-6 font-normal text-ink-3">{j}</th>)}
                </tr>
              </thead>
              <tbody>
                {URUT.map(d => (
                  <tr key={d}>
                    <td className="pr-2 text-xs text-ink-3">{data.hari[d].slice(0, 3)}</td>
                    {grid[d].map((n, j) => (
                      <td key={j} title={`${data.hari[d]} ${j}.00: ${n} pesanan`}
                        className="h-6 w-6 rounded-sm text-center text-ink"
                        style={{ background: n ? `rgb(var(--accent) / ${0.12 + 0.88 * (n / maksSel)})` : 'rgb(var(--bg-3))' }}>
                        {n || ''}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-ink-3">Jam WIB, saat pesanan dibayar. {fmtNum(data.total)} pesanan dalam {data.hari_data} hari, tanpa batal dan pesanan palsu. Organik = pesanan cair tanpa komisi affiliate.</p>
        </>
      )}
    </section>
  )
}
