import { useQuery } from '@tanstack/react-query'
import { getArusKas } from '@/api'
import { fmtNum, fmtRp } from '@/utils/formatters'

const tgl = (v?: string) => v ? new Date(`${v.slice(0, 10)}T00:00:00`).toLocaleDateString('id-ID', { day: 'numeric', month: 'short', year: 'numeric' }) : '—'
const persen = (v?: number) => v == null ? '—' : `${(v * 100).toLocaleString('id-ID', { maximumFractionDigits: 1 })}%`

export default function ArusKas() {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['arus-kas'], queryFn: () => getArusKas().then(r => r.data), staleTime: 60_000,
  })
  const minggu = data?.minggu ?? []
  const masuk = minggu.slice(0, 2).reduce((total, m) => total + (m.masuk ?? 0), 0)
  const keluar = minggu.reduce((total, m) => total + (m.keluar_rutin ?? 0), 0)
  const macet = Object.values(data?.macet_per_marketplace ?? {}).reduce((total, nilai) => total + nilai, 0)

  return <div className="w-full space-y-5 px-4 py-6 sm:px-6 lg:px-8">
    <div><h1 className="text-2xl font-semibold text-ink">Arus Kas</h1></div>
    {isError && <div className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">Arus kas tidak bisa dimuat.</div>}
    {isLoading && <p className="text-sm text-ink-3">Memuat…</p>}
    {data && <>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <div className="rounded-xl border border-border bg-bg-2 p-4"><div className="text-sm text-ink-3">Prakiraan masuk 2 minggu</div><div className="text-xl font-semibold text-ink">{fmtRp(masuk)}</div></div>
        <div className="rounded-xl border border-border bg-bg-2 p-4"><div className="text-sm text-ink-3">Pengeluaran rutin 4 minggu</div><div className="text-xl font-semibold text-ink">{fmtRp(keluar)}</div></div>
        <div className="rounded-xl border border-border bg-bg-2 p-4"><div className="text-sm text-ink-3">Macet</div><div className={`text-xl font-semibold ${macet > 0 ? 'text-warning' : 'text-ink'}`}>{fmtRp(macet)}</div><div className="text-xs text-ink-3">telat &gt;14 hari dari perkiraan cair, cek di Seller Center</div></div>
      </div>
      <div className="rounded-xl border border-border bg-bg-2">
        <div className="divide-y divide-border md:hidden">{minggu.map((m, i) => <div key={i} className="space-y-2 p-4 text-sm text-ink-2 [overflow-wrap:anywhere]">
          <div className="font-semibold text-ink">{tgl(m.mulai)} – {tgl(m.selesai)}</div>
          <div>Masuk: {fmtRp(m.masuk)}</div>
          <div>Keluar rutin: {fmtRp(m.keluar_rutin)}</div><div className={(m.arus_bersih ?? 0) < 0 ? 'text-danger' : ''}>Arus bersih: {fmtRp(m.arus_bersih)}</div>
        </div>)}</div>
        <div className="hidden overflow-x-auto md:block"><table className="w-full border-collapse text-left text-sm"><thead><tr>{['Minggu', 'Masuk', 'Keluar rutin', 'Arus bersih'].map(h => <th key={h} className="border-b border-border px-4 py-3 text-xs text-ink-3">{h}</th>)}</tr></thead><tbody>
          {minggu.map((m, i) => <tr key={i} className="border-b border-border align-top text-ink-2"><td className="px-4 py-3">{tgl(m.mulai)} – {tgl(m.selesai)}</td><td className="px-4 py-3">{fmtRp(m.masuk)}</td><td className="px-4 py-3">{fmtRp(m.keluar_rutin)}</td><td className={`px-4 py-3 ${(m.arus_bersih ?? 0) < 0 ? 'text-danger' : ''}`}>{fmtRp(m.arus_bersih)}</td></tr>)}
        </tbody></table></div>
      </div>
      {(data.pengeluaran_tanpa_tanggal ?? 0) > 0 && <p className="text-sm text-warning">{fmtRp(data.pengeluaran_tanpa_tanggal)} pengeluaran rutin belum bertanggal potong, tidak masuk per-minggu</p>}
      {Object.entries(data.data_lama_tanpa_cair ?? {}).map(([mp, d]) => <p key={`lama-${mp}`} className="text-sm text-ink-3">Tidak dihitung: {fmtNum(d.n)} pesanan {mp} lama ({d.bulan.map(b => b.slice(0, 7)).join(', ')}) tanpa data cair, {fmtRp(d.net_sales)}</p>)}
      {Object.entries(data.asumsi?.net_sales_tanpa_data ?? {}).map(([mp, nilai]) => <p key={mp} className="text-sm text-warning">Belum diprakirakan (data cair belum cukup): {mp} {fmtRp(nilai)}</p>)}
      <details className="rounded-xl border border-border bg-bg-2 p-4 text-sm text-ink-2"><summary className="cursor-pointer font-semibold text-ink">Asumsi</summary>
        <div className="mt-3 space-y-2 [overflow-wrap:anywhere]">{Object.entries(data.asumsi?.jeda_hari_dan_rasio ?? {}).map(([mp, a]) => <p key={mp}>{mp}: rasio cair {persen(a.rasio)} · jeda cair median {fmtNum(a.jeda_hari)} hari / p90 {fmtNum(a.p90)} hari · {fmtNum(a.n)} sampel{a.sampel_kecil ? ' (sampel kecil)' : ''}</p>)}
          {Object.entries(data.asumsi?.peluang_cair ?? {}).map(([key, nilai]) => <p key={key}>{key}: peluang cair {persen(nilai)}</p>)}</div>
      </details>
    </>}
    <p className="text-xs text-ink-3">Prakiraan, bukan saldo rekening. Pesanan COD bisa batal.</p>
  </div>
}
