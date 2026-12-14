import { useState } from 'react'
import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { getAdsCalendar, type AdsCalendarDay, type AdsCalendarBlock } from '@/api'
import { fmtRp } from '@/utils/formatters'
import { CalendarDays, ChevronLeft, ChevronRight, Megaphone, Clock } from 'lucide-react'

const HARI = ['Sen', 'Sel', 'Rab', 'Kam', 'Jum', 'Sab', 'Min']
const NAMA_BULAN = ['Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
  'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember']

const WARNA_EVENT: Record<string, string> = {
  harbolnas: 'bg-accent/15 text-accent',
  lebaran: 'bg-accent/15 text-accent',
  libur: 'bg-danger-bg text-danger',
  payday: 'bg-bg-3 text-ink-3',
}

function geser(bulan: string, delta: number): string {
  const [th, bl] = bulan.split('-').map(Number)
  const d = new Date(th, bl - 1 + delta, 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

export default function KalenderIklan() {
  const hariIni = new Date()
  const [bulan, setBulan] = useState(
    `${hariIni.getFullYear()}-${String(hariIni.getMonth() + 1).padStart(2, '0')}`)
  const [budget, setBudget] = useState(1_500_000)
  const [hariAktif, setHariAktif] = useState(8)
  const [mp, setMp] = useState<'tiktok' | 'shopee' | 'lazada'>('tiktok')

  const { data, isLoading } = useQuery({
    queryKey: ['ads-calendar', bulan, budget, hariAktif, mp],
    queryFn: () => getAdsCalendar({ bulan, budget_bulanan: budget, hari_aktif: hariAktif, marketplace: mp })
      .then(r => r.data),
    placeholderData: keepPreviousData,
    staleTime: 5 * 60_000,
  })

  const [th, bl] = bulan.split('-').map(Number)
  // Backend bisa tertinggal dari frontend (deploy terpisah) — jangan sampai
  // satu field yang belum dikirim mematikan seluruh halaman.
  const blok = data?.blok ?? []
  // Kolom kosong sebelum tanggal 1 supaya kolom hari sejajar (Senin = kolom 1).
  const kosong = data?.hari.length ? (data.hari[0].dow + 6) % 7 : 0
  const inp = 'px-2.5 py-1.5 bg-bg-3 border border-border rounded-[8px] text-sm text-ink focus:outline-none focus:border-accent'

  return (
    <div className="p-6 lg:p-8 page-wide space-y-5">
      <header className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h1 className="text-2xl font-medium text-ink flex items-center gap-2">
            <CalendarDays size={22} className="text-accent" /> Kalender Iklan
          </h1>
          <p className="hidden sm:block text-sm text-ink-3 mt-1">Tanggal dipilih dari pola penjualan nyata per marketplace, ditambah bobot event.</p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <div className="flex rounded-[8px] overflow-hidden border border-border">
            {(['tiktok', 'shopee', 'lazada'] as const).map(m => (
              <button key={m} onClick={() => setMp(m)}
                className={`px-3 py-1.5 text-sm capitalize transition-colors
                  ${mp === m ? 'bg-accent text-white' : 'bg-bg-3 text-ink-3 hover:text-ink'}`}>
                {m}
              </button>
            ))}
          </div>
          <label className="text-xs text-ink-3">Budget/bln</label>
          <input type="number" step={100_000} value={budget}
            onChange={e => setBudget(Number(e.target.value))} className={`${inp} w-32`} />
          <label className="text-xs text-ink-3">Hari aktif</label>
          <input type="number" min={1} max={31} value={hariAktif}
            onChange={e => setHariAktif(Number(e.target.value))} className={`${inp} w-16`} />
        </div>
      </header>

      {data?.data_tipis && (
        <p className="text-xs text-warning bg-warning-bg border border-warning/30 rounded-[10px] px-3 py-2">
          Data {mp} masih tipis (±1 order/hari); anggap petunjuk awal.
        </p>
      )}

      {data?.besok_iklan && (
        <div className="bg-accent/10 border border-accent/30 rounded-[12px] p-4 flex items-start gap-3">
          <Megaphone size={20} className="text-accent shrink-0 mt-0.5" />
          <div>
            <p className="text-sm font-medium text-ink">Besok hari beriklan, {data.besok}</p>
            <p className="text-sm text-ink-2 mt-0.5">
              Nyalakan jam <strong>{data.jam.mulai}–{data.jam.selesai}</strong> dengan anggaran{' '}
              <strong>{fmtRp(data.budget_per_hari)}</strong>. Matikan lagi setelah jam berakhir
              supaya anggaran tidak bocor.
            </p>
          </div>
        </div>
      )}

      {isLoading && <p className="text-sm text-ink-3">Memuat…</p>}

      {data && (
        <>
          <section className="bg-bg-2 border border-border rounded-[12px] overflow-hidden">
            <div className="flex items-center justify-between px-4 py-3 border-b border-border">
              <button onClick={() => setBulan(geser(bulan, -1))}
                className="p-1.5 rounded-[6px] text-ink-3 hover:text-ink hover:bg-bg-3">
                <ChevronLeft size={18} />
              </button>
              <h2 className="text-sm font-medium text-ink">{NAMA_BULAN[bl - 1]} {th}</h2>
              <button onClick={() => setBulan(geser(bulan, 1))}
                className="p-1.5 rounded-[6px] text-ink-3 hover:text-ink hover:bg-bg-3">
                <ChevronRight size={18} />
              </button>
            </div>

            <div className="grid grid-cols-7 border-b border-border">
              {HARI.map(h => (
                <div key={h} className="px-2 py-2 text-[11px] font-medium text-ink-3 text-center">
                  {h}
                </div>
              ))}
            </div>

            <div className="grid grid-cols-7">
              {Array.from({ length: kosong }).map((_, i) => (
                <div key={`k${i}`} className="min-h-[92px] border-r border-b border-border/50" />
              ))}
              {data.hari.map(h => <Sel key={h.tanggal} h={h} budget={data.budget_per_hari} />)}
            </div>
          </section>

          <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="bg-bg-2 border border-border rounded-[12px] p-4">
              <h3 className="text-sm font-medium text-ink flex items-center gap-1.5 mb-2">
                <Clock size={15} className="text-accent" /> Jam nyala: {data.jam.mulai}–{data.jam.selesai}
              </h3>
              <p className="text-xs text-ink-3 mb-3">{data.jam.alasan}</p>
              <div className="space-y-1">
                {data.per_jam.filter(j => j.aff + j.organik >= 4).map(j => {
                  const tot = j.aff + j.organik
                  const dalam = j.jam >= Number(data.jam.mulai.slice(0, 2))
                    && j.jam <= Number(data.jam.selesai.slice(0, 2))
                  return (
                    <div key={j.jam} className="flex items-center gap-2">
                      <span className={`text-[11px] w-11 ${dalam ? 'text-accent font-medium' : 'text-ink-3'}`}>
                        {String(j.jam).padStart(2, '0')}:00
                      </span>
                      <div className="flex-1 flex h-3 rounded-full overflow-hidden bg-bg-3">
                        <div className="bg-ink-3/40" style={{ width: `${j.aff / tot * 100}%` }} />
                        <div className="bg-accent" style={{ width: `${j.organik / tot * 100}%` }} />
                      </div>
                      <span className="text-[11px] text-ink-3 w-9 text-right">
                        {Math.round(j.organik / tot * 100)}%
                      </span>
                    </div>
                  )
                })}
              </div>
              <p className="text-[11px] text-ink-3 mt-3">
                <span className="inline-block w-2.5 h-2.5 rounded-sm bg-ink-3/40 align-middle" /> affiliate ·{' '}
                <span className="inline-block w-2.5 h-2.5 rounded-sm bg-accent align-middle" /> organik (angka = % organik)
              </p>
            </div>

            <div className="bg-bg-2 border border-border rounded-[12px] p-4 text-sm space-y-2">
              <h3 className="text-sm font-medium text-ink mb-1">
                {blok.length} kali nyala-mati
              </h3>
              <p className="text-xs text-ink-3 -mt-1 mb-2">
                Tanggal yang berdempetan digabung, {data.hari.filter(h => h.iklan).length} hari
                beriklan cukup {blok.length} kali disentuh.
              </p>
              <div className="space-y-1.5">
                {blok.map((b, i) => <Blok key={b.dari} b={b} no={i + 1} />)}
              </div>
              <div className="pt-2 border-t border-border mt-2 space-y-2">
                <Baris k="Total sebulan" v={fmtRp(data.budget_bulanan)} />
                <Baris k="Dasar data" v={`${data.hari_data} hari terakhir`} />
              </div>
              <p className="text-xs text-ink-3 pt-2 border-t border-border">
                Pakai <strong>satu campaign</strong> yang di-pause lalu di-resume, jangan buat
                baru tiap blok. Campaign baru mengulang fase belajar, dan dengan anggaran
                sependek ini ia tidak akan pernah sampai fase efisien.
              </p>
            </div>
          </section>
        </>
      )}
    </div>
  )
}

function Blok({ b, no }: { b: AdsCalendarBlock; no: number }) {
  const sama = b.dari === b.sampai
  const tgl = (s: string) => Number(s.slice(-2))
  return (
    <div className="flex items-center gap-2.5 bg-bg-3 rounded-[8px] px-2.5 py-1.5">
      <span className="w-5 h-5 rounded-full bg-accent/15 text-accent grid place-items-center text-[11px] font-medium shrink-0">
        {no}
      </span>
      <span className="text-sm text-ink flex-1">
        {sama ? `Tgl ${tgl(b.dari)}` : `Tgl ${tgl(b.dari)}–${tgl(b.sampai)}`}
        <span className="text-ink-3 text-xs"> · {b.hari} hari</span>
      </span>
      <span className="text-xs font-medium text-ink-2">{fmtRp(b.budget)}</span>
    </div>
  )
}

function Baris({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex justify-between gap-3">
      <span className="text-ink-3">{k}</span><span className="text-ink font-medium">{v}</span>
    </div>
  )
}

function Sel({ h, budget }: { h: AdsCalendarDay; budget: number }) {
  const ev = h.events[0]
  return (
    <div className={`min-h-[92px] p-1.5 border-r border-b border-border/50 flex flex-col gap-1
      ${h.iklan ? 'bg-accent/10' : ''} ${h.lampau ? 'opacity-45' : ''}`}>
      <div className="flex items-start justify-between">
        <span className={`text-xs font-medium ${h.iklan ? 'text-accent' : 'text-ink-2'}`}>
          {h.hari_ke}
        </span>
        {h.iklan && <Megaphone size={12} className="text-accent shrink-0" />}
      </div>

      {ev && (
        <span className={`text-[11px] px-1 py-0.5 rounded leading-tight ${WARNA_EVENT[ev.jenis] ?? 'bg-bg-3 text-ink-3'}`}>
          {ev.label}
        </span>
      )}

      {h.order_hari > 0 && (
        <span className="text-[11px] text-ink-3 mt-auto">{h.order_hari} ord/hr</span>
      )}
      {h.iklan && (
        <span className="text-[11px] font-medium text-accent">{fmtRp(budget)}</span>
      )}
    </div>
  )
}
