import { Check as IkonCheck } from 'lucide-react'
import { useState, useCallback, useRef, useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { fmtRp } from '@/utils/formatters'
import { searchSKUWithHPP, getBiayaProduk, type SKUWithHPP, type BiayaMarketplace, type BiayaProduk } from '@/api'
import { LABEL_MP } from '@/config/marketplace'

type BarisBiaya = BiayaMarketplace & { aktif: boolean; nilai: number }

interface Potongan { kode: string; label: string; persen: number | null; rp: number; afiliasi: boolean }

interface Result {
  potongan: Potongan[]
  settlement: number; totalFee: number; profit: number
  margin: number; feeRate: number; settleRate: number
}

type MpKalk = 'tiktok' | 'shopee' | 'lazada'
const NAMA_MP = LABEL_MP as Record<MpKalk, string>
const AFFILIATE_SKENARIO = [0, 5, 10, 15, 20]

// Belum ada data rincian sama sekali: susunan komisi TikTok yang umum.
const CADANGAN_TIKTOK: BiayaMarketplace[] = [
  { kode: 'platform_commission_amount', label: 'Komisi platform', keterangan: null, jenis: 'persen', persen: 8, rp: 0, porsi: 1, afiliasi: false },
  { kode: 'dynamic_commission_amount', label: 'Komisi dinamis', keterangan: null, jenis: 'persen', persen: 5.5, rp: 0, porsi: 1, afiliasi: false },
  { kode: 'bonus_cashback_service_fee_amount', label: 'Biaya program Bonus Cashback', keterangan: null, jenis: 'persen', persen: 3.5, rp: 0, porsi: 1, afiliasi: false },
  { kode: 'vn_fix_infrastructure_fee', label: 'Biaya infrastruktur', keterangan: null, jenis: 'tetap', persen: 0, rp: 1250, porsi: 1, afiliasi: false },
]

function keBaris(d: BiayaProduk | undefined, mp: MpKalk): BarisBiaya[] {
  const sumber = d && d.biaya.length ? d.biaya : mp === 'tiktok' ? CADANGAN_TIKTOK : []
  const rows: BarisBiaya[] = sumber.map(b => ({ ...b, aktif: b.porsi >= 0.5, nilai: b.jenis === 'tetap' ? b.rp : b.persen }))
  if (!rows.some(r => r.afiliasi)) {
    rows.push({ kode: '_affiliate', label: 'Komisi affiliate', keterangan: null, jenis: 'persen',
                persen: 10, rp: 0, porsi: 0, afiliasi: true, aktif: false, nilai: 10 })
  }
  return rows
}

function calculate(harga: number, hpp: number, ongkir: number, rows: BarisBiaya[]): Result {
  const potongan: Potongan[] = rows.filter(r => r.aktif).map(r => ({
    kode: r.kode, label: r.label, afiliasi: r.afiliasi,
    persen: r.jenis === 'persen' ? r.nilai : null,
    rp: r.jenis === 'persen' ? harga * r.nilai / 100 : r.nilai,
  }))
  const totalFee   = potongan.reduce((s, p) => s + p.rp, 0) + ongkir
  const settlement = harga - totalFee
  const profit     = settlement - hpp
  return {
    potongan, settlement, totalFee, profit,
    margin:     harga > 0 ? profit / harga * 100 : 0,
    feeRate:    harga > 0 ? totalFee / harga * 100 : 0,
    settleRate: harga > 0 ? settlement / harga * 100 : 0,
  }
}

function calcMinPrice(hpp: number, ongkir: number, rows: BarisBiaya[], targetProfit: number): number | null {
  const aktif = rows.filter(r => r.aktif)
  const sr = 1 - aktif.filter(r => r.jenis === 'persen').reduce((s, r) => s + r.nilai, 0) / 100
  if (sr <= 0) return null
  const tetap = aktif.filter(r => r.jenis === 'tetap').reduce((s, r) => s + r.nilai, 0)
  return (targetProfit + hpp + tetap + ongkir) / sr
}

function denganAffiliate(rows: BarisBiaya[], aff: number): BarisBiaya[] {
  return rows.map(r => r.afiliasi ? { ...r, aktif: aff > 0, nilai: aff } : r)
}

const fmtPct = (v: number) => `${v % 1 === 0 ? v : v.toFixed(1)}%`

function Tip({ text }: { text: string }) {
  return (
    <span className="relative group inline-flex items-center ml-1 cursor-help align-middle">
      <span className="text-ink-3/50 text-xs hover:text-ink-3 transition-colors">ⓘ</span>
      <span className="absolute bottom-full left-0 mb-1.5 px-3 py-2 bg-ink text-bg text-xs rounded-lg
                       opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none z-[100]
                       w-60 leading-relaxed shadow-lg whitespace-normal">
        {text}
      </span>
    </span>
  )
}

function NumIn({ label, value, onChange, step = 1000, tip }: {
  label: string; value: number; onChange: (v: number) => void; step?: number; tip?: string
}) {
  return (
    <div>
      <div className="text-xs text-ink-3 mb-1 font-medium">
        {label}{tip && <Tip text={tip} />}
      </div>
      <div className="relative">
        <span className="absolute left-2.5 top-1/2 -translate-y-1/2 text-xs text-ink-3">Rp</span>
        <input type="number" step={step} value={value}
          onChange={e => onChange(parseFloat(e.target.value) || 0)}
          className="w-full pl-8 pr-2 py-2 text-base md:text-sm bg-bg-3 border border-border rounded-lg
                     text-ink text-right focus:outline-none focus:ring-2 focus:ring-accent/30 focus:border-accent transition-colors" />
      </div>
    </div>
  )
}

function BdRow({ label, value, type }: { label: string; value: number; type: 'plus' | 'minus' | 'total' }) {
  const color  = type === 'plus' ? 'text-success' : type === 'minus' ? 'text-danger' : 'text-ink'
  const prefix = type === 'plus' ? '+' : type === 'minus' ? '−' : ''
  return (
    <tr className={type === 'total' ? 'border-t border-border' : ''}>
      <td className={`py-1 text-sm ${type === 'total' ? 'font-medium text-ink' : 'text-ink-2'}`}>{label}</td>
      <td className={`py-1 text-sm text-right tabular-nums font-medium ${type === 'total' ? 'text-ink' : color}`}>
        {prefix}{fmtRp(Math.abs(value))}
      </td>
    </tr>
  )
}

function ProductSearch({ onSelect }: { onSelect: (item: SKUWithHPP | null) => void }) {
  const [q, setQ]           = useState('')
  const [results, setResults] = useState<SKUWithHPP[]>([])
  const [loading, setLoading] = useState(false)
  const [open, setOpen]     = useState(false)
  const [forbidden, setForbidden] = useState(false)
  const [selected, setSelected] = useState<SKUWithHPP | null>(null)
  const debRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const wrapRef = useRef<HTMLDivElement>(null)
  // Counter request ID untuk drop response lama yg tiba setelah request lebih baru
  // sudah fire — mencegah hasil pencarian "kembali" ke value lama.
  const reqIdRef = useRef(0)

  useEffect(() => {
    const h = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  }, [])

  const handleSearch = (val: string) => {
    setQ(val)
    if (selected) { setSelected(null); onSelect(null) }
    if (debRef.current) clearTimeout(debRef.current)
    if (!val.trim()) { setResults([]); setOpen(false); setForbidden(false); return }
    debRef.current = setTimeout(async () => {
      const myReqId = ++reqIdRef.current
      setLoading(true)
      try {
        const r = await searchSKUWithHPP(val)
        if (myReqId !== reqIdRef.current) return
        setForbidden(false)
        setResults(r.data.items); setOpen(true)
      }
      catch (err: unknown) {
        if (myReqId !== reqIdRef.current) return
        setResults([])
        const status = (err as { response?: { status?: number } })?.response?.status
        if (status === 403) {
          setForbidden(true)
          setOpen(true)
        }
      }
      finally {
        if (myReqId === reqIdRef.current) setLoading(false)
      }
    }, 300)
  }

  const pick = (item: SKUWithHPP) => {
    setSelected(item); setQ(item.nama_produk || item.seller_sku); setOpen(false); onSelect(item)
  }

  return (
    <div ref={wrapRef} className="relative">
      <div className="relative">
        <span className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3 text-sm pointer-events-none">⌕</span>
        <input type="text" value={q} onChange={e => handleSearch(e.target.value)}
          onFocus={() => results.length > 0 && setOpen(true)}
          placeholder="Cari"
          className="w-full pl-7 pr-2 py-2 text-base md:text-sm bg-bg-3 border border-border rounded-lg text-ink
                     focus:outline-none focus:ring-2 focus:ring-accent/30 focus:border-accent transition-colors" />
        {loading && <span className="absolute right-2.5 top-1/2 -translate-y-1/2 text-ink-3 text-xs">…</span>}
      </div>
      {open && results.length > 0 && (
        <div className="absolute z-50 w-full top-full mt-0.5 bg-bg-2 border border-border rounded-lg shadow-lg overflow-hidden max-h-48 overflow-y-auto">
          {results.map(item => (
            <button key={item.seller_sku} onClick={() => pick(item)}
              className="w-full px-3 py-2 text-left hover:bg-bg-3 transition-colors border-b border-border last:border-0">
              <div className="text-sm font-medium text-ink truncate">{item.nama_produk || item.seller_sku}</div>
              <div className="flex items-center gap-2">
                <span className="text-xs text-ink-3">{item.seller_sku}</span>
                {item.hpp != null
                  ? <span className="text-xs text-accent">HPP {fmtRp(item.hpp)}</span>
                  : <span className="text-xs text-warning">HPP kosong</span>}
              </div>
            </button>
          ))}
        </div>
      )}
      {open && !loading && results.length === 0 && q.trim() && (
        <div className="absolute z-50 w-full top-full mt-0.5 bg-bg-2 border border-border rounded-lg px-3 py-2 text-sm text-ink-3">
          {forbidden ? 'Perlu akses staff untuk mencari HPP' : 'Tidak ditemukan'}
        </div>
      )}
      {selected && (
        <div className="flex items-center gap-2 mt-1.5 px-2.5 py-1.5 bg-accent/8 border border-accent/20 rounded-lg text-xs text-accent">
          <IkonCheck size={14} strokeWidth={1.5} className="shrink-0" />
          <span className="font-medium truncate">{selected.nama_produk || selected.seller_sku}</span>
          <span className="ml-auto shrink-0 text-ink-3">{selected.hpp != null ? 'HPP terisi' : 'HPP kosong'}</span>
        </div>
      )}
    </div>
  )
}

export default function Kalkulator() {
  const [harga,  setHarga]  = useState(219900)
  const [hpp,    setHpp]    = useState(84000)
  const [ongkir, setOngkir] = useState(0)
  const [targetProfit, setTargetProfit] = useState(50000)
  const [mpKalk, setMpKalk] = useState<MpKalk>('tiktok')
  const [produk, setProduk] = useState<SKUWithHPP | null>(null)
  const [rows,   setRows]   = useState<BarisBiaya[]>(() => keBaris(undefined, 'tiktok'))
  const [bukaKomisi, setBukaKomisi] = useState(false)
  const hargaDiisiUntuk = useRef<string | null>(null)

  const { data: bp, isFetching } = useQuery({
    queryKey: ['biaya-produk', mpKalk, produk?.seller_sku ?? null],
    queryFn: () => getBiayaProduk(mpKalk, produk?.seller_sku).then(r => r.data),
    staleTime: 5 * 60 * 1000,
  })

  useEffect(() => {
    if (!bp) return
    setRows(keBaris(bp, mpKalk))
    // Harga khas produk diisi sekali per produk; setelah itu harga ketikan user yang dipakai.
    const kunci = `${mpKalk}:${produk?.seller_sku}`
    if (produk && bp.sumber === 'produk' && bp.harga_median && hargaDiisiUntuk.current !== kunci) {
      hargaDiisiUntuk.current = kunci
      setHarga(bp.harga_median)
    }
  }, [bp, mpKalk, produk])

  const ubahBaris = useCallback((kode: string, ubah: Partial<BarisBiaya>) =>
    setRows(rs => rs.map(r => r.kode === kode ? { ...r, ...ubah } : r)), [])

  const onProductSelect = useCallback((item: SKUWithHPP | null) => {
    setProduk(item)
    if (item?.hpp != null) setHpp(item.hpp)
  }, [])

  const r  = calculate(harga, hpp, ongkir, rows)
  const mp = calcMinPrice(hpp, ongkir, rows, targetProfit)

  const dataLabel = !bp ? '' : {
    produk: `${bp.produk} · ${bp.pesanan} pesanan · ${bp.hari} hari`,
    toko: `${produk ? 'Produk < 10 pesanan → ' : ''}rata-rata toko · ${bp.pesanan} pesanan · ${bp.hari} hari`,
    ringkas: `rata-rata toko · ${bp.baris} pesanan · ${bp.hari} hari`,
    kosong: 'belum ada pesanan cair',
  }[bp.sumber]

  const feeAff      = r.potongan.filter(p => p.afiliasi).reduce((s, p) => s + p.rp, 0)
  const feePlatform = r.totalFee - feeAff - ongkir
  const profitCls = r.profit > 0 ? 'text-success' : r.profit < 0 ? 'text-danger' : 'text-ink'
  const profitBg  = r.profit > 0 ? 'bg-success-bg border-success/20' : r.profit < 0 ? 'bg-danger-bg border-danger/20' : 'bg-bg-3 border-border'

  return (
    <div className="flex flex-col px-4 md:px-5 pt-4 pb-6 md:pb-3 gap-3 md:h-screen">

      <div className="flex flex-wrap items-baseline gap-x-3 shrink-0">
        <h1 className="font-display text-2xl text-ink">Kalkulator Harga</h1>
        <select
          value={mpKalk}
          onChange={e => setMpKalk(e.target.value as MpKalk)}
          className="rounded-lg border border-border-2 bg-bg px-2 py-1 text-sm text-ink"
          aria-label="Marketplace"
        >
          {(Object.keys(NAMA_MP) as MpKalk[]).map(m => <option key={m} value={m}>{NAMA_MP[m]}</option>)}
        </select>
        <span className="text-sm text-ink-3">{isFetching ? 'memuat…' : dataLabel}</span>
      </div>

      <div className="flex-1 min-h-0 grid gap-3 grid-cols-1 md:grid-cols-[2fr_3fr]">

        <div className="contents md:flex md:flex-col md:gap-2.5 md:min-h-0">

          <div className="bg-bg-2 border border-border rounded-xl shrink-0 order-1 md:order-none">
            <div className="px-4 py-2 border-b border-border">
              <span className="text-xs font-medium text-ink">Produk</span>
            </div>
            <div className="p-3 space-y-2.5">
              <ProductSearch onSelect={onProductSelect} />
              <div className="grid grid-cols-2 md:grid-cols-3 gap-2 pt-2 border-t border-border">
                <NumIn label="Harga jual" value={harga} onChange={setHarga} step={1000}
                  tip="Harga setelah diskon dari Anda, dasar potongan marketplace" />
                <NumIn label="HPP / unit"  value={hpp}   onChange={setHpp}   step={1000} />
                <div className="col-span-2 md:col-span-1">
                  <NumIn label="Ongkir seller" value={ongkir} onChange={setOngkir} step={500} />
                </div>
              </div>
            </div>
          </div>

          <div className="bg-bg-2 border border-border rounded-xl flex flex-col md:flex-1 min-h-0 order-4 md:order-none">
            <div onClick={() => setBukaKomisi(x => !x)}
              className={`px-4 py-2.5 md:py-2 shrink-0 flex items-center justify-between cursor-pointer md:cursor-default ${bukaKomisi ? 'border-b border-border' : ''} md:border-b md:border-border`}>
              <div className="flex items-center gap-2">
                <span className="text-xs font-medium text-ink">Biaya {NAMA_MP[mpKalk]}</span>
                <span className="text-ink-3 md:hidden">{bukaKomisi ? '▴' : '▾ atur'}</span>
              </div>
              <button onClick={e => { e.stopPropagation(); setRows(keBaris(bp, mpKalk)) }}
                className="px-2 py-1 text-[11px] rounded-md border border-border text-ink-2 hover:bg-bg-3 transition-colors">
                Reset
              </button>
            </div>
            <div className={`${bukaKomisi ? 'block' : 'hidden'} md:block flex-1 overflow-y-auto divide-y divide-border/60`}>
              {rows.map(b => (
                <label key={b.kode} className="flex items-center gap-2.5 px-3 py-2 cursor-pointer">
                  <input type="checkbox" checked={b.aktif} onChange={e => ubahBaris(b.kode, { aktif: e.target.checked })}
                    className="accent-accent w-4 h-4 shrink-0" />
                  <div className="min-w-0 flex-1">
                    <div className={`text-sm truncate ${b.aktif ? 'text-ink' : 'text-ink-3'}`}>
                      {b.label}{b.keterangan && <Tip text={b.keterangan} />}
                    </div>
                    {b.porsi > 0 && b.porsi < 0.995 && (
                      <div className="text-[11px] text-ink-3">{Math.round(b.porsi * 100)}% pesanan</div>
                    )}
                  </div>
                  <div className="relative w-28 shrink-0">
                    {b.jenis === 'tetap' && <span className="absolute left-2 top-1/2 -translate-y-1/2 text-xs text-ink-3">Rp</span>}
                    <input type="number" step={b.jenis === 'tetap' ? 250 : 0.1} value={b.nilai}
                      onChange={e => ubahBaris(b.kode, { nilai: parseFloat(e.target.value) || 0 })}
                      className={`w-full ${b.jenis === 'tetap' ? 'pl-7 pr-2' : 'pl-2 pr-6'} py-1.5 text-base md:text-sm bg-bg-3 border border-border rounded-lg text-ink text-right tabular-nums
                                 focus:outline-none focus:ring-2 focus:ring-accent/30 focus:border-accent`} />
                    {b.jenis === 'persen' && <span className="absolute right-2 top-1/2 -translate-y-1/2 text-xs text-ink-3">%</span>}
                  </div>
                </label>
              ))}
            </div>
          </div>
        </div>

        <div className="contents md:flex md:flex-col md:gap-2.5 md:min-h-0">

          <div className="grid grid-cols-2 md:grid-cols-3 gap-2.5 shrink-0 order-2 md:order-none">
            <div className="rounded-xl border px-4 py-3 bg-accent/8 border-accent/20">
              <div className="text-xs font-medium text-ink-3 mb-1">Uang cair</div>
              <div className="text-xl font-medium text-accent tabular-nums">{fmtRp(r.settlement)}</div>
              <div className="text-xs text-ink-3">{r.settleRate.toFixed(1)}% dari harga jual</div>
            </div>
            <div className="rounded-xl border px-4 py-3 bg-bg-3 border-border">
              <div className="text-xs font-medium text-ink-3 mb-1">Total biaya</div>
              <div className="text-xl font-medium text-ink tabular-nums">{fmtRp(r.totalFee)}</div>
              <div className="text-xs text-ink-3">{r.feeRate.toFixed(1)}% dari harga jual</div>
            </div>
            <div className={`rounded-xl border px-4 py-3 col-span-2 md:col-span-1 order-first md:order-none ${profitBg}`}>
              <div className="text-xs font-medium text-ink-3 mb-1">Laba bersih</div>
              <div className={`text-xl font-medium tabular-nums ${profitCls}`}>{fmtRp(r.profit)}</div>
              <div className="text-xs text-ink-3">Margin {r.margin.toFixed(1)}%</div>
            </div>
          </div>

          <div className="bg-bg-2 border border-border rounded-xl px-4 py-2.5 shrink-0 order-3 md:order-none">
            <div className="text-xs font-medium text-ink-3 mb-2">Komposisi harga jual</div>
            <div className="flex rounded overflow-hidden mb-2" style={{ height: '16px' }}>
              {harga > 0 && [
                { v: hpp,              l: 'HPP',       c: 'bg-ink-3/30' },
                { v: r.profit,         l: 'Laba',      c: 'bg-success/60' },
                { v: feePlatform,      l: 'Biaya marketplace', c: 'bg-accent/55' },
                { v: feeAff,           l: 'Affiliate', c: 'bg-warning/55' },
                { v: ongkir,           l: 'Ongkir',    c: 'bg-ink-3/20' },
              ].filter(x => x.v > 0).map(x => (
                <div key={x.l} style={{ width: `${(x.v / harga * 100).toFixed(1)}%` }}
                  className={x.c} title={`${x.l} ${(x.v / harga * 100).toFixed(1)}%`} />
              ))}
            </div>
            <div className="flex flex-wrap gap-x-4 gap-y-0.5 text-xs text-ink-3">
              <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-sm bg-ink-3/30 inline-block" />HPP {harga > 0 ? (hpp / harga * 100).toFixed(1) : '—'}%</span>
              <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-sm bg-success/60 inline-block" />Laba {harga > 0 ? Math.max(0, r.profit / harga * 100).toFixed(1) : '—'}%</span>
              <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-sm bg-accent/55 inline-block" />Biaya marketplace {harga > 0 ? (feePlatform / harga * 100).toFixed(1) : '—'}%</span>
              {feeAff > 0 && <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-sm bg-warning/55 inline-block" />Affiliate {(feeAff / harga * 100).toFixed(1)}%</span>}
            </div>
          </div>

          <div className="md:flex-1 min-h-0 grid gap-2.5 grid-cols-1 md:grid-cols-[1fr_1.4fr] order-6 md:order-none">

            <div className="bg-bg-2 border border-border rounded-xl flex flex-col min-h-0 overflow-hidden">
              <div className="px-4 py-2 border-b border-border shrink-0">
                <span className="text-xs font-medium text-ink">Rincian</span>
              </div>
              <div className="flex-1 overflow-y-auto px-4 py-2.5">
                <table className="w-full">
                  <tbody>
                    <BdRow label="Harga jual" value={harga} type="plus" />
                    {r.potongan.map(p => (
                      <BdRow key={p.kode} label={p.persen != null ? `${p.label} (${fmtPct(p.persen)})` : p.label}
                        value={p.rp} type={p.rp >= 0 ? 'minus' : 'plus'} />
                    ))}
                    {ongkir > 0 && <BdRow label="Ongkir seller" value={ongkir} type="minus" />}
                    <BdRow label="Uang cair" value={r.settlement} type="total" />
                    <BdRow label="HPP" value={hpp} type="minus" />
                    <tr className="border-t-2 border-border">
                      <td className="py-1.5 text-sm font-medium text-ink">Laba bersih</td>
                      <td className={`py-1.5 text-sm text-right tabular-nums font-medium ${r.profit >= 0 ? 'text-success' : 'text-danger'}`}>
                        {r.profit >= 0 ? '+' : '−'}{fmtRp(Math.abs(r.profit))}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>

            <div className="bg-bg-2 border border-border rounded-xl flex flex-col min-h-0 overflow-hidden order-first md:order-none">
              <div className="px-4 py-2 border-b border-border shrink-0">
                <span className="text-xs font-medium text-ink">Hitung mundur, target laba</span>
              </div>
              <div className="flex-1 overflow-y-auto px-4 py-2.5 space-y-2.5">
                <NumIn label="Target laba bersih / unit" value={targetProfit} onChange={setTargetProfit} step={5000} />

                {mp !== null ? (
                  <div className="flex items-center justify-between px-3 py-2.5 bg-bg-3 rounded-lg">
                    <div className="min-w-0">
                      <div className="text-xs text-ink-3">Harga jual minimal</div>
                      <div className="text-lg font-medium text-ink tabular-nums">{fmtRp(mp)}</div>
                    </div>
                    <button onClick={() => setHarga(Math.ceil(mp / 100) * 100)}
                      className="shrink-0 px-3 py-2 text-xs border border-border rounded-lg text-ink-2 hover:bg-bg-2 hover:text-ink transition-colors">
                      Terapkan →
                    </button>
                  </div>
                ) : (
                  <div className="px-3 py-2.5 bg-danger-bg rounded-lg text-sm text-danger">Biaya melebihi 100%</div>
                )}

                <table className="w-full text-sm border-collapse">
                  <thead>
                    <tr className="border-b border-border">
                      <th className="py-1.5 text-left text-xs font-medium text-ink-3">Affiliate</th>
                      <th className="py-1.5 text-right text-xs font-medium text-ink-3">Laba di harga ini</th>
                      <th className="py-1.5 text-right text-xs font-medium text-ink-3">Harga min</th>
                    </tr>
                  </thead>
                  <tbody>
                    {AFFILIATE_SKENARIO.map(aff => {
                      const rs = denganAffiliate(rows, aff)
                      const laba = calculate(harga, hpp, ongkir, rs).profit
                      const mp2 = calcMinPrice(hpp, ongkir, rs, targetProfit)
                      const affAktif = rows.find(x => x.afiliasi)
                      const active = affAktif ? (affAktif.aktif ? affAktif.nilai : 0) === aff : aff === 0
                      return (
                        <tr key={aff} className={`border-b border-border/50 ${active ? 'bg-accent/5' : ''}`}>
                          <td className={`py-1.5 font-medium ${active ? 'text-accent' : 'text-ink'}`}>{aff === 0 ? 'Tanpa' : `${aff}%`}</td>
                          <td className={`py-1.5 text-right tabular-nums ${laba >= 0 ? 'text-ink' : 'text-danger'}`}>{fmtRp(laba)}</td>
                          <td className="py-1.5 text-right tabular-nums font-medium text-ink">{mp2 !== null ? fmtRp(mp2) : '—'}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>

          </div>
        </div>
      </div>
    </div>
  )
}
