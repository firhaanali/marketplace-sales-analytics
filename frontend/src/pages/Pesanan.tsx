import { Fragment, useEffect, useState } from 'react'
import RentangTanggal from '@/components/RentangTanggal'
import { useQuery, useQueryClient, keepPreviousData } from '@tanstack/react-query'
import { ChevronDown, ChevronLeft, ChevronRight, Printer, Check, SlidersHorizontal } from 'lucide-react'

import { getPesanan, type StatusPesanan } from '@/api'
import MarketplaceSwitcher from '@/components/MarketplaceSwitcher'
import { kunciResi, useResi } from '@/hooks/useResi'
import type { MarketplaceResi } from '@/api'
import AturPengirimanModal from '@/components/AturPengirimanModal'
import AturMassalModal from '@/components/AturMassalModal'
import DetailPesanan, { FotoSku } from '@/components/DetailPesanan'
import { useAuthStore } from '@/store/authStore'
import { fmtNum, fmtRp } from '@/utils/formatters'
import { LABEL_MP_PENDEK } from '@/config/marketplace'

const LABEL_MP = LABEL_MP_PENDEK

const STATUS: { key: StatusPesanan; label: string; cls: string }[] = [
  { key: 'belum_bayar', label: 'Belum bayar', cls: 'text-ink-3' },
  { key: 'diproses',    label: 'Diproses',    cls: 'text-warning' },
  { key: 'dikirim',     label: 'Dikirim',     cls: 'text-accent' },
  { key: 'selesai',     label: 'Selesai',     cls: 'text-success' },
  { key: 'retur',       label: 'Retur',       cls: 'text-danger' },
  { key: 'dibatalkan',  label: 'Dibatalkan',  cls: 'text-danger' },
  { key: 'lainnya',     label: 'Lainnya',     cls: 'text-ink-3' },
]
const STATUS_MAP = Object.fromEntries(STATUS.map((s) => [s.key, s]))

// Tanggal hari ini menurut WIB — backend memotong rentang di batas hari WIB,
// jadi default filter harus memakai kalender yang sama.
function tanggalWib(offsetHari = 0): string {
  const d = new Date(Date.now() + 7 * 3600_000 + offsetHari * 86_400_000)
  return d.toISOString().slice(0, 10)
}

// Pintasan rentang tanggal. "Semua" memakai tanggal sangat awal, bukan string
// kosong: input type=date tidak bisa dikosongkan sebagian tanpa membuat
// rentangnya tidak sah.
const RENTANG: { label: string; dari: () => string; sampai: () => string }[] = [
  { label: 'Hari ini', dari: () => tanggalWib(),     sampai: () => tanggalWib() },
  { label: 'Kemarin',  dari: () => tanggalWib(-1),   sampai: () => tanggalWib(-1) },
  { label: '7 hari',   dari: () => tanggalWib(-6),   sampai: () => tanggalWib() },
  { label: '30 hari',  dari: () => tanggalWib(-29),  sampai: () => tanggalWib() },
  { label: 'Bulan ini', dari: () => tanggalWib().slice(0, 8) + '01', sampai: () => tanggalWib() },
  { label: 'Semua',    dari: () => '2020-01-01',     sampai: () => tanggalWib() },
]

/** Sisa waktu sampai tenggat kirim, dari sudut pandang orang yang mengepak.
 *  Lewat tenggat jauh lebih penting daripada "2 hari lagi", jadi keduanya
 *  dibedakan warnanya, bukan hanya teksnya. */
function tenggat(iso: string | null | undefined): { teks: string; cls: string } | null {
  if (!iso) return null
  const jam = (new Date(iso).getTime() - Date.now()) / 3600_000
  if (jam < 0) return { teks: 'LEWAT', cls: 'text-danger font-medium' }
  if (jam < 24) return { teks: `${Math.floor(jam)} jam lagi`, cls: 'text-danger font-medium' }
  if (jam < 72) return { teks: `${Math.floor(jam / 24)} hari lagi`, cls: 'text-warning font-medium' }
  return { teks: `${Math.floor(jam / 24)} hari lagi`, cls: 'text-ink-3' }
}

function fmtTanggal(iso: string): string {
  return new Date(iso).toLocaleDateString('id-ID', {
    day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Asia/Jakarta',
  })
}

function fmtWaktu(iso: string | null): string {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('id-ID', {
    day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit',
    timeZone: 'Asia/Jakarta',
  })
}

function LabaPesanan({ i }: { i: { laba?: number | null; laba_dasar?: 'settlement' | 'estimasi' | 'retur' | null } }) {
  if (i.laba == null) return null
  return (
    <div
      className={`mt-0.5 text-[11px] tabular-nums ${i.laba >= 0 ? 'text-success' : 'text-danger'}`}
      title={i.laba_dasar === 'settlement'
        ? 'Uang yang benar-benar cair dikurangi HPP'
        : i.laba_dasar === 'retur'
          ? 'Diretur: barang kembali, yang hilang hanya potongan yang ditahan marketplace'
          : 'Perkiraan: nilai pesanan dikurangi fee rata-rata marketplace dan HPP. Fee affiliate belum tentu terhitung.'}
    >
      laba {i.laba_dasar === 'estimasi' ? '≈ ' : ''}{fmtRp(i.laba)}
    </div>
  )
}

export default function PesananPage() {
  const [marketplace, setMarketplace] = useState('')
  const [status, setStatus] = useState<StatusPesanan | ''>('')
  const [cari, setCari] = useState('')
  const [q, setQ] = useState('')
  const [dari, setDari] = useState(tanggalWib(-29))
  const [sampai, setSampai] = useState(tanggalWib())
  const [page, setPage] = useState(1)
  const [kurir, setKurir] = useState('')
  const [pembayaran, setPembayaran] = useState('')
  const [tahap, setTahap] = useState('')
  const [batal, setBatal] = useState('')
  const [jenis, setJenis] = useState('')
  const [filterBuka, setFilterBuka] = useState(false)
  const [tampilHP, setTampilHP] = useState(20)
  useEffect(() => { setTampilHP(20) }, [page, q, marketplace, dari, sampai, kurir, pembayaran, tahap, batal, jenis])
  const [cetakFilter, setCetakFilter] = useState<'' | 'belum' | 'sudah'>('')
  const resi = useResi()
  const bisaAtur = useAuthStore((st) => st.user?.role === 'superadmin')
  const qc = useQueryClient()
  const [atur, setAtur] = useState<{ marketplace: MarketplaceResi; packageId: string; shopId?: string } | null>(null)
  // Paket (package_id) yang dipilih untuk dicetak. Dipilih per baris atau sekaligus;
  // tidak ikut hilang saat pindah halaman supaya bisa memilih dari beberapa halaman.
  const [pilih, setPilih] = useState<Set<string>>(new Set())
  const [aturMassal, setAturMassal] = useState(false)

  // Pencarian ditunda sebentar supaya tidak menembak API tiap ketukan.
  useEffect(() => {
    const t = setTimeout(() => { setQ(cari.trim()); setPage(1) }, 350)
    return () => clearTimeout(t)
  }, [cari])

  const { data, isLoading, isFetching } = useQuery({
    queryKey: ['pesanan', marketplace, status, q, dari, sampai, kurir, pembayaran, tahap, batal, jenis, page],
    queryFn: () => getPesanan({ marketplace, status, q, dari, sampai, kurir, pembayaran, tahap, batal, jenis, page }).then((r) => r.data),
    placeholderData: keepPreviousData,
  })

  const semuaItems = data?.items ?? []
  // Filter status cetak hanya menyaring baris yang tampil; baris tanpa resi siap cetak disembunyikan.
  const items = cetakFilter === ''
    ? semuaItems
    : semuaItems.filter((i) => {
        const p = resi.petaResi.get(kunciResi(i))?.package_id
        return !!p && (cetakFilter === 'sudah') === resi.dicetak.has(p)
      })
  const total = data?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / (data?.page_size ?? 100)))
  const banyakToko = new Set(items.map((i) => `${i.marketplace}:${i.shop_id ?? ''}`)).size >
    new Set(items.map((i) => i.marketplace)).size
  const semuaStatus = Object.values(data?.per_status ?? {}).reduce((a, b) => a + b, 0)
  const tertunda = data?.tertunda_luar_rentang?.total ?? 0
  const paling = data?.tertunda_luar_rentang?.paling_lama ?? null
  const r = data?.ringkas

  const pkgBaris = (i: { order_id: string; marketplace: string }) => resi.petaResi.get(kunciResi(i))
  const bisaDipilih = items.map((i) => pkgBaris(i)).filter((r) => r?.package_id) as NonNullable<ReturnType<typeof pkgBaris>>[]
  const semuaTerpilih = bisaDipilih.length > 0 && bisaDipilih.every((r) => pilih.has(r.package_id!))
  const ubahPilih = (ids: string[], nyala: boolean) =>
    setPilih((prev) => { const n = new Set(prev); ids.forEach((id) => (nyala ? n.add(id) : n.delete(id))); return n })
  const belumDiatur = bisaAtur ? items.flatMap((i) => {
    const b = resi.petaBelumDiatur.get(kunciResi(i))
    return b?.package_id ? [{ marketplace: b.marketplace, order: i.order_id, packageId: b.package_id, shopId: b.shop_id }] : []
  }) : []
  const belumDiaturTerpilih = belumDiatur.filter((x) => pilih.has(x.packageId))
  // Yang dipilih ikut dicetak walau sudah pernah (cetak ulang); tanpa pilihan, antrean belum dicetak.
  const terpilih = [...resi.petaResi.values()].filter((d) => d.package_id && pilih.has(d.package_id))

  const [buka, setBuka] = useState<Set<string>>(new Set())
  const bukaTutup = (key: string) => (e: { target: EventTarget }) => {
    if ((e.target as HTMLElement).closest('button,input,a,label')) return
    setBuka((b) => { const n = new Set(b); if (n.has(key)) n.delete(key); else n.add(key); return n })
  }

  function KotakPilih({ i }: { i: { order_id: string; marketplace: string } }) {
    const r = pkgBaris(i) ?? (bisaAtur ? resi.petaBelumDiatur.get(kunciResi(i)) : undefined)
    if (!r?.package_id) {
      const alasan = 'Belum bisa dicetak: pengiriman belum diatur, atau paket sudah dijemput'
      return <input type="checkbox" disabled title={alasan} className="h-4 w-4 cursor-not-allowed opacity-30" aria-label={alasan} />
    }
    return (
      <input
        type="checkbox"
        checked={pilih.has(r.package_id)}
        onChange={(e) => ubahPilih([r.package_id!], e.target.checked)}
        className="h-4 w-4 accent-[rgb(var(--accent))]"
        aria-label={`Pilih resi ${i.order_id}`}
      />
    )
  }

  function TombolResi({ i, kecil }: { i: { order_id: string; marketplace: string }; kecil?: boolean }) {
    const r = resi.petaResi.get(kunciResi(i))
    const belum = bisaAtur ? resi.petaBelumDiatur.get(kunciResi(i)) : undefined
    if (!r?.package_id && belum?.package_id) {
      return (
        <button
          onClick={() => setAtur({ marketplace: belum.marketplace, packageId: belum.package_id!, shopId: belum.shop_id })}
          className={kecil
            ? 'mt-2.5 w-full rounded-[10px] border border-warning/40 bg-warning-bg py-2.5 text-sm font-medium text-warning'
            : 'mt-1.5 rounded-[8px] border border-warning/40 bg-warning-bg px-2.5 py-1 text-xs text-warning'}
        >
          Atur pengiriman
        </button>
      )
    }
    if (!r?.package_id) return null
    const c = r.cetak
    return (
      <div className={kecil ? 'mt-2.5' : 'mt-1.5'}>
        <button
          disabled={resi.sedang !== null}
          onClick={() => resi.cetak([r])}
          className={kecil
            ? 'flex w-full items-center justify-center gap-2 rounded-[10px] bg-ink py-2.5 text-sm font-medium text-bg disabled:opacity-40'
            : 'flex items-center gap-1.5 rounded-[8px] bg-bg-3 px-2.5 py-1 text-xs text-ink-2 hover:text-ink disabled:opacity-40'}
        >
          {c ? <Check size={13} /> : <Printer size={13} />}
          {resi.sedang === r.package_id ? 'Mengambil…' : c ? 'Cetak ulang' : 'Cetak resi'}
        </button>
        {c && (
          <div className="mt-1 text-[11px] text-ink-3">
            Dicetak {c.jumlah}×{c.terakhir_at ? ` · ${new Date(c.terakhir_at).toLocaleString('id-ID', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })}` : ''}{c.oleh ? ` · ${c.oleh}` : ''}
            {' · '}
            <button onClick={() => resi.batalCetak(r)} className="text-accent underline underline-offset-2">
              tidak tercetak?
            </button>
          </div>
        )}
      </div>
    )
  }

  const gantiFilter = <T,>(set: (v: T) => void) => (v: T) => { set(v); setPage(1) }

  return (
    <div className="w-full space-y-5 px-4 py-6 sm:px-6 lg:px-8">
      <div className="hidden md:block">
        <h1 className="text-xl font-medium text-ink">Pesanan</h1>
        <p className="mt-1 max-w-2xl text-sm text-ink-3">Resi bisa diatur dan dicetak dari baris pesanan.</p>
      </div>

      {/* Filter diberi barisnya sendiri, bukan didesak ke kanan judul.
          Di layar lebar pun isinya membungkus ke baris kedua dan berhenti
          sejajar dengan apa pun, sehingga halaman terbaca berantakan tepat
          di bagian yang paling sering disentuh. */}
      <div className="flex flex-wrap items-center gap-2.5 rounded-xl border border-border bg-bg-2 p-3">
        <input
          value={cari}
          onChange={(e) => setCari(e.target.value)}
          placeholder="Cari"
          className="min-w-0 flex-1 rounded-[10px] border border-border-2 bg-bg px-3.5 py-2 text-base text-ink sm:max-w-[320px] sm:text-sm"
        />
        <button
          onClick={() => setFilterBuka((x) => !x)}
          className="flex items-center gap-1.5 rounded-[10px] border border-border bg-bg-3 px-3 py-2 text-sm text-ink-2 md:hidden"
        >
          <SlidersHorizontal size={15} /> Filter
          {[marketplace, jenis, pembayaran, kurir, cetakFilter].filter(Boolean).length > 0 && (
            <span className="rounded-[6px] bg-accent px-1.5 text-[11px] text-white">
              {[marketplace, jenis, pembayaran, kurir, cetakFilter].filter(Boolean).length}
            </span>
          )}
        </button>
        <div className={`${filterBuka ? 'grid' : 'hidden'} w-full grid-cols-2 gap-2 md:contents [&>select]:w-full md:[&>select]:w-auto`}>
        <MarketplaceSwitcher value={marketplace} onChange={gantiFilter(setMarketplace)} />
        <select
          value={jenis}
          onChange={(e) => gantiFilter(setJenis)(e.target.value)}
          className="rounded-[10px] border border-border-2 bg-bg px-2.5 py-2 text-sm text-ink"
          aria-label="Jenis pesanan"
        >
          <option value="">Ready &amp; pre-order</option>
          <option value="ready">Ready stock</option>
          <option value="preorder">Pre-order</option>
        </select>
        <select
          value={pembayaran}
          onChange={(e) => gantiFilter(setPembayaran)(e.target.value)}
          className="rounded-[10px] border border-border-2 bg-bg px-2.5 py-2 text-sm text-ink"
          aria-label="Pembayaran"
        >
          <option value="">Semua pembayaran</option>
          <option value="cod">COD</option>
          <option value="non_cod">Non-COD</option>
        </select>
        {(data?.opsi?.kurir?.length ?? 0) > 0 && (
          <select
            value={kurir}
            onChange={(e) => gantiFilter(setKurir)(e.target.value)}
            className="rounded-[10px] border border-border-2 bg-bg px-2.5 py-2 text-sm text-ink"
            aria-label="Ekspedisi"
          >
            <option value="">Semua ekspedisi</option>
            {data!.opsi!.kurir.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
        )}
        {(resi.data?.siap_cetak ?? 0) > 0 && (
          <select
            value={cetakFilter}
            onChange={(e) => setCetakFilter(e.target.value as '' | 'belum' | 'sudah')}
            className="rounded-[10px] border border-border-2 bg-bg px-2.5 py-2 text-sm text-ink"
            aria-label="Status cetak"
          >
            <option value="">Semua status cetak</option>
            <option value="belum">Resi belum dicetak</option>
            <option value="sudah">Resi sudah dicetak</option>
          </select>
        )}
        <div className="col-span-2 md:col-auto">
          <RentangTanggal
            dari={dari}
            sampai={sampai}
            pintasan={RENTANG}
            onChange={(d, e) => { setDari(d); setSampai(e); setPage(1) }}
          />
        </div>
        {/* Pintasan rentang. Bawaannya TETAP 30 hari, bukan "hari ini":
            halaman ini juga antrean kerja, dan pesanan kemarin yang belum
            dikirim justru yang paling perlu dilihat, di prod 136 dari 181
            "perlu diproses" berasal dari kemarin, semuanya hilang kalau
            bawaannya hari ini saja. */}
        {isFetching && <span className="text-xs text-ink-3">memuat…</span>}
        </div>
      </div>

      {/* KPI ditaruh SETELAH judul dan filter, bukan sebelumnya. Angka ini
          mengikuti filter yang aktif, jadi menaruhnya di atas filter membuat
          halaman seperti dimulai di tengah, angka besar muncul sebelum
          pembacanya tahu angka itu tentang rentang dan kanal yang mana. */}
      <div className="flex items-baseline justify-between gap-3 px-1 md:hidden">
        <div className="text-xl font-medium tabular-nums text-ink">{fmtRp(r?.nilai_aktif ?? 0)}</div>
        <div className="text-xs text-ink-3">{fmtNum(r?.order_aktif ?? 0)} pesanan</div>
      </div>
      {tertunda > 0 && (
        <button
          onClick={() => { if (paling) { setDari(paling.slice(0, 10)); setPage(1) } }}
          className="-mt-2 px-1 text-left text-xs font-medium text-danger md:hidden"
        >
          + {fmtNum(tertunda)} perlu diproses di luar rentang tanggal
        </button>
      )}
      <div className="hidden grid-cols-2 gap-2 sm:gap-3 md:grid xl:grid-cols-4">
        <div className="rounded-xl border border-border bg-bg-2 p-3 sm:p-5">
          <div className="text-xs text-ink-3">Nilai pesanan</div>
          <div className="mt-1 text-lg font-medium sm:mt-1.5 sm:text-2xl tabular-nums text-ink">
            {fmtRp(r?.nilai_aktif ?? 0)}
          </div>
          <div className="mt-1 text-xs text-ink-3">
            {fmtNum(r?.order_aktif ?? 0)} pesanan · {fmtNum(r?.qty_aktif ?? 0)} item
          </div>
        </div>

        <div className="rounded-xl border border-border bg-bg-2 p-3 sm:p-5">
          <div className="text-xs text-ink-3">Perlu diproses</div>
          <div className="mt-1 text-lg font-medium sm:mt-1.5 sm:text-2xl tabular-nums text-warning">
            {fmtNum(data?.per_status?.diproses ?? 0)}
          </div>
          <div className="mt-1 text-xs text-ink-3">
            {fmtRp(data?.nilai_per_status?.diproses ?? 0)} menunggu dikirim
          </div>
          {/* Pesanan yang masih menunggu tindakan tapi jatuh di luar rentang
              tanggal tidak boleh diam-diam hilang: pesanan nyangkut dari bulan
              lalu justru yang paling perlu dikerjakan, dan di rentang bawaan
              (30 hari) ia tidak terlihat sama sekali. */}
          {tertunda > 0 && (
            <button
              onClick={() => { if (paling) { setDari(paling.slice(0, 10)); setPage(1) } }}
              className="mt-2 text-left text-xs font-medium text-danger hover:underline"
            >
              + {fmtNum(tertunda)} lagi di luar rentang
              {paling && <span className="font-normal"> · sejak {fmtTanggal(paling)}</span>}
            </button>
          )}
        </div>

        <div className="rounded-xl border border-border bg-bg-2 p-3 sm:p-5">
          <div className="text-xs text-ink-3">Sedang dikirim</div>
          <div className="mt-1 text-lg font-medium sm:mt-1.5 sm:text-2xl tabular-nums text-ink">
            {fmtNum(data?.per_status?.dikirim ?? 0)}
          </div>
          <div className="mt-1 text-xs text-ink-3">
            {fmtRp(data?.nilai_per_status?.dikirim ?? 0)} dalam perjalanan
          </div>
        </div>

        <div className="rounded-xl border border-border bg-bg-2 p-3 sm:p-5">
          <div className="text-xs text-ink-3">Dibatalkan</div>
          <div className={`mt-1 text-lg font-medium sm:mt-1.5 sm:text-2xl tabular-nums ${
            (r?.order_batal ?? 0) > 0 ? 'text-danger' : 'text-ink-2'}`}>
            {fmtNum(r?.order_batal ?? 0)}
          </div>
          <div className="mt-1 text-xs text-ink-3">
            {fmtRp(r?.nilai_batal ?? 0)}<span className="hidden sm:inline"> · tidak dihitung dalam nilai pesanan</span>
          </div>
        </div>
      </div>

      {(resi.data?.status === 'ok' || resi.isLoading) && (
        <div className="flex flex-row items-center justify-between gap-2 rounded-xl border border-border bg-bg-2 p-3">
          <div className="text-sm text-ink-2">
            <span className="hidden font-medium text-ink md:inline">Resi{' '}</span>
            {resi.isLoading ? 'memuat…' : (
              <>
                <span className="tabular-nums">{fmtNum(resi.belumDicetak.length)}</span> belum dicetak
                <span className="text-ink-3"> dari {fmtNum(resi.data?.siap_cetak ?? 0)} siap cetak</span>
                {resi.data?.per_marketplace && (
                  <span className="hidden text-ink-3 lg:inline">
                    {' ('}{(['tiktok', 'shopee', 'lazada'] as const)
                      .filter((m) => resi.data!.per_marketplace![m].siap_cetak > 0)
                      .map((m) => `${LABEL_MP[m]} ${resi.data!.per_marketplace![m].siap_cetak}`).join(' · ')}{')'}
                  </span>
                )}
                {(resi.data?.belum_diatur ?? 0) > 0 && (
                  <span className="hidden text-ink-3 md:inline"> · {fmtNum(resi.data!.belum_diatur)} belum diatur pengirimannya{bisaAtur ? ', pilih lalu "Atur pengiriman"' : ' (diatur superadmin)'}</span>
                )}
              </>
            )}
            {resi.tokoGagal.length > 0 && (
              <div className="text-xs text-danger">Resi {resi.tokoGagal.map((t) => t.toko).join(', ')} tidak terbaca.</div>
            )}
          </div>
          <div className="flex gap-2">
            <button
              onClick={() => { setTahap('menunggu_pickup'); gantiFilter(setStatus)('diproses') }}
              className="hidden whitespace-nowrap rounded-[10px] border border-border bg-bg-3 px-3 py-2 text-sm text-ink-2 hover:text-ink md:block"
            >
              Tampilkan yang siap cetak
            </button>
            {terpilih.length > 0 ? (
              <button
                disabled={resi.sedang !== null}
                onClick={async () => {
                  if (await resi.cetak(terpilih)) ubahPilih(terpilih.map((t) => t.package_id!), false)
                }}
                className="flex items-center gap-2 whitespace-nowrap rounded-[10px] bg-ink px-3.5 py-2 text-sm font-medium text-bg disabled:opacity-40"
              >
                <Printer size={15} /> {resi.sedang === 'massal' ? 'Menyiapkan PDF…' : `Cetak ${fmtNum(terpilih.length)} terpilih`}
                <span className="hidden md:inline">(1 PDF)</span>
              </button>
            ) : (
              <button
                disabled={!resi.belumDicetak[0] || resi.sedang !== null}
                onClick={() => resi.cetak(resi.belumDicetak.slice(0, 1))}
                className="flex items-center gap-2 whitespace-nowrap rounded-[10px] bg-ink px-3.5 py-2 text-sm font-medium text-bg disabled:opacity-40"
              >
                <Printer size={15} /> Cetak berikutnya<span className="hidden md:inline"> ({fmtNum(resi.belumDicetak.length)} tersisa)</span><span className="md:hidden"> ({fmtNum(resi.belumDicetak.length)})</span>
              </button>
            )}
          </div>
        </div>
      )}

      {items.length > 0 && (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-bg-2 px-3 py-2 text-sm text-ink-2">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={semuaTerpilih}
              disabled={bisaDipilih.length === 0}
              onChange={(e) => ubahPilih(bisaDipilih.map((r) => r.package_id!), e.target.checked)}
              className="h-4 w-4 accent-[rgb(var(--accent))]"
            />
            Pilih semua siap cetak <span className="text-ink-3">({fmtNum(bisaDipilih.length)})</span>
          </label>
          {belumDiatur.length > 0 && (
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={belumDiatur.every((x) => pilih.has(x.packageId))}
                onChange={(e) => ubahPilih(belumDiatur.map((x) => x.packageId), e.target.checked)}
                className="h-4 w-4 accent-[rgb(var(--accent))]"
              />
              Pilih semua yang belum diatur ({fmtNum(belumDiatur.length)})
            </label>
          )}
          {pilih.size > 0 && (
            <>
              <span className="font-medium text-ink">{fmtNum(pilih.size)} dipilih</span>
              <button onClick={() => setPilih(new Set())} className="text-xs text-accent underline underline-offset-2">Kosongkan pilihan</button>
            </>
          )}
          {belumDiaturTerpilih.length > 0 && (
            <button
              onClick={() => setAturMassal(true)}
              className="rounded-[10px] border border-warning/40 bg-warning-bg px-3 py-1.5 text-sm font-medium text-warning"
            >
              Atur pengiriman {fmtNum(belumDiaturTerpilih.length)} paket
            </button>
          )}
          <span className="hidden text-xs text-ink-3 md:inline">Tip: cari produk/SKU di kolom cari, lalu pilih semua, hanya yang dipilih yang diproses.</span>
        </div>
      )}

      <div className="tabbar !gap-2 md:!flex-wrap">
        <button
          onClick={() => { setTahap(''); setBatal(''); gantiFilter(setStatus)('') }}
          className={`rounded-[6px] border px-3 py-1.5 text-xs transition-colors ${
            status === '' ? 'border-accent bg-accent text-white' : 'border-border bg-bg-2 text-ink-2 hover:text-ink'
          }`}
        >
          Semua <span className="tabular-nums">{fmtNum(semuaStatus)}</span>
        </button>
        {STATUS.filter((s) => s.key !== 'lainnya' || (data?.per_status?.lainnya ?? 0) > 0).map((s) => (
          <button
            key={s.key}
            onClick={() => { setTahap(''); setBatal(''); gantiFilter(setStatus)(s.key) }}
            className={`rounded-[6px] border px-3 py-1.5 text-xs transition-colors ${
              status === s.key ? 'border-accent bg-accent text-white' : 'border-border bg-bg-2 text-ink-2 hover:text-ink'
            }`}
          >
            {s.label} <span className="tabular-nums">{fmtNum(data?.per_status?.[s.key] ?? 0)}</span>
          </button>
        ))}
      </div>

      {status === 'diproses' && data?.per_tahap && (
        <div className="tabbar !gap-2 !items-center pl-1 text-xs md:!flex-wrap">
          <span className="text-ink-3">Tahap:</span>
          {([
            ['', 'Semua diproses', (data.per_tahap.belum_diatur + data.per_tahap.menunggu_pickup)],
            ['belum_diatur', 'Belum diatur pengirimannya', data.per_tahap.belum_diatur],
            ['menunggu_pickup', 'Menunggu pengambilan kurir', data.per_tahap.menunggu_pickup],
          ] as const).map(([k, l, n]) => (
            <button
              key={k}
              onClick={() => gantiFilter(setTahap)(k)}
              className={`rounded-[6px] border px-3 py-1 transition-colors ${
                tahap === k ? 'border-accent bg-accent/10 text-accent' : 'border-border bg-bg-2 text-ink-2 hover:text-ink'
              }`}
            >
              {l} <span className="tabular-nums">{fmtNum(n)}</span>
            </button>
          ))}
        </div>
      )}

      {status === 'dibatalkan' && data?.per_batal && (
        <div className="tabbar !gap-2 !items-center pl-1 text-xs md:!flex-wrap">
          <span className="text-ink-3">Alasan:</span>
          {([
            ['', 'Semua dibatalkan', Object.values(data.per_batal).reduce((a, b) => a + b, 0)],
            ['gagal_kirim', 'Pengantaran gagal', data.per_batal.gagal_kirim],
            ['telat_bayar', 'Pembeli telat bayar', data.per_batal.telat_bayar],
            ['penjual', 'Dibatalkan penjual', data.per_batal.penjual ?? 0],
            ['pembeli', 'Dibatalkan pembeli', data.per_batal.pembeli],
            ['lainnya', 'Lainnya', data.per_batal.lainnya],
          ] as const).filter(([k, , n]) => k === '' || n > 0).map(([k, l, n]) => (
            <button
              key={k}
              onClick={() => gantiFilter(setBatal)(k)}
              className={`rounded-[6px] border px-3 py-1 transition-colors ${
                batal === k ? 'border-accent bg-accent/10 text-accent' : 'border-border bg-bg-2 text-ink-2 hover:text-ink'
              }`}
              title={k === 'gagal_kirim' ? 'Barang sudah dikirim lalu kembali, catat di Stok → Stok Gudang → Retur masuk saat tiba'
                : k === 'penjual' ? 'Batal oleh toko (mis. stok habis). Terlalu sering → TikTok menonaktifkan produknya' : undefined}
            >
              {l} <span className="tabular-nums">{fmtNum(n)}</span>
            </button>
          ))}
        </div>
      )}

      <div className="rounded-xl border border-border bg-bg-2 p-3 sm:p-5">
        {isLoading && <div className="text-sm text-ink-3">Memuat…</div>}

        {!isLoading && items.length === 0 && (
          <div className="text-sm text-ink-3">Tidak ada pesanan untuk filter ini.</div>
        )}

        {items.length > 0 && (
          <div className={`space-y-2.5 md:hidden ${isFetching ? 'opacity-60' : ''}`}>
            {items.slice(0, tampilHP).map((i) => {
              const st = STATUS_MAP[i.status]
              const key = `${i.marketplace}:${i.order_id}`
              const terbuka = buka.has(key)
              return (
                <div key={key} onClick={bukaTutup(key)} className="rounded-xl border border-border bg-bg-3/40 p-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="mr-1 pt-0.5"><KotakPilih i={i} /></div>
                    <div className="min-w-0 flex-1">
                      <div className="text-[11px] text-ink-3">
                        {LABEL_MP[i.marketplace] ?? i.marketplace}
                        {banyakToko && i.toko ? ` · ${i.toko}` : ''} · {fmtWaktu(i.waktu)}
                        {i.fake && <span className="ml-1 text-danger">fake</span>}
                      </div>
                      <div className="truncate font-mono text-xs text-ink-2">{i.order_id}</div>
                    </div>
                    <span className={`shrink-0 text-xs font-medium ${st?.cls ?? 'text-ink-3'}`}>
                      {st?.label ?? i.status}
                      {i.pre_order && <span className="ml-1.5 rounded-[6px] bg-warning-bg px-1.5 py-0.5 text-[11px] text-warning">Pre-order</span>}
                    </span>
                  </div>
                  <div className="mt-2 flex items-center gap-3">
                    <FotoSku id={i.foto} />
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-sm text-ink-2">{i.produk ?? i.sku ?? '—'}</div>
                      <div className="text-[11px] text-ink-3">
                        {fmtNum(i.qty)} pcs{i.jumlah_produk > 1 ? ` · ${i.jumlah_produk} produk` : ''}
                      </div>
                    </div>
                    <div className="shrink-0 text-right text-sm font-medium tabular-nums text-ink">{fmtRp(i.net_sales)}<LabaPesanan i={i} /></div>
                    <ChevronDown size={16} className={`shrink-0 text-ink-3 transition-transform ${terbuka ? 'rotate-180' : ''}`} />
                  </div>
                  {terbuka && <div className="mt-3 border-t border-border pt-3"><DetailPesanan marketplace={i.marketplace} orderId={i.order_id} /></div>}
                  <TombolResi i={i} kecil />
                  {!terbuka && (i.resi || i.kurir) && (
                    <div className="mt-2 border-t border-border pt-2 text-[11px] text-ink-3">
                      <span className="font-mono text-ink-2">{i.resi ?? '—'}</span>
                      {i.kurir ? ` · ${i.kurir}` : ''}
                      {i.sampai_at
                        ? ` · sampai ${fmtWaktu(i.sampai_at)}`
                        : i.dikirim_at ? ` · dikirim ${fmtWaktu(i.dikirim_at)}` : ''}
                    </div>
                  )}
                </div>
              )
            })}
            {items.length > tampilHP && (
              <button onClick={() => setTampilHP((n) => n + 20)} className="w-full rounded-xl border border-border bg-bg-2 py-3 text-sm text-ink-2">
                Muat lagi ({fmtNum(items.length - tampilHP)} tersisa)
              </button>
            )}
          </div>
        )}

        {items.length > 0 && (
          <div className={`hidden overflow-x-auto md:block ${isFetching ? 'opacity-60' : ''}`}>
            <table className="w-full min-w-[880px] text-sm">
              <thead>
                <tr className="text-left text-xs text-ink-3">
                  <th className="w-6 pb-2 pr-2 font-normal" />
                  <th className="pb-2 pr-4 font-normal">Waktu</th>
                  <th className="pb-2 pr-4 font-normal">Pesanan</th>
                  <th className="pb-2 pr-4 font-normal">Produk</th>
                  <th className="pb-2 pr-4 text-right font-normal">Nilai</th>
                  <th className="pb-2 pr-4 font-normal">Status</th>
                  <th className="pb-2 pr-4 font-normal">Batas kirim</th>
                  <th className="pb-2 pr-4 font-normal">Pengiriman</th>
                  <th className="w-6 pb-2 font-normal" />
                </tr>
              </thead>
              <tbody>
                {items.map((i) => {
                  const st = STATUS_MAP[i.status]
                  const key = `${i.marketplace}:${i.order_id}`
                  const terbuka = buka.has(key)
                  return (
                    <Fragment key={key}>
                    <tr onClick={bukaTutup(key)} className="cursor-pointer border-t border-border align-top hover:bg-bg-3/30">
                      <td className="py-3 pr-2"><KotakPilih i={i} /></td>
                      <td className="whitespace-nowrap py-2.5 pr-4 text-xs text-ink-3">{fmtWaktu(i.waktu)}</td>
                      <td className="py-2.5 pr-4">
                        <div className="font-mono text-xs text-ink-2">{i.order_id}</div>
                        <div className="mt-0.5 text-[11px] text-ink-3">
                          {LABEL_MP[i.marketplace] ?? i.marketplace}
                          {banyakToko && i.toko ? ` · ${i.toko}` : ''}
                          {i.fake && <span className="ml-1.5 text-danger">fake</span>}
                        </div>
                      </td>
                      <td className="py-2.5 pr-4">
                        <div className="flex items-center gap-2.5">
                          <FotoSku id={i.foto} ukuran={40} />
                          <div className="min-w-0">
                            <div className="max-w-[240px] truncate text-ink-2" title={i.produk ?? ''}>
                              {i.produk ?? i.sku ?? '—'}
                            </div>
                            <div className="mt-0.5 text-[11px] text-ink-3">
                              {fmtNum(i.qty)} pcs
                              {i.jumlah_produk > 1 ? ` · ${i.jumlah_produk} produk` : ''}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="whitespace-nowrap py-2.5 pr-4 text-right tabular-nums text-ink">
                        {fmtRp(i.net_sales)}
                        <LabaPesanan i={i} />
                      </td>
                      <td className="py-2.5 pr-4">
                        <div className={`text-xs font-medium ${st?.cls ?? 'text-ink-3'}`}>{st?.label ?? i.status}</div>
                        {i.pre_order && <span className="mt-0.5 inline-block rounded-[6px] bg-warning-bg px-1.5 py-0.5 text-[11px] font-medium text-warning">Pre-order</span>}
                        {i.status_asli && (
                          <div className="mt-0.5 text-[11px] text-ink-3">{i.status_asli}</div>
                        )}
                      </td>
                      {/* Tenggat kirim. Untuk pesanan yang sudah berangkat
                          angka ini tidak lagi menuntut apa pun, jadi tidak
                          ditampilkan, kolom yang penuh angka tak terpakai
                          melatih mata untuk mengabaikannya. */}
                      <td className="whitespace-nowrap py-2.5 pr-4 text-xs">
                        {(() => {
                          const t = (i.status === 'diproses' || i.status === 'belum_bayar')
                            ? tenggat(i.batas_kirim) : null
                          return t
                            ? <span className={t.cls}>{t.teks}</span>
                            : <span className="text-ink-3">—</span>
                        })()}
                      </td>
                      <td className="py-2.5 pr-4 text-xs">
                        <div className="font-mono text-ink-2">{i.resi ?? '—'}</div>
                        <div className="mt-0.5 text-[11px] text-ink-3">
                          {i.kurir ?? ''}
                          {i.sampai_at
                            ? ` · sampai ${fmtWaktu(i.sampai_at)}`
                            : i.dikirim_at ? ` · dikirim ${fmtWaktu(i.dikirim_at)}` : ''}
                        </div>
                        <TombolResi i={i} />
                      </td>
                      <td className="py-2.5 text-ink-3">
                        <ChevronDown size={16} className={`transition-transform ${terbuka ? 'rotate-180' : ''}`} />
                      </td>
                    </tr>
                    {terbuka && (
                      <tr className="bg-bg-3/30">
                        <td />
                        <td colSpan={8} className="px-1 pb-3 pt-2"><div className="max-w-xl"><DetailPesanan marketplace={i.marketplace} orderId={i.order_id} /></div></td>
                      </tr>
                    )}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}

        {total > 0 && (
          <div className="mt-4 flex items-center justify-between text-xs text-ink-3">
            <span>
              {fmtNum(total)} pesanan · halaman {page} dari {totalPages}
            </span>
            <div className="flex gap-1.5">
              <button
                disabled={page <= 1}
                onClick={() => setPage((p) => p - 1)}
                className="rounded-[8px] border border-border bg-bg-3 p-1.5 text-ink-2 hover:text-ink disabled:opacity-40"
                aria-label="Halaman sebelumnya"
              >
                <ChevronLeft size={14} />
              </button>
              <button
                disabled={page >= totalPages}
                onClick={() => setPage((p) => p + 1)}
                className="rounded-[8px] border border-border bg-bg-3 p-1.5 text-ink-2 hover:text-ink disabled:opacity-40"
                aria-label="Halaman berikutnya"
              >
                <ChevronRight size={14} />
              </button>
            </div>
          </div>
        )}
      </div>
      {atur && (
        <AturPengirimanModal
          marketplace={atur.marketplace}
          packageId={atur.packageId}
          shopId={atur.shopId}
          onTutup={() => setAtur(null)}
          onSelesai={() => {
            setAtur(null)
            qc.invalidateQueries({ queryKey: ['resi-siap-cetak'] })
            qc.invalidateQueries({ queryKey: ['pesanan'] })
          }}
        />
      )}
      {aturMassal && (
        <AturMassalModal
          paket={belumDiaturTerpilih.map((x) => ({ marketplace: x.marketplace, packageId: x.packageId, shopId: x.shopId, order: x.order }))}
          onTutup={() => { setAturMassal(false); setPilih(new Set()) }}
          onSelesai={() => {
            qc.invalidateQueries({ queryKey: ['resi-siap-cetak'] })
            qc.invalidateQueries({ queryKey: ['pesanan'] })
          }}
        />
      )}
    </div>
  )
}
