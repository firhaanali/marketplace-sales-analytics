import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { CalendarDays, ChevronLeft, ChevronRight } from 'lucide-react'

export type PintasanRentang = { label: string; dari: () => string; sampai: () => string }

const BULAN = ['Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember']
const HARI = ['Sen', 'Sel', 'Rab', 'Kam', 'Jum', 'Sab', 'Min']

const iso = (y: number, m: number, d: number) => `${y}-${String(m + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`
const tampil = (s: string) => {
  const [y, m, d] = s.split('-').map(Number)
  return `${d} ${BULAN[m - 1].slice(0, 3)} ${y}`
}

export default function RentangTanggal({ dari, sampai, onChange, pintasan }: {
  dari: string; sampai: string; onChange: (dari: string, sampai: string) => void
  pintasan: PintasanRentang[]
}) {
  const [buka, setBuka] = useState(false)
  const [awal, setAwal] = useState<string | null>(null)
  const [bln, setBln] = useState(() => { const [y, m] = sampai.split('-').map(Number); return { y, m: m - 1 } })
  const kotak = useRef<HTMLDivElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const [kanan, setKanan] = useState(false)

  // The trigger often sits at the right end of a filter row: open the panel leftwards when it would
  // run past the viewport edge instead of being cut off.
  useLayoutEffect(() => {
    if (!buka || !kotak.current || !panel.current) return
    setKanan(kotak.current.getBoundingClientRect().left + panel.current.offsetWidth > window.innerWidth - 16)
  }, [buka])

  useEffect(() => {
    if (!buka) return
    const tutup = (e: MouseEvent) => { if (!kotak.current?.contains(e.target as Node)) { setBuka(false); setAwal(null) } }
    document.addEventListener('mousedown', tutup)
    return () => document.removeEventListener('mousedown', tutup)
  }, [buka])

  const pilih = (t: string) => {
    if (!awal) { setAwal(t); return }
    const [a, b] = awal <= t ? [awal, t] : [t, awal]
    onChange(a, b); setAwal(null); setBuka(false)
  }
  const geser = (n: number) => setBln(({ y, m }) => { const d = new Date(y, m + n, 1); return { y: d.getFullYear(), m: d.getMonth() } })

  const hariPertama = (new Date(bln.y, bln.m, 1).getDay() + 6) % 7
  const jumlah = new Date(bln.y, bln.m + 1, 0).getDate()
  const sel = Array.from({ length: hariPertama + jumlah }, (_, i) => (i < hariPertama ? null : i - hariPertama + 1))
  const a = awal ?? dari
  const b = awal ? awal : sampai
  const [lo, hi] = a <= b ? [a, b] : [b, a]

  return (
    <div className="relative" ref={kotak}>
      <button
        onClick={() => setBuka((x) => !x)}
        className="flex items-center gap-2 rounded-[10px] border border-border-2 bg-bg px-3 py-2 text-sm text-ink hover:border-accent"
      >
        <CalendarDays size={15} className="text-ink-3" />
        <span className="tabular-nums">{dari === sampai ? tampil(dari) : `${tampil(dari)} – ${tampil(sampai)}`}</span>
      </button>
      {buka && (
        <div ref={panel} className={`absolute ${kanan ? 'right-0' : 'left-0'} top-full z-50 mt-2 flex max-w-[calc(100vw-2rem)] flex-col overflow-hidden rounded-xl border border-border bg-bg-2 shadow-xl sm:flex-row`}>
          <div className="flex flex-wrap gap-1 border-b border-border p-2 sm:w-36 sm:shrink-0 sm:flex-col sm:flex-nowrap sm:border-b-0 sm:border-r">
            {pintasan.map((p) => (
              <button
                key={p.label}
                onClick={() => { onChange(p.dari(), p.sampai()); setAwal(null); setBuka(false) }}
                className={`rounded-[8px] px-3 py-1.5 text-left text-sm ${
                  dari === p.dari() && sampai === p.sampai() ? 'bg-accent text-white' : 'text-ink-2 hover:bg-bg-3'
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>
          <div className="shrink-0 p-3">
            <div className="mb-2 flex items-center justify-between">
              <button onClick={() => geser(-1)} className="rounded-[8px] p-1.5 text-ink-2 hover:bg-bg-3" aria-label="Bulan sebelumnya"><ChevronLeft size={16} /></button>
              <div className="text-sm font-medium text-ink">{BULAN[bln.m]} {bln.y}</div>
              <button onClick={() => geser(1)} className="rounded-[8px] p-1.5 text-ink-2 hover:bg-bg-3" aria-label="Bulan berikutnya"><ChevronRight size={16} /></button>
            </div>
            <div className="grid grid-cols-[repeat(7,2.25rem)] gap-y-0.5 text-center text-xs">
              {HARI.map((h) => <div key={h} className="py-1 text-ink-3">{h}</div>)}
              {sel.map((d, i) => {
                if (!d) return <div key={i} />
                const t = iso(bln.y, bln.m, d)
                const ujung = t === lo || t === hi
                const tengah = t > lo && t < hi
                return (
                  <button
                    key={i}
                    onClick={() => pilih(t)}
                    className={`h-8 text-sm tabular-nums ${
                      ujung ? 'rounded-[8px] bg-accent text-white' : tengah ? 'bg-accent/15 text-ink' : 'rounded-[8px] text-ink-2 hover:bg-bg-3'
                    }`}
                  >
                    {d}
                  </button>
                )
              })}
            </div>
            <div className="mt-2 text-[11px] text-ink-3">{awal ? 'Pilih tanggal akhir' : 'Pilih tanggal awal, lalu tanggal akhir'}</div>
          </div>
        </div>
      )}
    </div>
  )
}
