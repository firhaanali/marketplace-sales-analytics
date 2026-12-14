import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { buatVoucherTikTok, getVoucherPerpanjang, getVoucherRekomendasi, getVoucherTikTokPratinjau, jalankanVoucherPerpanjang, type SegmenVoucher, type StatusAlatVoucher, type TindakanVoucher, type VoucherAktif, type VoucherProduk, type VoucherPerpanjangPratinjau, type VoucherSkema, type VoucherTikTokPratinjau } from '@/api'
import { fmtNum, fmtRp } from '@/utils/formatters'
import { LABEL_MP, MARKETPLACES } from '@/config/marketplace'
import { useAuthStore } from '@/store/authStore'
import { detailGalat } from '@/utils/galat'
import Lapisan from '@/components/ui/Lapisan'
import { Button, useToast } from '@/components/ui'

const SEGMEN: SegmenVoucher[] = ['baru', 'berulang', 'umum']
const NAMA_SEGMEN: Record<SegmenVoucher, string> = { baru: 'Pembeli baru', berulang: 'Pembeli berulang', umum: 'Semua pembeli' }
const TIER = ['premium', 'menengah', 'hemat'] as const
const PERAN: Record<VoucherProduk['peran'], { label: string; warna: string }> = {
  laris: { label: 'Laris', warna: 'text-ink-2' }, normal: { label: 'Normal', warna: 'text-ink-2' },
  lambat: { label: 'Lambat', warna: 'text-ink-2' }, rugi: { label: 'Rugi/impas', warna: 'text-danger' },
  habis: { label: 'Stok habis', warna: 'text-warning' },
}
const pct = (v?: number | null) => v ? `${v.toLocaleString('id-ID', { maximumFractionDigits: 1 })}%` : '—'
const tgl = (v?: string) => v ? new Date(v).toLocaleDateString('id-ID', { day: 'numeric', month: 'short', year: 'numeric' }) : '—'

const GAYA: Record<TindakanVoucher['jenis'], { label: string; cls: string; nomor: string }> = {
  matikan_smart: { label: 'Matikan', cls: 'border-danger/30 bg-danger-bg/40', nomor: 'bg-danger text-white' },
  akhiri:        { label: 'Akhiri',  cls: 'border-danger/30 bg-danger-bg/40', nomor: 'bg-danger text-white' },
  kuota:         { label: 'Batasi',  cls: 'border-warning/30 bg-warning-bg/40', nomor: 'bg-warning text-white' },
  buat:          { label: 'Buat',    cls: 'border-border bg-bg-2', nomor: 'bg-accent text-white' },
}

const CARA_SMART: Record<string, string> = {
  tiktok: 'Seller Center → Smart Growth → matikan voucher otomatis, lalu Pemasaran → Promosi → Kelola promosi Anda → akhiri voucher di atas.',
}
const CARA_GANTI = 'Bila kuota voucher yang sedang berjalan tidak bisa diubah di Seller Center: buat voucher baru dengan pengaturan di bawah, mulai sekarang, lalu akhiri voucher lama.'

function DaftarProduk({ ikut, keluar }: { ikut?: string[]; keluar?: { produk: string; alasan: string }[] }) {
  return <div className="mt-2 flex flex-col gap-1 text-xs sm:flex-row sm:gap-6">
    {!!ikut?.length && <details><summary className="cursor-pointer text-ink-2">Produk diikutkan ({ikut.length})</summary>
      <ul className="mt-1 list-disc space-y-0.5 pl-5 text-ink">{ikut.map(n => <li key={n}>{n}</li>)}</ul></details>}
    {!!keluar?.length && <details><summary className="cursor-pointer text-ink-3">Tidak diikutkan ({keluar.length})</summary>
      <ul className="mt-1 list-disc space-y-0.5 pl-5 text-ink-3">{keluar.map(d => <li key={d.produk}>{d.produk}, {d.alasan}</li>)}</ul></details>}
  </div>
}

function Atur({ label, nilai }: { label: string; nilai: string }) {
  return <div><div className="text-[11px] text-ink-3">{label}</div><div className="font-medium text-ink">{nilai}</div></div>
}

// Voucher kinds the app can create on TikTok (REGULAR coupons for the three priced audiences).
const BISA_DIBUAT_TIKTOK = new Set(['pelanggan_baru', 'pembeli_berulang', 'voucher'])
const UNTUK: Record<VoucherTikTokPratinjau['body']['target_buyer_segment'], string> = {
  NEW: 'Pelanggan baru', REPEAT_CUSTOMERS: 'Pembeli berulang', ALL: 'Semua pembeli',
}
const waktu = (v: string) => new Date(v).toLocaleString('id-ID', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })

function BuatVoucherTikTok({ kode, tier }: { kode: string; tier: string }) {
  const toast = useToast()
  const qc = useQueryClient()
  const [p, setP] = useState<VoucherTikTokPratinjau | null>(null)
  const [sibuk, setSibuk] = useState(false)
  const [galat, setGalat] = useState('')
  const pratinjau = async () => {
    setSibuk(true); setGalat('')
    try { setP((await getVoucherTikTokPratinjau(kode, tier)).data) }
    catch (e) { toast.error(detailGalat(e, 'Pratinjau voucher gagal.')) }
    finally { setSibuk(false) }
  }
  const buat = async () => {
    if (!p) return
    setSibuk(true); setGalat('')
    try {
      const r = (await buatVoucherTikTok(p.konfirmasi)).data
      toast.success(`Voucher "${r.judul}" dibuat di TikTok.`)
      setP(null)
      qc.invalidateQueries({ queryKey: ['voucher-rekomendasi'] })
    } catch (e) { setGalat(detailGalat(e, 'Voucher gagal dibuat.')) }
    finally { setSibuk(false) }
  }
  const b = p?.body
  return <>
    <Button type="button" size="sm" variant="outline" className="mt-3" loading={sibuk && !p} onClick={pratinjau}>Buat di TikTok</Button>
    {p && b && <Lapisan className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" role="dialog" aria-modal="true" aria-labelledby="judul-voucher">
      <div className="max-h-[85vh] w-full max-w-lg overflow-y-auto rounded-xl bg-bg-2 p-5 text-sm text-ink-2 shadow-xl [overflow-wrap:anywhere]">
        <h2 id="judul-voucher" className="text-lg font-semibold text-ink">{b.title}</h2>
        <p className="mt-1 text-xs text-warning">Voucher ini langsung dibuat di toko TikTok. Pratinjau berlaku 5 menit.</p>
        <div className="mt-4 grid grid-cols-2 gap-3">
          <Atur label="Untuk" nilai={UNTUK[b.target_buyer_segment]} />
          <Atur label="Potongan" nilai={b.discount.type === 'AMOUNT_OFF'
            ? fmtRp(Number(b.discount.reduction_amount?.amount ?? 0))
            : `${b.discount.percentage}%, maks ${fmtRp(Number(b.discount.max_discount?.amount ?? 0))}`} />
          <Atur label="Min. belanja" nilai={fmtRp(Number(b.threshold.min_spend.amount))} />
          <Atur label="Kuota" nilai={`${fmtNum(b.usage_limits.total_claim_limit ?? b.usage_limits.redemption_limit ?? 0)}, ${b.usage_limits.single_buyer_claim_limit}× per pembeli`} />
          <Atur label="Berlaku" nilai={`${waktu(p.mulai)} s/d ${waktu(p.selesai)}`} />
          <Atur label="Biaya maks" nilai={fmtRp(p.biaya_maks)} />
        </div>
        {b.discount.type === 'PERCENT_OFF' && Number(b.discount.percentage) < p.pct_saran && <p className="mt-3 text-xs text-ink-3">Saran {pct(p.pct_saran)} dibulatkan ke bawah; TikTok hanya menerima persen bulat.</p>}
        {b.discount.type === 'AMOUNT_OFF' && <p className="mt-3 text-xs text-ink-3">Saran {pct(p.pct_saran)} dari minimal belanja sudah melewati batas potongan, jadi voucher dibuat sebagai potongan tetap.</p>}
        <DaftarProduk ikut={p.produk} />
        {p.tidak_ditemukan.length > 0 && <p className="mt-2 text-xs text-warning">Tidak aktif di TikTok, tidak diikutkan: {p.tidak_ditemukan.join(', ')}</p>}
        {galat && <p role="alert" className="mt-3 text-sm text-danger">{galat}</p>}
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <Button type="button" variant="outline" onClick={() => { setP(null); setGalat('') }} disabled={sibuk}>Batal</Button>
          <Button type="button" variant="danger" onClick={buat} loading={sibuk} disabled={!!galat && galat.startsWith('Hasilnya belum pasti')}>Buat voucher</Button>
        </div>
      </div>
    </Lapisan>}
  </>
}

const PERPANJANG_HARI = 7
const segeraBerakhir = (v: VoucherAktif) => new Date(v.berakhir_at).getTime() - Date.now() < PERPANJANG_HARI * 86_400_000

function PerpanjangVoucher({ v }: { v: VoucherAktif }) {
  const toast = useToast()
  const qc = useQueryClient()
  const [p, setP] = useState<VoucherPerpanjangPratinjau | null>(null)
  const [sibuk, setSibuk] = useState(false)
  const [galat, setGalat] = useState('')
  const buka = async () => {
    setSibuk(true); setGalat('')
    try { setP((await getVoucherPerpanjang(v.id)).data) }
    catch (e) { toast.error(detailGalat(e, 'Voucher lama tidak terbaca.')) }
    finally { setSibuk(false) }
  }
  const jalankan = async () => {
    if (!p) return
    setSibuk(true); setGalat('')
    try {
      const r = (await jalankanVoucherPerpanjang(p.shop_id, p.konfirmasi)).data
      if (r.status === 'ok') toast.success(`"${p.baru.nama}" dibuat, mulai ${waktu(p.baru.mulai)}.`)
      else toast.warning('Voucher dikirim tetapi belum terbaca ulang. Cek di Seller Center sebelum mencoba lagi.')
      setP(null)
      qc.invalidateQueries({ queryKey: ['voucher-rekomendasi'] })
    } catch (e) { setGalat(detailGalat(e, 'Perpanjangan gagal.')) }
    finally { setSibuk(false) }
  }
  const b = p?.baru
  return <>
    <Button type="button" size="sm" variant="outline" loading={sibuk && !p} onClick={buka}>Perpanjang</Button>
    {p && b && <Lapisan className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" role="dialog" aria-modal="true" aria-labelledby="judul-perpanjang">
      <div className="max-h-[85vh] w-full max-w-lg overflow-y-auto rounded-xl bg-bg-2 p-5 text-sm text-ink-2 shadow-xl [overflow-wrap:anywhere]">
        <h2 id="judul-perpanjang" className="text-lg font-semibold text-ink">Perpanjang {p.nama_lama}</h2>
        <p className="mt-1 text-xs text-warning">Salinan voucher ini langsung dibuat di {LABEL_MP[p.marketplace]}. Pratinjau berlaku 5 menit.</p>
        <div className="mt-4 grid grid-cols-2 gap-3">
          <Atur label="Nama baru" nilai={b.kode ? `${b.nama} (${b.kode})` : b.nama} />
          <Atur label="Potongan" nilai={b.potongan} />
          {b.min_belanja != null && <Atur label="Min. belanja" nilai={fmtRp(b.min_belanja)} />}
          {b.kuota != null && <Atur label="Kuota" nilai={`${fmtNum(b.kuota)}${b.per_pembeli ? `, ${b.per_pembeli}× per pembeli` : ''}`} />}
          {b.produk != null && <Atur label="Produk" nilai={fmtNum(b.produk)} />}
          <Atur label="Berlaku" nilai={`${waktu(b.mulai)} s/d ${waktu(b.selesai)}`} />
        </div>
        <p className="mt-3 text-xs text-ink-3">Pengaturan sama dengan voucher lama; mulai tepat setelah voucher lama berakhir ({waktu(p.berakhir_lama)}).</p>
        {galat && <p role="alert" className="mt-3 text-sm text-danger">{galat}</p>}
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <Button type="button" variant="outline" onClick={() => { setP(null); setGalat('') }} disabled={sibuk}>Batal</Button>
          <Button type="button" variant="danger" onClick={jalankan} loading={sibuk} disabled={!!galat && galat.startsWith('Hasilnya belum pasti')}>Perpanjang</Button>
        </div>
      </div>
    </Lapisan>}
  </>
}

function KartuTindakan({ t, i, mp }: { t: TindakanVoucher; i: number; mp: string }) {
  const g = GAYA[t.jenis]
  const superadmin = useAuthStore((s) => s.isSuperAdmin())
  const bisaBuat = mp === 'tiktok' && superadmin && !!t.kode && BISA_DIBUAT_TIKTOK.has(t.kode) && (t.jenis === 'buat' || t.jenis === 'kuota')
  return <div className={`rounded-xl border p-4 text-sm text-ink-2 [overflow-wrap:anywhere] ${g.cls}`}>
    <div className="flex items-start gap-3">
      <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${g.nomor}`}>{i}</span>
      <div className="min-w-0 flex-1">
        <div className="font-semibold text-ink">{t.judul}</div>
        {t.untuk && <div className="text-xs text-ink-3">{t.untuk}{t.ganti ? ' · pengganti voucher yang terlalu besar' : ''}</div>}

        {t.voucher && t.jenis !== 'kuota' && <ul className="mt-2 space-y-1">{t.voucher.map(v =>
          <li key={v.nama} className="flex flex-wrap justify-between gap-x-3"><span>{v.nama}</span>
            <span className="text-danger">{pct(v.pct)} · batas aman {pct(v.batas)}</span></li>)}</ul>}
        {t.jenis === 'matikan_smart' && CARA_SMART[mp] && <div className="mt-2 text-xs text-ink-3">{CARA_SMART[mp]}</div>}

        {t.jenis === 'kuota' && <div className="mt-2 grid grid-cols-2 gap-3 sm:grid-cols-3">
          <Atur label="Kuota per 30 hari" nilai={fmtNum(t.kuota ?? 0)} />
          <Atur label="Potongan sekarang" nilai={pct(t.voucher?.[0]?.pct)} />
        </div>}
        {t.jenis === 'kuota' && !!t.pengaturan?.length && <div className="mt-2 text-xs text-ink-3">{CARA_GANTI}</div>}

        {t.pengaturan?.map(s => <div key={s.tier_label} className="mt-3 rounded-lg bg-bg-3/60 p-3">
          {t.pengaturan!.length > 1 || s.tier_label !== 'Seluruh toko'
            ? <div className="mb-2 text-xs font-medium text-ink-3">Produk {s.tier_label}</div> : null}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            <Atur label="Potongan" nilai={`${pct(s.pct)} ≈ ${fmtRp(s.nominal ?? 0)}`} />
            <Atur label="Min. belanja" nilai={fmtRp(s.min_belanja ?? 0)} />
            <Atur label="Per pembeli" nilai={`${s.batas_per_pembeli ?? 1}×`} />
            <Atur label="Kuota 30 hari" nilai={fmtNum(s.kuota_30hari ?? 0)} />
            <Atur label="Biaya maks" nilai={fmtRp(s.biaya_maks ?? 0)} />
          </div>
          {s.melebihi_anggaran && <div className="mt-2 text-xs text-warning">Kuota minimum 10. Penjualan di marketplace ini masih tipis, jadi total biaya bisa melewati batas anggaran laba; tiap pemakaian tetap menyisakan laba.</div>}
          <DaftarProduk ikut={s.diikutkan} keluar={s.dikeluarkan} />
          {bisaBuat && <BuatVoucherTikTok kode={t.kode!} tier={s.tier_label} />}
        </div>)}
      </div>
    </div>
  </div>
}

type Penilaian = NonNullable<VoucherAktif['penilaian']>
const NILAI: Record<Penilaian, { label: string; cls: string }> = {
  perlu_diperbaiki:  { label: 'Perlu diperbaiki', cls: 'bg-danger-bg text-danger border-danger/30' },
  bisa_ditingkatkan: { label: 'Bisa ditingkatkan', cls: 'bg-warning-bg text-warning border-warning/30' },
  sesuai:            { label: 'Sesuai', cls: 'bg-success-bg text-success border-success/30' },
}
const nilaiVoucher = (v: VoucherAktif): Penilaian => v.penilaian ?? (v.status === 'terlalu_besar' || v.tanpa_batas ? 'perlu_diperbaiki' : 'sesuai')
const statusVoucher = (v: VoucherAktif) => NILAI[nilaiVoucher(v)]

const STATUS_ALAT: Record<StatusAlatVoucher, { label: string; cls: string }> = {
  belum_ada:        { label: 'Belum ada', cls: 'text-accent' },
  perlu_diganti:    { label: 'Perlu diganti', cls: 'text-danger' },
  perlu_diperbaiki: { label: 'Perlu diperbaiki', cls: 'text-danger' },
  sesuai:           { label: 'Sudah sesuai', cls: 'text-success' },
  tidak_disarankan: { label: 'Tidak disarankan', cls: 'text-ink-3' },
  platform:         { label: 'Diatur platform', cls: 'text-ink-3' },
}

function Catatan({ v }: { v: VoucherAktif }) {
  if (!v.catatan?.length) return null
  return <ul className="mt-1 space-y-0.5 text-xs">{v.catatan.map(c => <li key={c.kode} className={c.tingkat === 'perbaiki' ? 'text-danger' : 'text-ink-3'}>
    {c.pesan}
    {!!c.produk?.length && <details className="inline"><summary className="ml-1 inline cursor-pointer text-ink-3 underline">lihat</summary>
      <ul className="mt-1 list-disc space-y-0.5 pl-5 text-ink-2">{c.produk.map(p => typeof p === 'string'
        ? <li key={p}>{p}</li> : <li key={p.produk}>{p.produk}, {p.alasan}</li>)}</ul></details>}
  </li>)}</ul>
}

function KartuSkema({ s }: { s: VoucherSkema }) {
  return <div className="rounded-lg border border-border bg-bg-3 p-3 text-xs text-ink-2 [overflow-wrap:anywhere]">
    <div className="font-semibold text-ink">{NAMA_SEGMEN[s.segmen]}</div>
    {s.pct === 0 ? <div className="mt-1 text-warning">Tidak ada angka aman</div> : <>
      <div className="mt-1 text-sm font-semibold text-ink">{pct(s.pct)} ≈ {fmtRp(s.nominal ?? 0)}</div>
      <div>min {fmtRp(s.min_belanja ?? 0)} · {s.batas_per_pembeli}× · kuota {fmtNum(s.kuota_30hari ?? 0)}</div>
    </>}
    <DaftarProduk ikut={s.pct === 0 ? [] : s.diikutkan} keluar={s.dikeluarkan} />
  </div>
}

export default function RekomendasiVoucher() {
  const [mp, setMp] = useState('tiktok')
  const { data, isLoading, isError } = useQuery({
    queryKey: ['voucher-rekomendasi', mp], queryFn: () => getVoucherRekomendasi(mp).then(r => r.data), staleTime: 60_000,
  })
  const [saring, setSaring] = useState<'semua' | Penilaian>('semua')
  const namaAlat = Object.fromEntries((data?.alat ?? []).map(a => [a.kode, a.nama]))
  const tindakan = data?.tindakan ?? []
  const aktif = (data?.voucher_aktif ?? []).filter(v => saring === 'semua' || nilaiVoucher(v) === saring)
  const hitung = (n: Penilaian) => (data?.voucher_aktif ?? []).filter(v => nilaiVoucher(v) === n).length
  const alatLain = (data?.alat ?? []).filter(a => a.status && !['belum_ada', 'perlu_diganti'].includes(a.status))
  const perluDibuat = (data?.ringkasan?.alat.belum_ada ?? 0) + (data?.ringkasan?.alat.perlu_diganti ?? 0)
  const superadmin = useAuthStore((s) => s.isSuperAdmin())
  const bisaPerpanjang = (v: VoucherAktif) => superadmin && !v.smart && segeraBerakhir(v)

  return <div className="w-full space-y-5 px-4 py-6 sm:px-6 lg:px-8">
    <div>
      <h1 className="text-2xl font-semibold text-ink">Rekomendasi Voucher</h1>
      <div className="mt-3 flex flex-wrap gap-2">{MARKETPLACES.map(m => <button key={m.value} onClick={() => setMp(m.value)}
        className={`rounded-full border px-3 py-1.5 text-sm ${mp === m.value ? 'border-accent bg-accent text-white' : 'border-border bg-bg-2 text-ink-2'}`}>{m.label}</button>)}</div>
    </div>
    {isError && <div className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">Rekomendasi voucher tidak bisa dimuat.</div>}
    {isLoading && <p className="text-sm text-ink-3">Memuat…</p>}
    {data && <>
      {data.ringkasan && <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[['Perlu dibuat / diganti', perluDibuat, 'text-accent'],
          ['Voucher perlu diperbaiki', data.ringkasan.voucher.perlu_diperbaiki, 'text-danger'],
          ['Bisa ditingkatkan', data.ringkasan.voucher.bisa_ditingkatkan, 'text-warning'],
          ['Sudah sesuai', data.ringkasan.voucher.sesuai, 'text-success']].map(([label, n, cls]) =>
          <div key={label as string} className="rounded-xl border border-border bg-bg-2 p-3">
            <div className="text-xs text-ink-3">{label}</div>
            <div className={`text-xl font-medium tabular-nums ${n ? cls : 'text-ink-3'}`}>{n}</div>
          </div>)}
      </div>}

      <section className="space-y-3">
        <h2 className="text-lg font-semibold text-ink">Yang perlu dilakukan {tindakan.length > 0 && <span className="text-ink-3">({tindakan.length})</span>}</h2>
        {tindakan.length === 0
          ? <div className="rounded-xl border border-success/30 bg-success-bg p-4 text-sm text-success">Semua voucher {LABEL_MP[mp]} sudah aman.</div>
          : <div className="space-y-3">{tindakan.map((t, i) => <KartuTindakan key={t.judul} t={t} i={i + 1} mp={mp} />)}</div>}
        {alatLain.length > 0 && <details className="rounded-xl border border-border bg-bg-2 p-3 text-sm text-ink-2">
          <summary className="cursor-pointer text-ink-2">Alat voucher yang tidak perlu dibuat ({alatLain.length})</summary>
          <ul className="mt-2 space-y-1">{alatLain.map(a => <li key={a.kode} className="flex flex-wrap justify-between gap-x-3">
            <span>{a.nama}{a.aktif.length > 0 && <span className="text-ink-3"> · {a.aktif.length} voucher berjalan</span>}</span>
            <span className={STATUS_ALAT[a.status!].cls}>{STATUS_ALAT[a.status!].label}{a.status === 'tidak_disarankan' ? ', tidak ada angka aman' : ''}</span>
          </li>)}</ul>
        </details>}
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold text-ink">Voucher aktif <span className="text-ink-3">({data.voucher_aktif.length})</span></h2>
        {data.voucher_aktif.length === 0 ? <p className="text-sm text-ink-3">Tidak ada voucher {LABEL_MP[mp]} aktif.</p> : <>
          <div className="flex flex-wrap gap-2">{(['semua', 'perlu_diperbaiki', 'bisa_ditingkatkan', 'sesuai'] as const).map(k =>
            <button key={k} onClick={() => setSaring(k)}
              className={`rounded-[6px] border px-2.5 py-1 text-xs ${saring === k ? 'border-accent bg-accent text-white' : 'border-border bg-bg-2 text-ink-2'}`}>
              {k === 'semua' ? `Semua (${data.voucher_aktif.length})` : `${NILAI[k].label} (${hitung(k)})`}</button>)}</div>
          {aktif.length === 0 && <p className="text-sm text-ink-3">Tidak ada voucher dengan penilaian ini.</p>}
          <div className="space-y-2 md:hidden">{aktif.map(v => { const st = statusVoucher(v); return (
            <div key={v.id} className="rounded-xl border border-border bg-bg-2 p-3 text-sm text-ink-2 [overflow-wrap:anywhere]">
              <div className="flex items-start justify-between gap-2"><span className="font-medium text-ink">{v.nama}</span>
                <span className={`shrink-0 rounded-[6px] border px-2 py-0.5 text-[11px] ${st.cls}`}>{st.label}</span></div>
              <div className="text-xs text-ink-3">{namaAlat[v.alat ?? ''] ?? v.jenis}{v.smart ? ' · Smart Growth' : ''} · sampai {tgl(v.berakhir_at)}</div>
              <div className="mt-1">{v.diskon_pct ? pct(v.diskon_pct) : fmtRp(v.diskon_nominal ?? 0)} · batas aman {pct(v.batas_aman_pct)}</div>
              <Catatan v={v} />
              {bisaPerpanjang(v) && <div className="mt-2"><PerpanjangVoucher v={v} /></div>}
            </div>) })}</div>
          <div className="hidden overflow-x-auto rounded-xl border border-border bg-bg-2 md:block"><table className="w-full text-left text-sm">
            <thead><tr className="border-b border-border text-xs text-ink-3">{['Voucher', 'Alat', 'Potongan', 'Batas aman', 'Min. belanja', 'Kuota', 'Berakhir', 'Status'].map(h => <th key={h} className="px-3 py-2.5 font-medium">{h}</th>)}</tr></thead>
            <tbody>{aktif.map(v => { const st = statusVoucher(v); return (
              <tr key={v.id} className="border-b border-border last:border-0 text-ink-2">
                <td className="px-3 py-2.5 text-ink">{v.nama}<Catatan v={v} /></td>
                <td className="px-3 py-2.5">{namaAlat[v.alat ?? ''] ?? v.jenis}{v.smart && <span className="ml-1 text-xs text-ink-3">· Smart Growth</span>}</td>
                <td className="px-3 py-2.5">{v.diskon_pct ? pct(v.diskon_pct) : fmtRp(v.diskon_nominal ?? 0)}</td>
                <td className="px-3 py-2.5">{pct(v.batas_aman_pct)}</td>
                <td className="px-3 py-2.5">{v.min_belanja ? fmtRp(v.min_belanja) : '—'}</td>
                <td className="px-3 py-2.5">{v.kuota_penggunaan ? fmtNum(v.kuota_penggunaan) : '∞'}</td>
                <td className="whitespace-nowrap px-3 py-2.5">{tgl(v.berakhir_at)}{bisaPerpanjang(v) && <div className="mt-1"><PerpanjangVoucher v={v} /></div>}</td>
                <td className="px-3 py-2.5"><span className={`whitespace-nowrap rounded-[6px] border px-2 py-0.5 text-[11px] ${st.cls}`}>{st.label}</span></td>
              </tr>) })}</tbody></table></div>
        </>}
      </section>

      <details className="rounded-xl border border-border bg-bg-2 p-4 text-sm text-ink-2">
        <summary className="cursor-pointer font-semibold text-ink">Rincian perhitungan</summary>
        <div className="mt-4 space-y-5">
          <div className="grid grid-cols-3 gap-3 text-center">
            <div><div className="text-xs text-ink-3">Pembeli 180 hari</div><div className="font-semibold text-ink">{fmtNum(data.pelanggan.pembeli_180hari)}</div></div>
            <div><div className="text-xs text-ink-3">Pembeli berulang</div><div className="font-semibold text-ink">{pct(data.pelanggan.tingkat_berulang_pct)}</div></div>
            <div><div className="text-xs text-ink-3">Pesanan/pembeli</div><div className="font-semibold text-ink">{data.pelanggan.rata_pesanan_per_pembeli}</div></div>
          </div>

          <div><div className="mb-2 font-medium text-ink">Batas aman per produk</div>
            <div className="overflow-x-auto"><table className="w-full text-left text-xs"><thead><tr className="border-b border-border text-ink-3">
              {['Produk', 'Peran', 'Harga', 'HPP', 'Laba/unit', 'Batas aman', 'Jual/30 hr'].map(h => <th key={h} className="px-2 py-2 font-medium">{h}</th>)}</tr></thead>
              <tbody>{data.produk.map(p => <tr key={p.produk} className="border-b border-border last:border-0">
                <td className="px-2 py-1.5 text-ink">{p.produk}</td><td className={`px-2 py-1.5 ${PERAN[p.peran].warna}`}>{PERAN[p.peran].label}</td>
                <td className="px-2 py-1.5">{fmtRp(p.harga)}</td><td className="px-2 py-1.5">{fmtRp(p.hpp)}</td>
                <td className={`px-2 py-1.5 ${p.laba_unit <= 0 ? 'text-danger' : ''}`}>{fmtRp(p.laba_unit)}</td>
                <td className="px-2 py-1.5">{pct(p.v_maks_pct)}</td><td className="px-2 py-1.5">{p.kecepatan}</td></tr>)}</tbody></table></div>
          </div>

          <div><div className="mb-2 font-medium text-ink">Per tier harga</div>
            <div className="space-y-3">{TIER.map(t => { const baris = data.skema.filter(s => s.tier === t); return baris.length ? <div key={t}>
              <div className="mb-1 text-xs font-medium text-ink-3">{baris[0].tier_label}</div>
              <div className="grid grid-cols-1 gap-2 lg:grid-cols-3">{SEGMEN.map(sg => { const s = baris.find(b => b.segmen === sg); return s ? <KartuSkema key={sg} s={s} /> : null })}</div>
            </div> : null })}</div>
          </div>

          <p className="text-xs text-ink-3">Batas aman = voucher terbesar yang masih menyisakan laba ≥ {data.asumsi.margin_min_pct}%. Kuota dibatasi agar biaya voucher ≤ {data.asumsi.anggaran_maks_laba_pct}% laba produk.</p>
        </div>
      </details>
    </>}
  </div>
}
