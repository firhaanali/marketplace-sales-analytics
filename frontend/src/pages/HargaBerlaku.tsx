import { Fragment, useEffect, useMemo, useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { getHargaBerlaku, type HargaBerlakuItem, type KepastianHarga, type LapisanHarga } from '@/api'
import { fmtRp } from '@/utils/formatters'

const KEPASTIAN: Record<KepastianHarga, { label: string; cls: string; tip: string }> = {
  terkonfirmasi: { label: 'Terkonfirmasi', cls: 'text-success bg-success-bg',
    tip: 'Pesanan terbaru dibayar sesuai harga program ini' },
  perkiraan: { label: 'Perkiraan', cls: 'text-ink-3 bg-bg-3',
    tip: 'Dari jadwal program saja, belum ada pesanan 7 hari terakhir untuk mengujinya' },
  ada_lapisan_tersembunyi: { label: 'Ada lapisan tersembunyi', cls: 'text-danger bg-danger-bg',
    tip: 'Pembeli membayar jauh di bawah harga yang terbaca (Smart Growth, subsidi platform, atau program yang baru dimatikan)' },
  harga_belum_berlaku: { label: 'Harga belum berlaku', cls: 'text-warning bg-warning-bg',
    tip: 'Pembeli membayar lebih mahal dari harga program, program belum benar-benar diterapkan' },
  campur: { label: 'Campur', cls: 'text-warning bg-warning-bg',
    tip: 'Pesanan terbaru tidak konsisten dengan satu harga' },
}

const JENIS: Record<LapisanHarga['jenis'], { label: string; cls: string }> = {
  diskon_tetap: { label: 'Diskon Tetap', cls: 'text-accent' },
  diskon_smart: { label: 'Diskon SmartAuto', cls: 'text-ink-2' },
  flash: { label: 'Flash Sale', cls: 'text-warning' },
  flash_smart: { label: 'Flash SmartAuto', cls: 'text-ink-2' },
  voucher: { label: 'Voucher', cls: 'text-ink-3' },
  campaign: { label: 'Campaign', cls: 'text-ink-2' },
  campaign_smart: { label: 'Campaign TikTok', cls: 'text-ink-2' },
}

const STATUS_LABEL = { aktif: 'aktif', akan_datang: 'akan datang', berakhir: 'berakhir' } as const

const fmtJam = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString('id-ID', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—'

const rentang = (a: number | null, b: number | null) =>
  a == null ? '—' : a === b || b == null ? fmtRp(a) : `${fmtRp(a)} – ${fmtRp(b)}`

function nilaiLapisan(l: LapisanHarga): string {
  if (l.jenis === 'voucher') {
    const p = l.persen ? `${l.persen}%` : l.potongan ? `−${fmtRp(l.potongan)}` : '—'
    return l.min_belanja ? `${p} (min ${fmtRp(l.min_belanja)})` : p
  }
  return l.harga_min == null ? 'ikut program' : rentang(l.harga_min, l.harga_max)
}

function Lapisan({ p }: { p: HargaBerlakuItem }) {
  const grup = new Map<string, { l: LapisanHarga; n: number }>()
  for (const l of p.lapisan.filter(x => x.status !== 'berakhir')) {
    const k = [l.jenis, nilaiLapisan(l), l.status, l.berakhir, l.mulai].join('|')
    const g = grup.get(k)
    if (g) g.n += 1; else grup.set(k, { l, n: 1 })
  }
  const baris = [...grup.values()]
  if (!baris.length) return <span className="text-ink-3 text-xs">Tidak ada program aktif</span>
  return (
    <table className="text-xs">
      <thead>
        <tr className="text-left text-[11px] text-ink-3">
          <th className="py-1 pr-6 font-medium">Program</th>
          <th className="py-1 pr-6 font-medium">Nilai</th>
          <th className="py-1 pr-6 font-medium">Status</th>
          <th className="py-1 font-medium">Periode</th>
        </tr>
      </thead>
      <tbody>
        {baris.map(({ l, n }, i) => (
          <tr key={i} className="border-t border-border/60">
            <td className={`py-1 pr-6 font-medium ${JENIS[l.jenis].cls}`}>{JENIS[l.jenis].label}{n > 1 ? ` ×${n}` : ''}</td>
            <td className="py-1 pr-6 text-ink tabular-nums">{nilaiLapisan(l)}</td>
            <td className="py-1 pr-6 text-ink-3">{STATUS_LABEL[l.status]}</td>
            <td className="py-1 text-ink-3">{l.status === 'aktif' ? `s/d ${fmtJam(l.berakhir)}` : `mulai ${fmtJam(l.mulai)}`}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Harga({ p }: { p: HargaBerlakuItem }) {
  return (
    <div>
      <div className="text-ink font-medium">{rentang(p.harga_min, p.harga_max)}</div>
      {p.coret != null && p.harga_min != null && p.coret > p.harga_min && (
        <div className="text-[11px] text-ink-3 line-through">{fmtRp(p.coret)}</div>
      )}
    </div>
  )
}

function Diterapkan({ p }: { p: HargaBerlakuItem }) {
  if (!p.program) return <span className="text-xs text-ink-3">Harga dasar</span>
  const j = JENIS[p.program.jenis]
  return (
    <div>
      <span className={`text-xs font-medium ${j.cls}`}>{j.label}</span>
      {p.program.berakhir && <div className="text-[11px] text-ink-3">s/d {fmtJam(p.program.berakhir)}</div>}
    </div>
  )
}

function Bukti({ p }: { p: HargaBerlakuItem }) {
  const k = KEPASTIAN[p.kepastian]
  return (
    <div>
      <span title={k.tip} className={`inline-block px-2 py-0.5 rounded-[6px] text-[11px] font-medium ${k.cls}`}>{k.label}</span>
      <div className="text-[11px] text-ink-3 mt-1">
        {p.n_pesanan > 0
          ? <>pembeli bayar ±{fmtRp(p.median_dibayar ?? 0)} ({p.n_pesanan} pesanan)</>
          : 'belum ada pesanan 7 hari'}
      </div>
    </div>
  )
}

export default function HargaBerlaku() {
  const [cari, setCari] = useState('')
  const [filter, setFilter] = useState<'semua' | KepastianHarga>('semua')
  const [tampil, setTampil] = useState(15)
  const [terbuka, setTerbuka] = useState<Set<string>>(new Set())
  const bukaTutup = (k: string) =>
    setTerbuka(t => { const n = new Set(t); if (n.has(k)) n.delete(k); else n.add(k); return n })
  useEffect(() => { setTampil(15) }, [cari, filter])

  const { data, isFetching, isError, refetch } = useQuery({
    queryKey: ['harga-berlaku'],
    queryFn: () => getHargaBerlaku().then(r => r.data),
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  })

  const baris = useMemo(() => {
    const q = cari.toLowerCase().trim()
    return (data?.produk ?? []).filter(p =>
      (filter === 'semua' || p.kepastian === filter) && (!q || p.nama.toLowerCase().includes(q)))
  }, [data, cari, filter])

  const chip = (id: 'semua' | KepastianHarga, label: string, n: number) => (
    <button key={id} onClick={() => setFilter(id)}
      className={`px-3 py-1.5 text-xs font-medium rounded-[8px] transition-colors ${filter === id ? 'bg-accent text-ink' : 'bg-bg-3 text-ink-3 hover:text-ink-2'}`}>
      {label} <span className="opacity-70">{n}</span>
    </button>
  )

  if (isError) {
    return (
      <div className="p-4 md:p-6 lg:p-8 page-wide space-y-3 md:space-y-5">
        <div role="alert" className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">
          Harga berlaku tidak bisa dimuat.{' '}
          <button className="underline font-medium hover:text-danger/80" onClick={() => refetch()}>Coba lagi</button>
        </div>
      </div>
    )
  }

  return (
    <div className="p-4 md:p-6 lg:p-8 page-wide space-y-3 md:space-y-5">
      <header className="hidden md:block">
        <h1 className="text-2xl font-medium text-ink">Harga Berlaku TikTok</h1>
        <p className="text-sm text-ink-3 mt-1">
          Harga berlaku per produk, programnya, dan bukti dari pesanan 7 hari terakhir.
          {isFetching && <span className="ml-2 text-ink-3">memuat…</span>}
        </p>
      </header>

      <section className="bg-bg-2 border border-border rounded-[12px] p-4 space-y-3">
        <input value={cari} onChange={e => setCari(e.target.value)} placeholder="Cari"
          className="w-full sm:max-w-sm px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-base sm:text-sm text-ink focus:outline-none focus:border-accent" />
        <div className="tabbar !gap-2 sm:!flex-wrap">
          {chip('semua', 'Semua', data?.produk.length ?? 0)}
          {(Object.keys(KEPASTIAN) as KepastianHarga[]).map(k => chip(k, KEPASTIAN[k].label, data?.ringkas[k] ?? 0))}
        </div>
      </section>

      <div className="md:hidden space-y-2.5">
        {baris.slice(0, tampil).map(p => {
          const buka = terbuka.has(p.produk_id)
          return (
            <div key={p.produk_id} onClick={() => bukaTutup(p.produk_id)} className="bg-bg-2 border border-border rounded-[12px] p-3.5 space-y-2.5">
              <div className="flex items-start justify-between gap-2">
                <div className="text-sm font-medium text-ink">{p.nama}</div>
                <ChevronDown size={16} className={`mt-0.5 shrink-0 text-ink-3 transition-transform ${buka ? 'rotate-180' : ''}`} />
              </div>
              <div className="flex flex-wrap gap-x-8 gap-y-2">
                <Harga p={p} />
                <div>
                  <div className="text-[11px] text-ink-3 mb-0.5">Diterapkan</div>
                  <Diterapkan p={p} />
                </div>
              </div>
              {buka && (
                <>
                  <Bukti p={p} />
                  <Lapisan p={p} />
                </>
              )}
              {p.catatan.map((c, i) => <div key={i} className="text-[11px] text-warning">{c}</div>)}
            </div>
          )
        })}
        {baris.length > tampil && (
          <button onClick={() => setTampil(n => n + 15)}
            className="w-full rounded-[12px] border border-border bg-bg-2 py-3 text-sm text-ink-2">
            Muat lagi ({baris.length - tampil} tersisa)
          </button>
        )}
      </div>

      <div className="hidden md:block bg-bg-2 border border-border rounded-[12px] overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-[11px] text-ink-3 border-b border-border">
              <th className="px-4 py-3 font-medium">Produk</th>
              <th className="px-4 py-3 font-medium">Harga berlaku</th>
              <th className="px-4 py-3 font-medium">Program</th>
              <th className="px-4 py-3 font-medium">Pembayaran nyata</th>
              <th className="px-4 py-3 font-medium text-right">Stok</th>
            </tr>
          </thead>
          <tbody>
            {baris.map(p => {
              const buka = terbuka.has(p.produk_id)
              const ada = p.lapisan.some(l => l.status !== 'berakhir') || p.catatan.length > 0
              return (
                <Fragment key={p.produk_id}>
                  <tr onClick={() => ada && bukaTutup(p.produk_id)}
                    className={`border-b border-border align-top ${ada ? 'cursor-pointer hover:bg-bg-3/40' : ''} ${buka ? 'bg-bg-3/30' : ''}`}>
                    <td className="px-4 py-3 max-w-[320px]">
                      <div className="flex items-start gap-2">
                        <ChevronDown size={14} className={`mt-1 shrink-0 text-ink-3 transition-transform ${buka ? 'rotate-180' : ''} ${ada ? '' : 'opacity-0'}`} />
                        <div className="text-ink font-medium leading-snug">{p.nama}</div>
                      </div>
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap"><Harga p={p} /></td>
                    <td className="px-4 py-3 whitespace-nowrap"><Diterapkan p={p} /></td>
                    <td className="px-4 py-3"><Bukti p={p} /></td>
                    <td className={`px-4 py-3 text-right tabular-nums ${p.stok > 0 ? 'text-ink' : 'text-danger'}`}>{p.stok}</td>
                  </tr>
                  {buka && (
                    <tr className="border-b border-border bg-bg-3/30">
                      <td colSpan={5} className="px-4 py-3 pl-10 space-y-2">
                        <Lapisan p={p} />
                        {p.catatan.map((c, i) => <div key={i} className="text-[11px] text-warning">{c}</div>)}
                      </td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
          </tbody>
        </table>
        {!baris.length && <div className="p-6 text-sm text-ink-3">Tidak ada produk yang cocok.</div>}
      </div>

      {data && (
        <section className="text-xs text-ink-3 space-y-1">
          <div className="font-medium text-ink-2">Yang tidak terbaca</div>
          <ul className="list-disc pl-5 space-y-0.5">{data.batasan.map((b, i) => <li key={i}>{b}</li>)}</ul>
        </section>
      )}
    </div>
  )
}
