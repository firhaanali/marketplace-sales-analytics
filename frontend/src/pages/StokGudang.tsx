import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useBatasHP } from '@/hooks/useBatasHP'
import MuatLagi from '@/components/MuatLagi'
import AlurStok from '@/components/AlurStok'
import { useMutation, useQuery, useQueryClient, keepPreviousData } from '@tanstack/react-query'
import {
  AlertTriangle, ChevronDown, ChevronLeft, ChevronRight, Info, PackageCheck, Send, Undo2,
  Search, Warehouse, X,
} from 'lucide-react'

import {
  catatMutasiGudang, getKesiapanGudang, getLogKirim, getPratinjauKirim, getReturGudang, getRincianGudang,
  getStokAwalGudang, getStokGudang, kirimStok, terapkanStokAwalGudang, terimaReturGudang,
  type HasilKirim, type JenisMutasi, type PerubahanKirim, type PratinjauKirimResp,
  type ProdukGudang, type ReturGudang, type SaringanGudang, type SkuGudang,
} from '@/api'
import { useToast } from '@/components/ui'
import { useAuthStore } from '@/store/authStore'
import { fmtNum } from '@/utils/formatters'
import { urlFotoSku } from '@/api'
import { LABEL_MP } from '@/config/marketplace'
import Lapisan from '@/components/ui/Lapisan'

const SARINGAN: { key: SaringanGudang; label: string }[] = [
  { key: 'semua',          label: 'Semua' },
  { key: 'belum_dihitung', label: 'Belum dihitung' },
  { key: 'beda_kanal',     label: 'Beda dengan kanal' },
  { key: 'beda_tiktok',    label: 'Beda dari TikTok' },
  { key: 'minus',          label: 'Minus' },
]

const MODE: { key: JenisMutasi; label: string; kolom: string; simpan: string }[] = [
  { key: 'opname', label: 'Hitung fisik',  kolom: 'Hitung fisik', simpan: 'hitungan fisik' },
  { key: 'masuk',  label: 'Barang masuk',  kolom: 'Masuk (+)',    simpan: 'barang masuk' },
  { key: 'keluar', label: 'Barang keluar', kolom: 'Keluar (−)',   simpan: 'barang keluar' },
]

const LABEL_JENIS: Record<string, string> = {
  opname: 'Hitung fisik', masuk: 'Barang masuk', keluar: 'Barang keluar', retur_masuk: 'Retur diterima',
}

function pesanGalat(e: unknown, cadangan: string) {
  return (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || cadangan
}

function fmtTanggal(iso: string | null | undefined) {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('id-ID', {
    day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Jakarta',
  })
}

export default function StokGudangPage({ embedded = false }: { embedded?: boolean }) {
  const bisaUbah = useAuthStore((s) => s.isStaffOrAbove())
  const [tab, setTab] = useState<'stok' | 'retur' | 'kirim'>('stok')
  const { data: ringkas } = useQuery({
    queryKey: ['stok-gudang', 'semua', '', 1],
    queryFn: () => getStokGudang({ saring: 'semua', page: 1 }).then((r) => r.data),
  })
  const { data: kesiapan, isError: kesiapanError } = useQuery({
    queryKey: ['stok-gudang-kesiapan'],
    queryFn: () => getKesiapanGudang().then((r) => r.data),
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  })
  const nRetur = ringkas?.ringkasan.retur_menunggu ?? 0
  const [kesiapanBuka, setKesiapanBuka] = useState(() => typeof window !== 'undefined' && window.matchMedia('(min-width: 768px)').matches)

  return (
    <div className={embedded ? 'w-full space-y-5 pb-28' : 'w-full space-y-5 px-4 pb-28 pt-6 sm:px-6 lg:px-8'}>
      <div className={embedded ? 'hidden' : undefined}>
        <h1 className="text-xl font-medium text-ink">Stok Gudang</h1>
      </div>

      <AlurStok aktif="hitung" />

      {ringkas?.kirim?.aktif ? (
        <div className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">
          <div className="flex items-start gap-2">
            <Send size={16} className="mt-0.5 shrink-0" />
            <p>
              <span className="font-medium">Kirim stok aktif</span>
              {ringkas.kirim.otomatis ? ' · otomatis setelah sinkron pesanan' : ' · manual lewat tab Kirim'}
            </p>
          </div>
        </div>
      ) : (
        <div className="hidden rounded-xl border border-info/30 bg-info-bg p-4 text-sm text-info md:block">
          <div className="flex items-start gap-2">
            <Info size={16} className="mt-0.5 shrink-0" />
            <p>
              <span className="font-medium">Mode bayangan</span> · belum mengubah stok marketplace
            </p>
          </div>
        </div>
      )}

      <div className="flex gap-1 rounded-[10px] bg-bg-3 p-1 text-sm sm:w-fit">
        {([['stok', 'Stok'], ['retur', 'Retur masuk'], ['kirim', 'Kirim']] as const).map(([k, l]) => (
          <button
            key={k}
            onClick={() => setTab(k)}
            className={`flex flex-1 items-center justify-center gap-1.5 rounded-[8px] px-4 py-1.5 sm:flex-none ${
              tab === k ? 'bg-bg-2 font-medium text-ink shadow-sm' : 'text-ink-3 hover:text-ink-2'
            }`}
          >
            {l}
            {k === 'retur' && nRetur > 0 && (
              <span className="rounded-[6px] bg-warning px-1.5 text-[11px] tabular-nums text-white">{nRetur}</span>
            )}
          </button>
        ))}
      </div>

      {tab === 'stok' && (
        <>
          <div className="rounded-xl border border-border bg-bg-2 p-4">
            <button
              onClick={() => setKesiapanBuka((x) => !x)}
              aria-expanded={kesiapanBuka}
              className="flex w-full flex-wrap items-center justify-between gap-2 text-left md:cursor-default"
            >
              <h2 className="font-medium text-ink">Kesiapan Peralihan</h2>
              <span className="flex items-center gap-2">
                {kesiapan?.siap != null && <span className={`rounded-[6px] px-3 py-1 text-sm font-medium md:text-base ${kesiapan.siap ? 'bg-success/10 text-success' : 'bg-danger-bg text-danger'}`}>{kesiapan.siap ? 'Siap' : 'Belum siap'}</span>}
                <ChevronDown size={16} className={`text-ink-3 transition-transform md:hidden ${kesiapanBuka ? 'rotate-180' : ''}`} />
              </span>
            </button>
            {kesiapanError && <p className="mt-2 text-sm text-danger">Kesiapan tidak bisa dimuat.</p>}
            {!kesiapan && !kesiapanError && <p className="mt-2 text-sm text-ink-3">Memuat kesiapan…</p>}
            <div className={`mt-3 grid gap-2 ${kesiapanBuka ? '' : 'hidden'}`}>
              {kesiapan?.periksa?.map((cek, i) => (
                <div key={cek.kunci ?? i} className="text-sm">
                  <p title={cek.status !== 'ok' ? cek.saran ?? undefined : undefined} className={cek.status === 'ok' ? 'text-success' : cek.status === 'peringatan' ? 'text-warning' : cek.status === 'blok' ? 'text-danger' : 'text-ink-3'}>
                    {cek.judul ?? '—'}{cek.nilai != null ? `: ${typeof cek.nilai === 'boolean' ? (cek.nilai ? 'Ya' : 'Tidak') : cek.nilai}` : ''}
                  </p>
                </div>
              ))}
            </div>
            {kesiapanBuka && kesiapan?.perubahan_menunggu != null && <p className="mt-3 text-sm text-ink-2">Perubahan menunggu: {kesiapan.perubahan_menunggu}</p>}
            {kesiapanBuka && kesiapan?.kirim_pertama_manual && <p className="text-sm text-warning">Kirim pertama harus manual</p>}
            {kesiapanBuka && kesiapan?.saklar && <p className="mt-1 text-sm text-ink-3">Kirim stok: {kesiapan.saklar.STOK_KIRIM_AKTIF == null ? '—' : kesiapan.saklar.STOK_KIRIM_AKTIF ? 'aktif' : 'mati'} · Cermin otomatis: {kesiapan.saklar.STOK_CERMIN_OTOMATIS == null ? '—' : kesiapan.saklar.STOK_CERMIN_OTOMATIS ? 'aktif' : 'mati'} · Sinkron pesanan: {kesiapan.saklar.SYNC_PESANAN_MENIT ?? '—'} menit</p>}
          </div>
          <TabStok bisaUbah={bisaUbah} />
        </>
      )}
      {tab === 'retur' && <TabRetur bisaUbah={bisaUbah} />}
      {tab === 'kirim' && <TabKirim />}
    </div>
  )
}

function TabStok({ bisaUbah }: { bisaUbah: boolean }) {
  const qc = useQueryClient()
  const toast = useToast()

  const [saring, setSaring] = useState<SaringanGudang>('semua')
  const [cari, setCari] = useState('')
  const [q, setQ] = useState('')
  const [page, setPage] = useState(1)
  const [terbuka, setTerbuka] = useState<Set<string>>(new Set())
  const [mode, setMode] = useState<JenisMutasi>('opname')
  const [ubah, setUbah] = useState<Record<string, number | ''>>({})
  const [catatan, setCatatan] = useState('')
  const [rincian, setRincian] = useState<string | null>(null)
  const [stokAwal, setStokAwal] = useState(false)
  const sudahBukaOtomatis = useRef(false)

  useEffect(() => {
    const t = setTimeout(() => { setQ(cari.trim()); setPage(1) }, 350)
    return () => clearTimeout(t)
  }, [cari])

  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: ['stok-gudang', saring, q, page],
    queryFn: () => getStokGudang({ saring, q, page }).then((r) => r.data),
    placeholderData: keepPreviousData,
  })

  const segarkan = () => {
    qc.invalidateQueries({ queryKey: ['stok-gudang'] })
    qc.invalidateQueries({ queryKey: ['stok-gudang-awal'] })
    qc.invalidateQueries({ queryKey: ['stok-produk'] })
  }

  const siapSimpan = useMemo(
    () => Object.entries(ubah).filter(([, v]) => v !== '') as [string, number][],
    [ubah],
  )
  const infoMode = MODE.find((m) => m.key === mode)!

  const simpan = useMutation({
    mutationFn: () => catatMutasiGudang(
      mode, siapSimpan.map(([seller_sku, qty]) => ({ seller_sku, qty })), catatan.trim()),
    onSuccess: () => {
      toast.success(`${siapSimpan.length} ${infoMode.simpan} dicatat.`)
      setUbah({})
      setCatatan('')
      segarkan()
    },
    onError: (e) => toast.error(pesanGalat(e, 'Gagal mencatat.')),
  })

  function aturNilai(sku: string, nilai: string) {
    setUbah((u) => {
      const n = { ...u }
      if (nilai === '') delete n[sku]
      else {
        const v = Math.max(0, Math.floor(Number(nilai)))
        if (Number.isFinite(v)) n[sku] = v
      }
      return n
    })
  }

  function bukaTutup(kunci: string) {
    setTerbuka((t) => {
      const n = new Set(t)
      if (n.has(kunci)) n.delete(kunci)
      else n.add(kunci)
      return n
    })
  }

  const r = data?.ringkasan
  // Belum ada satu pun SKU yang dihitung: buka usulan stok awal langsung, jangan sembunyikan di bawah.
  useEffect(() => {
    if (sudahBukaOtomatis.current || !r || !bisaUbah) return
    sudahBukaOtomatis.current = true
    if (r.dihitung === 0 && r.belum_dihitung > 0) setStokAwal(true)
  }, [r, bisaUbah])

  const kanal = data?.kanal ?? []
  const label = (k: string) => data?.kanal_label?.[k] ?? LABEL_MP[k] ?? k
  const produk = data?.produk ?? []
  const lihat = useBatasHP(produk, 15, `${page}|${q}|${saring}`)
  const totalPages = Math.max(1, Math.ceil((data?.total ?? 0) / (data?.per_page ?? 50)))
  const otomatisBuka = saring !== 'semua' || !!q

  if (error) {
    return (
      <div className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">
        {pesanGalat(error, 'Stok gudang tidak bisa dimuat.')}
      </div>
    )
  }

  return (
    <>
      {r && (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 sm:gap-3">
          <Angka judul="Fisik di gudang" nilai={r.fisik} catatan={`${fmtNum(r.dihitung)} SKU dihitung`} />
          <Angka judul="Dipesan" nilai={r.dipesan} catatan="belum dikirim" />
          <Angka judul="Tersedia dijual" nilai={r.tersedia} catatan="fisik − dipesan" tegas />
          <Angka
            judul="Perlu perhatian"
            nilai={r.belum_dihitung + r.beda_kanal + r.minus}
            catatan={`${fmtNum(r.belum_dihitung)} belum dihitung · ${fmtNum(r.beda_kanal)} beda kanal${r.minus ? ` · ${fmtNum(r.minus)} minus` : ''}`}
            peringatan={r.belum_dihitung + r.beda_kanal + r.minus > 0}
          />
        </div>
      )}

      {bisaUbah && r && r.belum_dihitung > 0 && (
        <div className="rounded-xl border border-border bg-bg-2 p-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="text-sm">
              <div className="font-medium text-ink">{fmtNum(r.belum_dihitung)} SKU belum dihitung</div>
            </div>
            <button
              onClick={() => setStokAwal((x) => !x)}
              className="shrink-0 rounded-[10px] border border-border bg-bg-3 px-3.5 py-2 text-sm text-ink-2 hover:text-ink"
            >
              {stokAwal ? 'Tutup usulan' : 'Isi dari stok kanal…'}
            </button>
          </div>
          {stokAwal && <PanelStokAwal onSelesai={() => { setStokAwal(false); segarkan() }} />}
        </div>
      )}

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="tabbar !gap-2 sm:!flex-wrap">
          {SARINGAN.map((s) => {
            const n = s.key === 'semua' ? r?.sku : r?.[s.key]
            return (
              <button
                key={s.key}
                onClick={() => { setSaring(s.key); setPage(1) }}
                className={`rounded-[6px] border px-3 py-1.5 text-xs transition-colors ${
                  saring === s.key ? 'border-accent bg-accent text-white' : 'border-border bg-bg-2 text-ink-2 hover:text-ink'
                }`}
              >
                {s.label} <span className="tabular-nums">{fmtNum(n ?? 0)}</span>
                <span className="hidden opacity-70 sm:inline"> SKU</span>
              </button>
            )
          })}
        </div>
        <input
          value={cari}
          onChange={(e) => setCari(e.target.value)}
          placeholder="Cari"
          className="w-full rounded-[10px] border border-border-2 bg-bg-2 px-3.5 py-2 text-base text-ink sm:w-[240px] sm:text-sm"
        />
      </div>

      {bisaUbah && (
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <span className="hidden text-xs text-ink-3 sm:inline">Isian kolom:</span>
          <div className="flex gap-1 rounded-[10px] bg-bg-3 p-1 text-xs">
            {MODE.map((m) => (
              <button
                key={m.key}
                disabled={siapSimpan.length > 0 && m.key !== mode}
                onClick={() => setMode(m.key)}
                title={siapSimpan.length > 0 && m.key !== mode ? 'Simpan atau batalkan isian dulu' : undefined}
                className={`flex-1 rounded-[8px] px-3 py-1.5 disabled:opacity-40 sm:flex-none ${
                  mode === m.key ? 'bg-bg-2 font-medium text-ink shadow-sm' : 'text-ink-3 hover:text-ink-2'
                }`}
              >
                {m.label}
              </button>
            ))}
          </div>
        </div>
      )}

      {isLoading && <div className="text-sm text-ink-3">Memuat…</div>}
      {!isLoading && data && produk.length === 0 && (
        <div className="rounded-xl border border-border bg-bg-2 p-5 text-sm text-ink-3">
          Tidak ada produk untuk saringan ini.
        </div>
      )}

      <div className={`space-y-3 ${isFetching ? 'opacity-70' : ''}`}>
        {lihat.tampil.map((p) => (
          <KartuProduk
            key={p.kunci}
            p={p}
            buka={otomatisBuka || terbuka.has(p.kunci)}
            onBukaTutup={() => bukaTutup(p.kunci)}
            kanal={kanal}
            label={label}
            mode={mode}
            ubah={ubah}
            bisaUbah={bisaUbah}
            onUbah={aturNilai}
            onRincian={setRincian}
          />
        ))}
        <MuatLagi sisa={lihat.sisa} onClick={lihat.lagi} />
      </div>

      {(data?.total ?? 0) > 0 && (
        <div className="flex items-center justify-between text-xs text-ink-3">
          <span>{fmtNum(data!.total)} produk · halaman {page} dari {totalPages}</span>
          <div className="flex gap-1.5">
            <button
              disabled={page <= 1}
              onClick={() => setPage((x) => x - 1)}
              className="rounded-[8px] border border-border bg-bg-3 p-1.5 text-ink-2 hover:text-ink disabled:opacity-40"
              aria-label="Halaman sebelumnya"
            >
              <ChevronLeft size={14} />
            </button>
            <button
              disabled={page >= totalPages}
              onClick={() => setPage((x) => x + 1)}
              className="rounded-[8px] border border-border bg-bg-3 p-1.5 text-ink-2 hover:text-ink disabled:opacity-40"
              aria-label="Halaman berikutnya"
            >
              <ChevronRight size={14} />
            </button>
          </div>
        </div>
      )}

      {bisaUbah && siapSimpan.length > 0 && (
        <div className="fixed inset-x-0 bottom-[calc(4rem+env(safe-area-inset-bottom))] z-30 border-t border-border bg-bg-2/95 px-4 py-3 backdrop-blur md:bottom-0 md:left-[var(--sidebar-width)]">
          <div className="mx-auto flex max-w-5xl flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <span className="text-sm text-ink-2">
              {fmtNum(siapSimpan.length)} {infoMode.simpan} belum disimpan
            </span>
            <div className="flex gap-2">
              <input
                value={catatan}
                onChange={(e) => setCatatan(e.target.value)}
                maxLength={500}
                placeholder={mode === 'masuk' ? 'Catatan (mis. dari penjahit)' : mode === 'keluar' ? 'Catatan (mis. rusak)' : 'Catatan (opsional)'}
                className="min-w-0 flex-1 rounded-[10px] border border-border bg-bg-3 px-3 py-2 text-base text-ink sm:w-56 sm:flex-none sm:text-sm"
              />
              <button
                onClick={() => { setUbah({}); setCatatan('') }}
                className="rounded-[10px] border border-border bg-bg-3 px-3.5 py-2 text-sm text-ink-2 hover:text-ink"
              >
                Batal
              </button>
              <button
                disabled={simpan.isPending}
                onClick={() => simpan.mutate()}
                className="rounded-[10px] bg-ink px-3.5 py-2 text-sm font-medium text-bg hover:opacity-90 disabled:opacity-40"
              >
                {simpan.isPending ? 'Menyimpan…' : 'Simpan'}
              </button>
            </div>
          </div>
        </div>
      )}

      {rincian && <PanelRincian sku={rincian} onTutup={() => setRincian(null)} />}
    </>
  )
}

function Angka({ judul, nilai, catatan, tegas, peringatan }: {
  judul: string; nilai: number; catatan: string; tegas?: boolean; peringatan?: boolean
}) {
  return (
    <div className="rounded-xl border border-border bg-bg-2 p-3 sm:p-4">
      <div className="text-xs text-ink-3">{judul}</div>
      <div className={`mt-1 text-xl font-medium tabular-nums sm:text-2xl ${
        peringatan ? 'text-warning' : tegas ? 'text-accent' : 'text-ink'
      }`}>
        {fmtNum(nilai)}
      </div>
      <div className="mt-0.5 hidden text-[11px] text-ink-3 sm:block">{catatan}</div>
    </div>
  )
}

function KartuProduk({
  p, buka, onBukaTutup, kanal, label, mode, ubah, bisaUbah, onUbah, onRincian,
}: {
  p: ProdukGudang
  buka: boolean
  onBukaTutup: () => void
  kanal: string[]
  label: (k: string) => string
  mode: JenisMutasi
  ubah: Record<string, number | ''>
  bisaUbah: boolean
  onUbah: (sku: string, v: string) => void
  onRincian: (sku: string) => void
}) {
  const kolom = MODE.find((m) => m.key === mode)!.kolom
  return (
    <div className="rounded-xl border border-border bg-bg-2">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <button
          onClick={onBukaTutup}
          className="flex min-w-0 flex-1 basis-full items-center gap-2 text-left sm:basis-0"
          aria-expanded={buka}
        >
          <ChevronDown size={16} className={`shrink-0 text-ink-3 transition-transform ${buka ? '' : '-rotate-90'}`} />
          {p.foto ? (
            <img src={urlFotoSku(p.foto)} alt={p.kunci} loading="lazy" className="h-12 w-12 shrink-0 rounded-lg border border-border object-cover" />
          ) : (
            <div className="h-12 w-12 shrink-0 rounded-lg border border-border bg-bg-3" />
          )}
          <div className="min-w-0">
            <div className="truncate text-sm font-medium text-ink">{p.nama ?? p.kunci}</div>
            <div className="text-[11px] text-ink-3">
              {p.kunci} · {fmtNum(p.sku.length)} SKU{(p.terjual_30h ?? 0) > 0 && ` · terjual ${fmtNum(p.terjual_30h as number)}/30 hari`}
              {p.n_belum > 0 && <span className="text-warning"> · {p.n_belum} belum dihitung</span>}
              {p.n_beda > 0 && <span className="text-danger"> · {p.n_beda} beda kanal</span>}
            </div>
          </div>
        </button>
        <div className="flex flex-wrap gap-x-4 gap-y-1 pl-6 text-xs sm:pl-0">
          <span><span className="text-ink-3">Fisik </span><span className="tabular-nums text-ink">{p.total.fisik == null ? '—' : fmtNum(p.total.fisik)}</span></span>
          <span><span className="text-ink-3">Dipesan </span><span className="tabular-nums text-ink">{fmtNum(p.total.dipesan)}</span></span>
          <span><span className="text-ink-3">Tersedia </span><span className="tabular-nums font-medium text-ink">{p.total.tersedia == null ? '—' : fmtNum(p.total.tersedia)}</span></span>
        </div>
      </div>

      {buka && (
        <div className="px-4 pb-1 md:hidden">
          {p.sku.map((s) => (
            <KartuSku
              key={s.seller_sku}
              s={s}
              kanal={kanal}
              label={label}
              mode={mode}
              nilai={ubah[s.seller_sku]}
              bisaUbah={bisaUbah}
              onUbah={(v) => onUbah(s.seller_sku, v)}
              onRincian={() => onRincian(s.seller_sku)}
            />
          ))}
        </div>
      )}
      {buka && (
        <div className="hidden overflow-x-auto border-t border-border px-4 pb-3 md:block">
          <table className="w-full min-w-[640px] text-sm">
            <thead>
              <tr className="text-left text-xs text-ink-3">
                <th className="py-2 pr-4 font-normal">SKU</th>
                <th className="py-2 pr-4 text-right font-normal">Fisik</th>
                <th className="py-2 pr-4 text-right font-normal">Dipesan</th>
                <th className="py-2 pr-4 text-right font-normal">Tersedia</th>
                {kanal.map((k) => (
                  <th key={k} className="py-2 pr-4 text-right font-normal">{label(k)}</th>
                ))}
                {bisaUbah && <th className="py-2 pl-2 text-right font-normal">{kolom}</th>}
              </tr>
            </thead>
            <tbody>
              {p.sku.map((s) => (
                <tr key={s.seller_sku} className="border-t border-border">
                  <td className="py-2 pr-4">
                    <button
                      onClick={() => onRincian(s.seller_sku)}
                      className="text-left text-ink-2 underline decoration-dotted underline-offset-4 hover:text-ink"
                      title="Lihat asal-usul angka gudang"
                    >
                      {s.seller_sku}
                    </button>
                  </td>
                  <SelGudang s={s} />
                  {kanal.map((k) => <SelKanal key={k} s={s} k={k} />)}
                  {bisaUbah && (
                    <td className="py-2 pl-2 text-right">
                      <InputMutasi s={s} mode={mode} nilai={ubah[s.seller_sku]} onUbah={(v) => onUbah(s.seller_sku, v)} kecil />
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function SelGudang({ s }: { s: SkuGudang }) {
  const g = s.gudang
  if (!g.dihitung) {
    return (
      <>
        <td className="py-2 pr-4 text-right text-xs text-warning">belum dihitung</td>
        <td className="py-2 pr-4 text-right tabular-nums text-ink-2">{fmtNum(g.dipesan)}</td>
        <td className="py-2 pr-4 text-right text-ink-3">—</td>
      </>
    )
  }
  return (
    <>
      <td className={`py-2 pr-4 text-right tabular-nums ${g.minus ? 'text-danger' : 'text-ink'}`}>{fmtNum(g.fisik)}</td>
      <td className="py-2 pr-4 text-right tabular-nums text-ink-2">{fmtNum(g.dipesan)}</td>
      <td className="py-2 pr-4 text-right font-medium tabular-nums text-ink">{fmtNum(g.tersedia)}</td>
    </>
  )
}

function SelKanal({ s, k }: { s: SkuGudang; k: string }) {
  const v = s.kanal[k]
  if (!v) return <td className="py-2 pr-4 text-right text-ink-3">—</td>
  const beda = s.beda_kanal[k]
  return (
    <td className="py-2 pr-4 text-right tabular-nums">
      <span className={!v.aktif ? 'text-ink-3 line-through' : beda ? 'text-warning' : 'text-ink-2'}>{fmtNum(v.stok)}</span>
      {v.terkunci > 0 && (
        <span className="ml-1 text-[11px] text-ink-3" title="Termasuk unit terkunci promo">· {fmtNum(v.terkunci)} terkunci</span>
      )}
      {beda ? <div className="text-[11px] text-warning">{beda > 0 ? '+' : ''}{fmtNum(beda)} dari gudang</div> : null}
    </td>
  )
}

function InputMutasi({ s, mode, nilai, onUbah, kecil }: {
  s: SkuGudang; mode: JenisMutasi; nilai: number | '' | undefined; onUbah: (v: string) => void; kecil?: boolean
}) {
  const g = s.gudang
  const placeholder = mode === 'opname' ? (g.fisik != null ? String(g.fisik) : 'hitung') : '0'
  return (
    <input
      type="number"
      inputMode="numeric"
      min={0}
      value={nilai ?? ''}
      placeholder={placeholder}
      onChange={(e) => onUbah(e.target.value)}
      aria-label={`${MODE.find((m) => m.key === mode)!.label} ${s.seller_sku}`}
      className={`w-20 shrink-0 rounded-[8px] border bg-bg-3 px-2 text-right tabular-nums text-ink ${
        kecil ? 'py-1 text-sm' : 'py-1.5 text-base'
      } ${nilai !== undefined && nilai !== '' ? 'border-accent' : 'border-border'}`}
    />
  )
}

function KartuSku({ s, kanal, label, mode, nilai, bisaUbah, onUbah, onRincian }: {
  s: SkuGudang
  kanal: string[]
  label: (k: string) => string
  mode: JenisMutasi
  nilai: number | '' | undefined
  bisaUbah: boolean
  onUbah: (v: string) => void
  onRincian: () => void
}) {
  const g = s.gudang
  return (
    <div className="border-t border-border py-2.5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <button
            onClick={onRincian}
            className="max-w-full truncate text-left text-sm text-ink-2 underline decoration-dotted underline-offset-4"
          >
            {s.seller_sku}
          </button>
          <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-xs tabular-nums">
            {g.dihitung ? (
              <>
                <span><span className="text-ink-3">Fisik </span><span className={g.minus ? 'text-danger' : 'text-ink'}>{fmtNum(g.fisik)}</span></span>
                <span><span className="text-ink-3">Dipesan </span><span className="text-ink">{fmtNum(g.dipesan)}</span></span>
                <span><span className="text-ink-3">Tersedia </span><span className="font-medium text-ink">{fmtNum(g.tersedia)}</span></span>
              </>
            ) : (
              <>
                <span className="text-warning">belum dihitung</span>
                {g.dipesan > 0 && <span><span className="text-ink-3">Dipesan </span><span className="text-ink">{fmtNum(g.dipesan)}</span></span>}
              </>
            )}
          </div>
          <div className="mt-0.5 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] tabular-nums">
            {kanal.filter((k) => s.kanal[k]).map((k) => {
              const v = s.kanal[k]
              const beda = s.beda_kanal[k]
              return (
                <span key={k}>
                  <span className="text-ink-3">{label(k)} </span>
                  <span className={!v.aktif ? 'text-ink-3 line-through' : beda ? 'text-warning' : 'text-ink-2'}>{fmtNum(v.stok)}</span>
                  {v.terkunci > 0 && <span className="text-ink-3" title="Terkunci promo"> · {fmtNum(v.terkunci)} terkunci</span>}
                  {beda ? <span className="text-warning"> ({beda > 0 ? '+' : ''}{fmtNum(beda)})</span> : null}
                </span>
              )
            })}
          </div>
        </div>
        {bisaUbah && <InputMutasi s={s} mode={mode} nilai={nilai} onUbah={onUbah} />}
      </div>
    </div>
  )
}

function PanelStokAwal({ onSelesai }: { onSelesai: () => void }) {
  const toast = useToast()
  // Kanal patokan bisa dipilih. "Kanal berbeda" tidak selalu berarti stoknya
  // tidak diketahui: kanal yang belum diurus BigSeller (mis. Lazada yang baru
  // dibuka, banyak listingnya masih 0) bukan saksi — mengikutsertakannya
  // menandai ratusan SKU "perlu dihitung manual" padahal kanal yang benar-benar
  // dicerminkan sudah sepakat.
  const [pilih, setPilih] = useState<string[] | null>(null)
  const { data, isLoading } = useQuery({
    queryKey: ['stok-gudang-awal', pilih],
    queryFn: () => getStokAwalGudang(pilih ?? undefined).then((r) => r.data),
  })
  const terapkan = useMutation({
    mutationFn: (skus: string[] | null) => terapkanStokAwalGudang(skus, pilih ?? undefined),
    onSuccess: (res) => {
      toast.success(`Stok awal ${fmtNum((res.data as { dicatat: number }).dicatat)} SKU dicatat.`)
      onSelesai()
    },
    onError: (e) => toast.error(pesanGalat(e, 'Gagal mengisi stok awal.')),
  })

  if (isLoading || !data) return <div className="mt-3 text-sm text-ink-3">Memuat usulan…</div>
  if (data.jumlah === 0) {
    return <div className="mt-3 text-sm text-ink-3">Tidak ada SKU dengan listing aktif yang bisa dipakai sebagai patokan.</div>
  }
  const label = (k: string) => data.kanal_label[k] ?? LABEL_MP[k] ?? k
  const sama = data.usul.filter((u) => u.kanal_sama).map((u) => u.seller_sku)
  const semuaKanal = data.kanal_tersedia ?? []
  const dipakai = pilih ?? semuaKanal
  const togglePilih = (k: string) => {
    const baru = dipakai.includes(k) ? dipakai.filter((x) => x !== k) : [...dipakai, k]
    setPilih(baru.length === 0 ? null : baru)
  }

  return (
    <div className="mt-3 space-y-3 border-t border-border pt-3">
      <p className="text-xs leading-relaxed text-ink-3">
        Fisik awal = stok kanal (yang diisi BigSeller, termasuk unit terkunci promo) + pesanan yang
        belum dikirim. Bila stok antar kanal berbeda, yang dipakai adalah yang tertinggi, SKU itu
        sebaiknya dihitung fisik setelahnya.
      </p>
      {semuaKanal.length > 1 && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[11px] text-ink-3">Patokan</span>
          {semuaKanal.map((k) => {
            const on = dipakai.includes(k)
            return (
              <button
                key={k}
                onClick={() => togglePilih(k)}
                className={`rounded-[6px] border px-3 py-1 text-xs font-medium transition-colors ${
                  on ? 'border-accent bg-accent text-white'
                     : 'border-border bg-bg-2 text-ink-3 hover:text-ink'
                }`}
              >
                {label(k)}
              </button>
            )
          })}
          <span className="text-[11px] text-ink-3">
            Matikan kanal yang stoknya belum diurus, kanal itu hanya membuat SKU tampak
            “kanal beda”.
          </span>
        </div>
      )}
      <div className="max-h-72 overflow-y-auto rounded-[10px] border border-border">
        {data.usul.map((u) => (
          <div key={u.seller_sku} className="flex items-start justify-between gap-3 border-b border-border px-3 py-2 last:border-b-0">
            <div className="min-w-0">
              <div className="truncate text-sm text-ink-2">{u.seller_sku}</div>
              <div className="flex flex-wrap gap-x-3 text-[11px] tabular-nums text-ink-3">
                {Object.entries(u.stok_kanal).map(([k, v]) => <span key={k}>{label(k)} {fmtNum(v)}</span>)}
                {u.dipesan > 0 && <span>+ {fmtNum(u.dipesan)} dipesan</span>}
              </div>
            </div>
            <div className="shrink-0 text-right">
              <div className="text-sm font-medium tabular-nums text-ink">{fmtNum(u.fisik_awal)}</div>
              {!u.kanal_sama && <div className="text-[11px] text-warning">kanal beda</div>}
            </div>
          </div>
        ))}
      </div>
      <div className="flex flex-col gap-2 sm:flex-row">
        <button
          disabled={terapkan.isPending || sama.length === 0}
          onClick={() => terapkan.mutate(sama)}
          className="rounded-[10px] bg-ink px-3.5 py-2 text-sm font-medium text-bg hover:opacity-90 disabled:opacity-40"
        >
          Isi {fmtNum(sama.length)} SKU yang kanalnya sama
        </button>
        <button
          disabled={terapkan.isPending}
          onClick={() => terapkan.mutate(null)}
          className="rounded-[10px] border border-border bg-bg-3 px-3.5 py-2 text-sm text-ink-2 hover:text-ink disabled:opacity-40"
        >
          Isi semua {fmtNum(data.jumlah)} SKU
        </button>
      </div>
    </div>
  )
}

function PanelRincian({ sku, onTutup }: { sku: string; onTutup: () => void }) {
  const { data, isLoading, error } = useQuery({
    queryKey: ['stok-gudang-rincian', sku],
    queryFn: () => getRincianGudang(sku).then((r) => r.data),
  })
  const g = data?.gudang

  return (
    <Lapisan className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 sm:items-center sm:p-4" onClick={onTutup}>
      <div
        className="max-h-[90vh] w-full overflow-y-auto rounded-t-2xl bg-bg-2 p-4 pb-[calc(1rem+env(safe-area-inset-bottom))] sm:max-w-lg sm:rounded-2xl"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-label={`Rincian ${sku}`}
      >
        <div className="mb-3 flex items-center justify-between gap-3">
          <div className="min-w-0">
            <div className="text-xs text-ink-3">Asal-usul angka gudang</div>
            <div className="truncate font-medium text-ink">{sku}</div>
          </div>
          <button onClick={onTutup} className="rounded-[8px] p-1.5 text-ink-3 hover:bg-bg-3 hover:text-ink" aria-label="Tutup">
            <X size={18} />
          </button>
        </div>

        {isLoading && <div className="text-sm text-ink-3">Memuat…</div>}
        {error && <div className="text-sm text-danger">{pesanGalat(error, 'Rincian tidak bisa dimuat.')}</div>}

        {g && (
          g.dihitung ? (
            <div className="rounded-[10px] bg-bg-3/60 p-3 text-sm tabular-nums">
              <Baris label={`Hitung fisik terakhir · ${fmtTanggal(g.opname_at)}${g.opname_oleh ? ` · ${g.opname_oleh}` : ''}`} nilai={g.opname ?? 0} />
              <Baris label="+ Barang masuk" nilai={g.masuk ?? 0} redup />
              <Baris label="− Barang keluar" nilai={g.keluar ?? 0} redup />
              <Baris label="+ Retur diterima" nilai={g.retur_masuk ?? 0} redup />
              <Baris label="− Terjual (sudah dikirim)" nilai={g.terjual ?? 0} redup />
              <Baris label="= Fisik" nilai={g.fisik ?? 0} garis tebal />
              <Baris label="− Dipesan (belum dikirim)" nilai={g.dipesan} redup />
              <Baris label="= Tersedia dijual" nilai={g.tersedia ?? 0} garis tebal />
              {g.minus && <p className="mt-2 text-xs text-danger">Pesanan melebihi barang fisik, hitung ulang SKU ini.</p>}
            </div>
          ) : (
            <p className="rounded-[10px] bg-bg-3/60 p-3 text-sm text-ink-3">
              Belum pernah dihitung. {g.dipesan > 0 && `${fmtNum(g.dipesan)} unit sedang dipesan.`}
            </p>
          )
        )}
        {g && g.basi > 0 && (
          <p className="mt-2 text-xs text-ink-3">
            {fmtNum(g.basi)} unit di pesanan terbuka lebih dari 30 hari tidak dihitung dipesan (kemungkinan data basi).
          </p>
        )}

        {data && data.riwayat.length > 0 && (
          <Bagian judul="Riwayat gudang">
            {data.riwayat.map((m) => (
              <div key={m.id} className="flex items-start justify-between gap-3 py-1.5 text-xs">
                <div className="min-w-0">
                  <div className="text-ink-2">{LABEL_JENIS[m.jenis] ?? m.jenis}</div>
                  <div className="text-ink-3">{fmtTanggal(m.at)}{m.oleh ? ` · ${m.oleh}` : ''}{m.catatan ? ` · ${m.catatan}` : ''}</div>
                </div>
                <div className="shrink-0 tabular-nums text-ink">{m.jenis === 'opname' ? '' : m.qty > 0 ? '+' : ''}{fmtNum(m.qty)}</div>
              </div>
            ))}
          </Bagian>
        )}
        {data && data.dipesan.length > 0 && (
          <Bagian judul="Dipesan, belum dikirim">
            {data.dipesan.map((p) => <BarisPesananGudang key={`${p.marketplace}:${p.order_id}`} p={p} />)}
          </Bagian>
        )}
        {data && data.terjual.length > 0 && (
          <Bagian judul="Terjual sejak hitung fisik">
            {data.terjual.map((p) => <BarisPesananGudang key={`${p.marketplace}:${p.order_id}`} p={p} />)}
          </Bagian>
        )}
      </div>
    </Lapisan>
  )
}

function Baris({ label, nilai, redup, garis, tebal }: {
  label: string; nilai: number; redup?: boolean; garis?: boolean; tebal?: boolean
}) {
  return (
    <div className={`flex items-baseline justify-between gap-3 py-0.5 ${garis ? 'mt-1 border-t border-border pt-1.5' : ''}`}>
      <span className={redup ? 'text-ink-3' : 'text-ink-2'}>{label}</span>
      <span className={tebal ? 'font-medium text-ink' : redup ? 'text-ink-2' : 'text-ink'}>{fmtNum(nilai)}</span>
    </div>
  )
}

function Bagian({ judul, children }: { judul: string; children: ReactNode }) {
  return (
    <div className="mt-4">
      <div className="mb-1 text-xs font-medium text-ink-3">{judul}</div>
      <div className="divide-y divide-border">{children}</div>
    </div>
  )
}

function BarisPesananGudang({ p }: { p: { marketplace: string; order_id: string; qty: number; status: string; keluar: string | null; waktu: string | null } }) {
  return (
    <div className="flex items-start justify-between gap-3 py-1.5 text-xs">
      <div className="min-w-0">
        <div className="truncate font-mono text-ink-2">{p.order_id}</div>
        <div className="text-ink-3">
          {LABEL_MP[p.marketplace] ?? p.marketplace} · {p.status} · {p.keluar ? `dikirim ${fmtTanggal(p.keluar)}` : fmtTanggal(p.waktu)}
        </div>
      </div>
      <div className="shrink-0 tabular-nums text-ink">{fmtNum(p.qty)}</div>
    </div>
  )
}

function TabRetur({ bisaUbah }: { bisaUbah: boolean }) {
  const { data, isLoading, error } = useQuery({
    queryKey: ['stok-gudang-retur'],
    queryFn: () => getReturGudang().then((r) => r.data.retur),
  })
  // Cari di daftar yang sudah termuat: nomor resi (untuk mencocokkan paket fisik yang tiba),
  // nomor pesanan, SKU, atau nama produk.
  const [cari, setCari] = useState('')
  const kata = cari.trim().toLowerCase()
  const tampil = !data || !kata ? data : data.filter((r) =>
    [r.order_id, r.resi, r.resi_retur, ...r.items.flatMap((i) => [i.seller_sku, i.nama])]
      .some((v) => (v ?? '').toLowerCase().includes(kata)))

  return (
    <div className="space-y-3">
      <div className="flex items-start gap-2 text-sm text-ink-3">
        <Undo2 size={16} className="mt-0.5 shrink-0" />
        <p className="leading-relaxed">
          Pesanan yang barangnya sudah dikirim lalu batal atau diretur. Catat saat paketnya tiba di
          gudang, stok fisik bertambah. Isi <span className="text-ink-2">0</span> bila barang rusak,
          atau bila paketnya sudah tiba sebelum hitung fisik terakhir (sudah ikut terhitung).
        </p>
      </div>
      {data && data.length > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative min-w-0 flex-1 sm:max-w-md">
            <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-3" />
            <input
              value={cari}
              onChange={(e) => setCari(e.target.value)}
              placeholder="Cari"
              className="w-full rounded-[10px] border border-border-2 bg-bg py-2 pl-9 pr-3 text-base text-ink sm:text-sm"
            />
          </div>
          <span className="text-xs text-ink-3">
            {kata ? `${fmtNum(tampil?.length ?? 0)} dari ${fmtNum(data.length)} retur` : `${fmtNum(data.length)} retur menunggu`}
          </span>
        </div>
      )}
      {isLoading && <div className="text-sm text-ink-3">Memuat…</div>}
      {error && <div className="text-sm text-danger">{pesanGalat(error, 'Daftar retur tidak bisa dimuat.')}</div>}
      {data && data.length > 0 && tampil?.length === 0 && (
        <div className="rounded-xl border border-border bg-bg-2 p-5 text-sm text-ink-3">Tidak ada retur yang cocok dengan “{cari}”.</div>
      )}
      {data && data.length === 0 && (
        <div className="rounded-xl border border-border bg-bg-2 p-5 text-sm text-ink-3">
          Tidak ada retur yang menunggu diterima (60 hari terakhir).
        </div>
      )}
      {tampil?.map((r) => <KartuRetur key={`${r.marketplace}:${r.order_id}`} r={r} bisaUbah={bisaUbah} />)}
    </div>
  )
}

function KartuRetur({ r, bisaUbah }: { r: ReturGudang; bisaUbah: boolean }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [qty, setQty] = useState<Record<string, number>>(
    () => Object.fromEntries(r.items.map((i) => [i.seller_sku, i.qty])),
  )
  const [catatan, setCatatan] = useState('')
  const terima = useMutation({
    mutationFn: () => terimaReturGudang({
      marketplace: r.marketplace, order_id: r.order_id, catatan: catatan.trim() || undefined,
      items: r.items.map((i) => ({ seller_sku: i.seller_sku, qty: qty[i.seller_sku] ?? 0 })),
    }),
    onSuccess: () => {
      toast.success('Retur diterima, stok gudang diperbarui.')
      qc.invalidateQueries({ queryKey: ['stok-gudang-retur'] })
      qc.invalidateQueries({ queryKey: ['stok-gudang'] })
      qc.invalidateQueries({ queryKey: ['stok-produk'] })
    },
    onError: (e) => toast.error(pesanGalat(e, 'Gagal mencatat retur.')),
  })

  return (
    <div className="rounded-xl border border-border bg-bg-2 p-3 sm:p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[11px] text-ink-3">
            {LABEL_MP[r.marketplace] ?? r.marketplace} · {r.sumber === 'pembeli' ? 'retur pembeli' : r.status === 'retur' ? 'diretur' : 'batal'} {fmtTanggal(r.batal)}
            {' '}· dikirim {fmtTanggal(r.keluar)}
          </div>
          <div className="truncate font-mono text-xs text-ink-2">{r.order_id}</div>
          {r.resi && <div className="truncate font-mono text-[11px] text-ink-3">resi {r.resi}</div>}
          {r.resi_retur && <div className="truncate font-mono text-[11px] text-warning">resi retur {r.resi_retur}</div>}
        </div>
        <PackageCheck size={18} className="shrink-0 text-ink-3" />
      </div>
      <div className="mt-2 divide-y divide-border border-t border-border">
        {r.items.map((i) => (
          <div key={i.seller_sku} className="flex items-center justify-between gap-3 py-2">
            <div className="min-w-0">
              <div className="truncate text-sm text-ink-2">{i.seller_sku}</div>
              <div className="text-[11px] text-ink-3">dikirim {fmtNum(i.qty)} pcs{i.nama ? ` · ${i.nama}` : ''}</div>
            </div>
            {bisaUbah ? (
              <input
                type="number"
                inputMode="numeric"
                min={0}
                max={i.qty}
                value={qty[i.seller_sku] ?? 0}
                onChange={(e) => {
                  const v = Math.min(i.qty, Math.max(0, Math.floor(Number(e.target.value) || 0)))
                  setQty((q) => ({ ...q, [i.seller_sku]: v }))
                }}
                aria-label={`Jumlah diterima ${i.seller_sku}`}
                className="w-20 shrink-0 rounded-[8px] border border-border bg-bg-3 px-2 py-1.5 text-right text-base tabular-nums text-ink sm:text-sm"
              />
            ) : (
              <span className="text-sm tabular-nums text-ink-2">{fmtNum(i.qty)}</span>
            )}
          </div>
        ))}
      </div>
      {bisaUbah && (
        <div className="mt-2 flex gap-2">
          <input
            value={catatan}
            onChange={(e) => setCatatan(e.target.value)}
            maxLength={500}
            placeholder="Catatan (mis. kondisi barang)"
            className="min-w-0 flex-1 rounded-[10px] border border-border bg-bg-3 px-3 py-2 text-base text-ink sm:text-sm"
          />
          <button
            disabled={terima.isPending}
            onClick={() => terima.mutate()}
            className="flex shrink-0 items-center gap-1.5 rounded-[10px] bg-ink px-3.5 py-2 text-sm font-medium text-bg hover:opacity-90 disabled:opacity-40"
          >
            <Warehouse size={15} /> {terima.isPending ? 'Menyimpan…' : 'Terima'}
          </button>
        </div>
      )}
    </div>
  )
}

function TabKirim() {
  const qc = useQueryClient()
  const toast = useToast()
  const superadmin = useAuthStore((s) => s.user?.role === 'superadmin')
  const [pilih, setPilih] = useState<Set<string>>(new Set())
  const [dialog, setDialog] = useState<PratinjauKirimResp | null>(null)
  const [hasil, setHasil] = useState<HasilKirim | null>(null)
  const [lihatLewat, setLihatLewat] = useState(false)

  const { data, isLoading, error, isFetching } = useQuery({
    queryKey: ['kirim-pratinjau'],
    queryFn: () => getPratinjauKirim().then((r) => r.data),
  })
  const { data: log } = useQuery({
    queryKey: ['kirim-log'],
    queryFn: () => getLogKirim(50).then((r) => r.data.log),
  })

  const segarkan = () => {
    for (const k of ['kirim-pratinjau', 'kirim-log', 'stok-gudang', 'stok-produk']) {
      qc.invalidateQueries({ queryKey: [k] })
    }
  }

  // Pratinjau ulang dari server untuk pilihan ini: token konfirmasinya membawa
  // sidik persis angka yang tampil di dialog.
  const siapkan = useMutation({
    mutationFn: () => getPratinjauKirim(pilih.size ? [...pilih] : undefined).then((r) => r.data),
    onSuccess: (d) => {
      if (!d.konfirmasi) {
        toast.error(d.alasan_mati || 'Tidak ada yang perlu dikirim untuk pilihan ini.')
        return
      }
      setDialog(d)
    },
    onError: (e) => toast.error(pesanGalat(e, 'Pratinjau gagal dimuat.')),
  })

  const kirim = useMutation({
    mutationFn: (konfirmasi: string) => kirimStok(konfirmasi).then((r) => r.data),
    onSuccess: (h) => {
      setDialog(null)
      setHasil(h)
      setPilih(new Set())
      if (h.gagal) toast.error(`${fmtNum(h.ok)} listing terkirim, ${fmtNum(h.gagal)} gagal.`)
      else toast.success(`${fmtNum(h.ok)} listing terkirim.`)
      segarkan()
    },
    onError: (e) => {
      setDialog(null)
      toast.error(pesanGalat(e, 'Pengiriman gagal.'))
      segarkan()
    },
  })

  const perSku = useMemo(() => {
    const m = new Map<string, PerubahanKirim[]>()
    for (const p of data?.perubahan ?? []) m.set(p.seller_sku, [...(m.get(p.seller_sku) ?? []), p])
    return [...m.entries()]
  }, [data])
  const label = (k: string) => data?.kanal_label?.[k] ?? LABEL_MP[k.split(':')[0]] ?? k
  const bisaKirim = superadmin && !!data?.aktif

  function alih(sku: string) {
    setPilih((x) => {
      const n = new Set(x)
      if (n.has(sku)) n.delete(sku)
      else n.add(sku)
      return n
    })
  }

  if (isLoading) return <div className="text-sm text-ink-3">Memuat…</div>
  if (error || !data) {
    return (
      <div className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">
        {pesanGalat(error, 'Pratinjau kirim tidak bisa dimuat.')}
      </div>
    )
  }

  return (
    <div className={`space-y-4 ${isFetching ? 'opacity-70' : ''}`}>
      {data.aktif ? (
        <div className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">
          <div className="flex items-start gap-2">
            <AlertTriangle size={16} className="mt-0.5 shrink-0" />
            <p className="leading-relaxed">
              <span className="font-medium">Pengiriman stok AKTIF.</span> Tombol kirim menulis ke
              toko sungguhan. Cermin otomatis setelah sinkron pesanan:{' '}
              <span className="font-medium">{data.otomatis ? 'menyala' : 'mati'}</span>.
            </p>
          </div>
        </div>
      ) : (
        <div className="rounded-xl border border-warning/30 bg-warning-bg p-4 text-sm text-warning">
          <div className="flex items-start gap-2">
            <Info size={16} className="mt-0.5 shrink-0" />
            <p className="leading-relaxed">
              <span className="font-medium">Pengiriman stok mati.</span> {data.alasan_mati} Daftar di
              bawah adalah yang AKAN dikirim begitu dinyalakan, sekarang belum ada yang dikirim.
            </p>
          </div>
        </div>
      )}

      <div className="text-sm text-ink-2">
        <span className="font-medium text-ink">{fmtNum(data.perubahan.length)} listing</span> di{' '}
        {fmtNum(perSku.length)} SKU berbeda dari tersedia gudang
        {data.dilewati.length > 0 && <> · {fmtNum(data.dilewati.length)} dilewati</>}
        {data.belum_dihitung > 0 && <> · {fmtNum(data.belum_dihitung)} SKU belum dihitung (tidak dikirim)</>}
        {Object.keys(data.panggilan_api).length > 0 && (
          <div className="mt-0.5 text-xs text-ink-3">
            Panggilan API: {Object.entries(data.panggilan_api).map(([k, n]) => `${label(k)} ${n}`).join(' · ')}
          </div>
        )}
      </div>

      {bisaKirim && perSku.length > 0 && (
        <div className="flex flex-col gap-2 rounded-xl border border-border bg-bg-2 p-3 sm:flex-row sm:items-center sm:justify-between">
          <span className="text-xs text-ink-3">
            {pilih.size
              ? `${fmtNum(pilih.size)} SKU dipilih, hanya ini yang dikirim.`
              : 'Centang SKU untuk uji coba (mis. 1 SKU dulu). Tanpa centang = semua.'}
          </span>
          <button
            disabled={siapkan.isPending}
            onClick={() => siapkan.mutate()}
            className="flex items-center justify-center gap-1.5 rounded-[10px] bg-ink px-3.5 py-2 text-sm font-medium text-bg hover:opacity-90 disabled:opacity-40"
          >
            <Send size={15} /> {siapkan.isPending ? 'Menyiapkan…' : pilih.size ? `Kirim ${fmtNum(pilih.size)} SKU…` : 'Kirim semua…'}
          </button>
        </div>
      )}

      {perSku.length === 0 ? (
        <div className="rounded-xl border border-border bg-bg-2 p-5 text-sm text-ink-3">
          Semua listing aktif sudah sama dengan tersedia gudang, tidak ada yang perlu dikirim.
        </div>
      ) : (
        <div className="divide-y divide-border rounded-xl border border-border bg-bg-2">
          {perSku.map(([sku, daftar]) => (
            <label key={sku} className={`flex items-start gap-3 px-4 py-2.5 ${bisaKirim ? 'cursor-pointer' : ''}`}>
              {bisaKirim && (
                <input
                  type="checkbox"
                  checked={pilih.has(sku)}
                  onChange={() => alih(sku)}
                  className="mt-1 h-4 w-4 shrink-0 accent-[rgb(var(--accent))]"
                />
              )}
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm text-ink-2">{sku}</div>
                <div className="mt-0.5 flex flex-wrap gap-x-3 gap-y-0.5 text-xs tabular-nums">
                  {daftar.map((p) => (
                    <span key={`${p.kanal}:${p.varian_id}`}>
                      <span className="text-ink-3">{label(p.kanal)} </span>
                      <span className="text-ink-3 line-through">{fmtNum(p.dari)}</span>
                      <span className="text-ink-3"> → </span>
                      <span className="font-medium text-ink">{fmtNum(p.menjadi)}</span>
                    </span>
                  ))}
                </div>
              </div>
            </label>
          ))}
        </div>
      )}

      {data.ganda.length > 0 && (
        <p className="text-xs leading-relaxed text-warning">
          {fmtNum(data.ganda.length)} SKU punya lebih dari satu listing aktif di kanal yang sama, semua
          listingnya diisi angka yang sama, sehingga barang yang ditawarkan berlipat sampai cermin
          berikutnya. Sebaiknya nonaktifkan listing ganda.
        </p>
      )}

      {data.dilewati.length > 0 && (
        <div className="rounded-xl border border-border bg-bg-2">
          <button
            onClick={() => setLihatLewat((x) => !x)}
            className="flex w-full items-center justify-between px-4 py-2.5 text-left text-sm text-ink-2"
            aria-expanded={lihatLewat}
          >
            <span>{fmtNum(data.dilewati.length)} listing dilewati</span>
            <ChevronDown size={16} className={`text-ink-3 transition-transform ${lihatLewat ? '' : '-rotate-90'}`} />
          </button>
          {lihatLewat && (
            <div className="divide-y divide-border border-t border-border">
              {data.dilewati.map((d) => (
                <div key={`${d.kanal}:${d.varian_id}`} className="px-4 py-2 text-xs">
                  <div className="text-ink-2">{d.seller_sku} · {label(d.kanal)} {fmtNum(d.dari)} → {fmtNum(d.menjadi)}</div>
                  <div className="text-ink-3">{d.alasan}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {hasil && hasil.gagal > 0 && (
        <div className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm">
          <div className="font-medium text-danger">{fmtNum(hasil.gagal)} listing gagal dikirim</div>
          <div className="mt-1 space-y-1 text-xs text-danger">
            {hasil.hasil.filter((h) => h.status === 'gagal').map((h) => (
              <div key={`${h.kanal}:${h.varian_id}`}>{h.seller_sku} · {label(h.kanal)}, {h.pesan}</div>
            ))}
          </div>
        </div>
      )}

      {log && log.length > 0 && (
        <Bagian judul="Riwayat kirim (50 terakhir)">
          {log.map((x) => (
            <div key={x.id} className="flex items-start justify-between gap-3 py-1.5 text-xs">
              <div className="min-w-0">
                <div className="truncate text-ink-2">{x.seller_sku} · {label(x.kanal)}</div>
                <div className="text-ink-3">
                  {fmtTanggal(x.at)} · {x.sumber === 'otomatis' ? 'otomatis' : x.oleh ?? 'manual'}
                  {x.status === 'gagal' && x.pesan ? <span className="text-danger"> · {x.pesan}</span> : null}
                </div>
              </div>
              <div className={`shrink-0 tabular-nums ${x.status === 'ok' ? 'text-ink' : 'text-danger'}`}>
                {x.dari == null ? '' : `${fmtNum(x.dari)} → `}{fmtNum(x.menjadi)}{x.status === 'gagal' ? ' (gagal)' : ''}
              </div>
            </div>
          ))}
        </Bagian>
      )}

      {dialog && dialog.konfirmasi && (
        <Lapisan className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 sm:items-center sm:p-4" onClick={() => setDialog(null)}>
          <div
            className="max-h-[90vh] w-full overflow-y-auto rounded-t-2xl bg-bg-2 p-4 pb-[calc(1rem+env(safe-area-inset-bottom))] sm:max-w-lg sm:rounded-2xl"
            onClick={(e) => e.stopPropagation()}
            role="dialog"
            aria-label="Konfirmasi kirim stok"
          >
            <div className="text-base font-medium text-ink">Kirim stok ke marketplace?</div>
            <p className="mt-1 text-sm text-danger">
              Ini menulis ke toko sungguhan, pembeli langsung melihat angka baru.
            </p>
            <div className="mt-3 max-h-72 divide-y divide-border overflow-y-auto rounded-[10px] border border-border">
              {dialog.perubahan.map((p) => (
                <div key={`${p.kanal}:${p.varian_id}`} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
                  <span className="min-w-0 truncate text-ink-2">{p.seller_sku} · {label(p.kanal)}</span>
                  <span className="shrink-0 tabular-nums">
                    <span className="text-ink-3 line-through">{fmtNum(p.dari)}</span>
                    <span className="text-ink-3"> → </span>
                    <span className="font-medium text-ink">{fmtNum(p.menjadi)}</span>
                  </span>
                </div>
              ))}
            </div>
            <div className="mt-4 flex gap-2">
              <button
                onClick={() => setDialog(null)}
                className="flex-1 rounded-[10px] border border-border bg-bg-3 px-3.5 py-2 text-sm text-ink-2 hover:text-ink"
              >
                Batal
              </button>
              <button
                disabled={kirim.isPending}
                onClick={() => kirim.mutate(dialog.konfirmasi!)}
                className="flex-1 rounded-[10px] bg-danger px-3.5 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-40"
              >
                {kirim.isPending ? 'Mengirim…' : `Kirim ${fmtNum(dialog.perubahan.length)} listing`}
              </button>
            </div>
          </div>
        </Lapisan>
      )}
    </div>
  )
}
