import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getKemampuanApi, type FiturApi } from '@/api'
import { LABEL_MP, MARKETPLACES } from '@/config/marketplace'

const WARNA: Record<string, string> = {
  otomatis: 'bg-success-bg text-success border-success/30',
  aktif: 'bg-accent/10 text-accent border-accent/30',
  mati: 'bg-warning-bg text-warning border-warning/30',
  belum_diuji: 'bg-warning-bg text-warning border-warning/30',
  belum_dibangun: 'bg-bg-3 text-ink-2 border-border',
  baca: 'bg-bg-3 text-ink-2 border-border',
  tidak_ada: 'bg-danger-bg text-danger border-danger/30',
}
const URUT_STATUS = ['otomatis', 'aktif', 'mati', 'belum_diuji', 'belum_dibangun', 'baca', 'tidak_ada']

function Chip({ aktif, onClick, children }: { aktif: boolean; onClick: () => void; children: React.ReactNode }) {
  return <button onClick={onClick}
    className={`whitespace-nowrap rounded-full border px-3 py-1.5 text-sm ${aktif ? 'border-accent bg-accent text-white' : 'border-border bg-bg-2 text-ink-2'}`}>{children}</button>
}

function Status({ f }: { f: FiturApi }) {
  return <span className={`whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] ${WARNA[f.status]}`}>{f.status_label}</span>
}

export default function KemampuanApi() {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['kemampuan-api'], queryFn: () => getKemampuanApi().then(r => r.data), staleTime: 300_000,
  })
  const [mp, setMp] = useState('')
  const [status, setStatus] = useState('')
  const [cari, setCari] = useState('')

  const fitur = useMemo(() => (data?.fitur ?? []).filter(f =>
    (!mp || f.marketplace === mp) && (!status || f.status === status) &&
    (!cari || `${f.fitur} ${f.area} ${f.catatan ?? ''}`.toLowerCase().includes(cari.toLowerCase()))), [data, mp, status, cari])
  const perArea = useMemo(() => {
    const m = new Map<string, FiturApi[]>()
    fitur.forEach(f => m.set(f.area, [...(m.get(f.area) ?? []), f]))
    return [...m.entries()]
  }, [fitur])
  const hitung = (s: string) => (data?.fitur ?? []).filter(f => (!mp || f.marketplace === mp) && f.status === s).length
  const NYALA = ['otomatis', 'aktif']
  const ringkas = (m: string) => {
    const d = (data?.fitur ?? []).filter(f => !m || f.marketplace === m)
    return { total: d.length, nyala: d.filter(f => NYALA.includes(f.status)).length }
  }
  const r = ringkas(mp)

  return <div className="w-full space-y-5 px-4 py-6 sm:px-6 lg:px-8">
    <h1 className="text-2xl font-semibold text-ink">Kemampuan API</h1>
    {isError && <div className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">Tidak bisa dimuat.</div>}
    {isLoading && <p className="text-sm text-ink-3">Memuat…</p>}
    {data && <>
      <div className="grid grid-cols-3 gap-3">
        <div className="rounded-xl border border-border bg-bg-2 p-4"><div className="text-xs text-ink-3">Total fitur API</div>
          <div className="text-2xl font-semibold text-ink">{r.total}</div></div>
        <div className="rounded-xl border border-border bg-bg-2 p-4"><div className="text-xs text-ink-3">Nyala</div>
          <div className="text-2xl font-semibold text-success">{r.nyala}</div>
          <div className="text-[11px] text-ink-3">{hitung('otomatis')} otomatis · {hitung('aktif')} manual</div></div>
        <div className="rounded-xl border border-border bg-bg-2 p-4"><div className="text-xs text-ink-3">Belum nyala</div>
          <div className="text-2xl font-semibold text-ink-2">{r.total - r.nyala}</div>
          <div className="text-[11px] text-ink-3">{hitung('tidak_ada')} tidak ada API</div></div>
      </div>
      <div className="space-y-3">
        <div className="flex flex-wrap gap-2">
          <Chip aktif={!mp} onClick={() => setMp('')}>Semua · {ringkas('').nyala}/{ringkas('').total}</Chip>
          {MARKETPLACES.map(m => <Chip key={m.value} aktif={mp === m.value} onClick={() => setMp(m.value)}>
            {m.label} · {ringkas(m.value).nyala}/{ringkas(m.value).total}</Chip>)}
        </div>
        <div className="tabbar !gap-2 md:!flex-wrap">
          <Chip aktif={!status} onClick={() => setStatus('')}>Semua status</Chip>
          {URUT_STATUS.filter(s => hitung(s) > 0).map(s =>
            <Chip key={s} aktif={status === s} onClick={() => setStatus(s)}>{data.status_label[s]} ({hitung(s)})</Chip>)}
        </div>
        <input value={cari} onChange={e => setCari(e.target.value)} placeholder="Cari"
          className="w-full rounded-[10px] border border-border-2 bg-bg px-3 py-2 text-sm text-ink sm:max-w-md" />
      </div>

      {perArea.length === 0 && <p className="text-sm text-ink-3">Tidak ada fitur yang cocok.</p>}
      {perArea.map(([area, daftar]) => <section key={area} className="space-y-2">
        <h2 className="text-lg font-semibold text-ink">{area}</h2>
        <div className="overflow-hidden rounded-xl border border-border bg-bg-2">
          {daftar.map((f, i) => <div key={`${f.marketplace}-${f.fitur}`}
            className={`grid grid-cols-1 gap-1 px-4 py-3 text-sm md:grid-cols-[110px_1fr_150px] md:items-start md:gap-4 ${i ? 'border-t border-border' : ''}`}>
            <div className="text-xs font-medium text-ink-3 md:pt-0.5">{LABEL_MP[f.marketplace] ?? f.marketplace}</div>
            <div className="min-w-0">
              <div className="font-medium text-ink">{f.fitur}</div>
              {(f.catatan || f.dipakai || f.bukti || f.saklar) && <div className="mt-0.5 space-y-0.5 text-xs text-ink-3">
                {f.catatan && <div>{f.catatan}</div>}
                {f.dipakai && <div>Di aplikasi: {f.dipakai}</div>}
                {f.bukti && <div>Bukti: {f.bukti}</div>}
                {f.saklar && <div>Saklar: <code>{f.saklar}</code></div>}
              </div>}
            </div>
            <div className="md:text-right"><Status f={f} /></div>
          </div>)}
        </div>
      </section>)}

      <section className="space-y-2">
        <h2 className="text-lg font-semibold text-ink">Saklar otomasi di server</h2>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {Object.entries(data.saklar).map(([k, v]) => <div key={k} className="flex items-center justify-between rounded-xl border border-border bg-bg-2 px-4 py-2.5 text-sm">
            <code className="text-ink-2">{k}</code>
            <span className={`rounded-full border px-2 py-0.5 text-[11px] ${v ? WARNA.otomatis : WARNA.mati}`}>{v ? 'Nyala' : 'Mati'}</span>
          </div>)}
        </div>
      </section>
    </>}
  </div>
}
