import { Fragment, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronRight } from 'lucide-react'
import { getCampaignTikTok, getCampaignTikTokProduk, type CampaignTikTokItem, type NilaiPendaftaran, type RegistrasiCampaign } from '@/api'
import { SkeletonHalaman } from '@/components/ui'
import { detailGalat } from '@/utils/galat'
import { fmtNum, fmtRp } from '@/utils/formatters'

const SUBTIPE: Record<string, string> = {
  FLASH_SALE: 'Flash sale', PLATFORM_SUBSIDIZED_PRODUCT: 'Subsidi platform', BRAND_BUDGET: 'Anggaran brand',
  GENERAL_PRODUCT: 'Umum', COFUNDED_PRODUCT: 'Co-fund', NEW_CUSTOMER: 'Pembeli baru', SHOP_BUY_NOW_PAY_LATER: 'PayLater',
}
// Chip colours follow the rest of the app: only states that need the owner's eye get a colour.
const STATUS_REG: Record<string, { label: string; cls: string }> = {
  APPROVED: { label: 'Disetujui', cls: 'bg-success-bg text-success' },
  SCHEDULED: { label: 'Terjadwal', cls: 'bg-bg-3 text-ink-2' },
  UNDER_REVIEW: { label: 'Ditinjau', cls: 'bg-warning-bg text-warning' },
  REJECTED: { label: 'Ditolak', cls: 'bg-danger-bg text-danger' },
  EXPIRED: { label: 'Kedaluwarsa', cls: 'bg-bg-3 text-ink-3' },
  SUSPENDED: { label: 'Ditangguhkan', cls: 'bg-danger-bg text-danger' },
  WITHDRAWAL_UNDER_REVIEW: { label: 'Penarikan ditinjau', cls: 'bg-warning-bg text-warning' },
  PENDING_CONFIRMATION: { label: 'Menunggu konfirmasi', cls: 'bg-warning-bg text-warning' },
}
const SUMBER: Record<string, string> = {
  OPS_REGISTER: 'Didaftarkan tim TikTok', AUTO_ENROLL: 'Didaftarkan otomatis', SELLER_REGISTER: 'Didaftarkan toko',
  SELLER_CENTER: 'Didaftarkan dari Seller Center',
}
const KOLOM = [
  { k: 'approved', label: 'Disetujui', cls: 'text-ink' },
  { k: 'scheduled', label: 'Terjadwal', cls: 'text-ink-2' },
  { k: 'under_review', label: 'Ditinjau', cls: 'text-warning' },
  { k: 'rejected', label: 'Ditolak', cls: 'text-danger' },
  { k: 'expired', label: 'Kedaluwarsa', cls: 'text-ink-3' },
] as const
const TH = 'px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 whitespace-nowrap'

const tgl = (v?: string | null) => v ? new Date(v).toLocaleDateString('id-ID', { day: 'numeric', month: 'short', year: 'numeric' }) : '—'
const jenis = (c: CampaignTikTokItem) => c.subtipe.map(s => SUBTIPE[s] ?? s).join(' · ')
const rincian = (c: CampaignTikTokItem) => c.tipe === 'PRODUCT'

function Chip({ status }: { status?: string }) {
  const s = STATUS_REG[status ?? ''] ?? { label: status ?? 'Tidak diketahui', cls: 'bg-bg-3 text-ink-3' }
  return <span className={`whitespace-nowrap rounded-[6px] px-2 py-0.5 text-[11px] font-medium ${s.cls}`}>{s.label}</span>
}

const SARAN: Record<NilaiPendaftaran['saran'], { label: string; cls: string }> = {
  setujui: { label: 'Saran: setujui', cls: 'bg-success-bg text-success' },
  tolak: { label: 'Saran: tolak', cls: 'bg-danger-bg text-danger' },
  cek: { label: 'Cek dulu', cls: 'bg-bg-3 text-ink-2' },
}
const rentang = (r: [number, number] | null | undefined) => !r ? '—' : r[0] === r[1] ? fmtRp(r[0]) : `${fmtRp(r[0])} s/d ${fmtRp(r[1])}`

function Menunggu({ r }: { r: RegistrasiCampaign }) {
  const [rinci, setRinci] = useState(false)
  const n = r.nilai
  const meta = [SUMBER[r.sumber ?? ''], r.sejak && `sejak ${tgl(r.sejak)}`, r.daftar_sampai && `ditutup ${tgl(r.daftar_sampai)}`]
  return <div className="rounded-[10px] border border-warning/30 bg-warning-bg px-4 py-3 text-sm [overflow-wrap:anywhere]">
    <div className="flex flex-col gap-1 sm:flex-row sm:items-baseline sm:justify-between sm:gap-4">
      <p className="text-ink-2"><span className="font-medium text-ink">{r.produk}</span> menunggu konfirmasi Anda di {r.campaign}</p>
      <p className="shrink-0 text-[11px] text-ink-3">{meta.filter(Boolean).join(' · ')}</p>
    </div>
    {n && <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-2">
      <span className={`rounded-[6px] px-2 py-0.5 text-[11px] font-medium ${SARAN[n.saran].cls}`}>{SARAN[n.saran].label}</span>
      {n.harga_campaign && <span>Harga campaign <span className="tabular-nums text-ink">{rentang(n.harga_campaign)}</span></span>}
      {n.harga_normal && <span>normal <span className="tabular-nums">{rentang(n.harga_normal)}</span></span>}
      {n.laba && <span>laba per pcs <span className={`tabular-nums ${n.laba[0] < 0 ? 'text-danger' : 'text-ink'}`}>{rentang(n.laba)}</span></span>}
      <span className="text-ink-3">{n.alasan}</span>
      {n.sku.length > 0 && <button type="button" onClick={() => setRinci(v => !v)} className="flex items-center gap-1 text-ink-3 transition-colors hover:text-ink">
        <ChevronRight size={12} className={`transition-transform ${rinci ? 'rotate-90' : ''}`} />{n.sku.length} varian
      </button>}
    </div>}
    {n && rinci && <div className="mt-2 overflow-x-auto rounded-[8px] border border-warning/20 bg-bg-2">
      <table className="w-full text-xs">
        <thead><tr className="border-b border-border bg-bg-3">{['Varian', 'Harga campaign', 'Normal', 'HPP', 'Laba/pcs', 'Stok dikunci'].map((h, i) =>
          <th key={h} className={`px-3 py-2 text-[11px] font-medium text-ink-3 whitespace-nowrap ${i ? 'text-right' : 'text-left'}`}>{h}</th>)}</tr></thead>
        <tbody className="divide-y divide-border">{n.sku.map(x => <tr key={x.sku}>
          <td className="px-3 py-2 text-ink">{x.varian || x.sku}</td>
          <td className="px-3 py-2 text-right tabular-nums">{x.harga_campaign ? fmtRp(x.harga_campaign) : '—'}</td>
          <td className="px-3 py-2 text-right tabular-nums text-ink-3">{x.harga_normal ? fmtRp(x.harga_normal) : '—'}</td>
          <td className="px-3 py-2 text-right tabular-nums text-ink-3">{x.hpp ? fmtRp(x.hpp) : '—'}</td>
          <td className={`px-3 py-2 text-right tabular-nums ${x.laba != null && x.laba < 0 ? 'text-danger' : 'text-ink'}`}>{x.laba != null ? fmtRp(x.laba) : '—'}</td>
          <td className="px-3 py-2 text-right tabular-nums text-ink-3">{x.stok_dikunci ?? '—'}</td>
        </tr>)}</tbody>
      </table>
      <p className="px-3 py-2 text-[11px] text-ink-3">Laba = harga campaign dikurangi biaya TikTok ±{Math.round(n.fee * 100)}% dan HPP</p>
    </div>}
    <p className="mt-2 text-xs text-warning">Setujui atau tolak di Seller Center TikTok, menu Campaign</p>
  </div>
}

function ProdukCampaign({ id }: { id: string }) {
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['campaign-tiktok-produk', id], queryFn: () => getCampaignTikTokProduk(id).then(r => r.data), staleTime: 300_000,
  })
  if (isLoading) return <p className="text-xs text-ink-3">Memuat produk…</p>
  if (isError || !data) return <p className="text-xs text-danger">{detailGalat(error, 'Produk campaign tidak terbaca')}</p>
  if (!data.produk.length) return <p className="text-xs text-ink-3">Belum ada produk terdaftar</p>
  return <div className="space-y-3">
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-ink-3 tabular-nums">
      {Object.entries(data.per_status).map(([s, n]) => <span key={s}>{STATUS_REG[s]?.label ?? s} {fmtNum(n)}</span>)}
      {data.terpotong && <span>Hanya 200 pendaftaran terbaru</span>}
    </div>
    <ul className="grid gap-x-8 gap-y-1.5 sm:grid-cols-2 lg:grid-cols-3">{data.produk.map(p =>
      <li key={p.registration_id} className="flex items-center justify-between gap-3 text-sm">
        <span className="truncate text-ink" title={p.judul_produk}>{p.produk}</span>
        {/* Approved is the normal state and already counted above; only the rest needs a chip */}
        {p.status !== 'APPROVED' && <Chip status={p.status} />}
      </li>)}</ul>
  </div>
}

function Angka({ n, cls }: { n?: number; cls: string }) {
  return n ? <span className={`tabular-nums ${cls}`}>{fmtNum(n)}</span> : <span className="text-ink-3">—</span>
}

function BarisDiikuti({ c, buka, onBuka }: { c: CampaignTikTokItem; buka: boolean; onBuka: () => void }) {
  const bisa = rincian(c)
  return <Fragment>
    <tr onClick={bisa ? onBuka : undefined}
      className={`transition-colors ${bisa ? 'cursor-pointer hover:bg-bg-3/50' : ''} ${buka ? 'bg-accent/5 [&>td:first-child]:border-l-2 [&>td:first-child]:border-l-accent' : ''}`}>
      <td className="px-4 py-3">
        <div className="flex items-start gap-2">
          <span className="mt-0.5 flex w-4 shrink-0 justify-center">
            {bisa && <ChevronRight size={14} className={`text-ink-3 transition-transform ${buka ? 'rotate-90' : ''}`} />}
          </span>
          <div className="min-w-0">
            <div className="font-medium text-ink [overflow-wrap:anywhere]">{c.judul}</div>
            <div className="mt-0.5 text-xs text-ink-3">{c.status === 'UPCOMING' ? 'Akan datang · ' : ''}{jenis(c)}</div>
          </div>
        </div>
      </td>
      <td className="whitespace-nowrap px-4 py-3 text-xs text-ink-2">{tgl(c.sampai ?? c.daftar_sampai)}</td>
      {KOLOM.map(k => <td key={k.k} className="px-4 py-3 text-right">{bisa ? <Angka n={c.statistik[k.k]} cls={k.cls} /> : null}</td>)}
    </tr>
    {buka && <tr className="bg-accent/5"><td colSpan={2 + KOLOM.length} className="border-l-2 border-l-accent px-4 pb-4 pl-10 pt-1"><ProdukCampaign id={c.id} /></td></tr>}
  </Fragment>
}

function KartuDiikuti({ c, buka, onBuka }: { c: CampaignTikTokItem; buka: boolean; onBuka: () => void }) {
  const bisa = rincian(c)
  const angka = KOLOM.filter(k => c.statistik[k.k])
  return <div className={`rounded-[10px] border bg-bg-2 p-3 text-sm ${buka ? 'border-accent/30' : 'border-border'}`}>
    <button type="button" disabled={!bisa} onClick={onBuka} className="flex w-full items-start gap-2 text-left disabled:cursor-default">
      <span className="mt-0.5 flex w-4 shrink-0 justify-center">
        {bisa && <ChevronRight size={14} className={`text-ink-3 transition-transform ${buka ? 'rotate-90' : ''}`} />}
      </span>
      <div className="min-w-0 flex-1">
        <div className="font-medium text-ink [overflow-wrap:anywhere]">{c.judul}</div>
        <div className="mt-0.5 text-xs text-ink-3">{jenis(c)} · s/d {tgl(c.sampai ?? c.daftar_sampai)}</div>
        {bisa && angka.length > 0 && <div className="mt-1.5 flex flex-wrap gap-x-3 text-xs tabular-nums">
          {angka.map(k => <span key={k.k} className={k.cls}>{k.label} {fmtNum(c.statistik[k.k] ?? 0)}</span>)}
        </div>}
      </div>
    </button>
    {buka && <div className="mt-3 border-t border-border pt-3"><ProdukCampaign id={c.id} /></div>}
  </div>
}

export default function CampaignTikTok() {
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['campaign-tiktok'], queryFn: () => getCampaignTikTok().then(r => r.data), staleTime: 300_000,
  })
  const [buka, setBuka] = useState<string | null>(null)
  const [lihatLewat, setLihatLewat] = useState(false)
  if (isLoading) return <SkeletonHalaman panel={false} />
  const aktif = data?.berjalan.filter(c => c.hidup > 0) ?? []
  const lewat = data?.berjalan.filter(c => c.hidup === 0) ?? []
  const toggle = (id: string) => setBuka(b => (b === id ? null : id))

  return <div className="w-full max-w-none space-y-5 px-4 py-6 sm:px-6 lg:px-8">
    <h1 className="fade-up font-display text-2xl text-ink sm:text-3xl">Campaign TikTok</h1>
    {isError && <div className="rounded-[10px] border border-danger/30 bg-danger-bg px-4 py-3 text-sm text-danger">{detailGalat(error, 'Campaign TikTok tidak bisa dimuat')}</div>}
    {data && <>
      <div className="fade-up-1 grid grid-cols-3 gap-3">
        {([['Menunggu konfirmasi', data.menunggu.length, data.menunggu.length ? 'text-warning' : 'text-ink-3'],
           ['Sedang diikuti', aktif.length, 'text-ink'],
           ['Bisa didaftar', data.terbuka.length, 'text-accent']] as const).map(([label, n, cls]) =>
          <div key={label} className="rounded-[10px] border border-border bg-bg-2 px-4 py-3">
            <div className="mb-1 text-[11px] text-ink-3">{label}</div>
            <div className={`text-2xl font-medium tabular-nums ${cls}`}>{fmtNum(n)}</div>
          </div>)}
      </div>

      {data.menunggu.length > 0 && <div className="fade-up-2 space-y-2">{data.menunggu.map(r => <Menunggu key={r.registration_id} r={r} />)}</div>}

      <section className="fade-up-2 space-y-2">
        <h2 className="text-sm font-medium text-ink">Sedang diikuti <span className="tabular-nums text-ink-3">{aktif.length}</span></h2>
        {aktif.length === 0 && lewat.length === 0
          ? <p className="text-sm text-ink-3">Tidak ada campaign yang sedang diikuti</p>
          : <>
            <div className="space-y-2 md:hidden">
              {aktif.map(c => <KartuDiikuti key={c.id} c={c} buka={buka === c.id} onBuka={() => toggle(c.id)} />)}
              {lihatLewat && lewat.map(c => <KartuDiikuti key={c.id} c={c} buka={buka === c.id} onBuka={() => toggle(c.id)} />)}
            </div>
            <div className="hidden overflow-hidden rounded-[10px] border border-border bg-bg-2 md:block">
              <table className="w-full text-sm">
                <thead><tr className="border-b border-border bg-bg-3">
                  <th className={TH}>Campaign</th><th className={TH}>Berakhir</th>
                  {KOLOM.map(k => <th key={k.k} className={`${TH} text-right`}>{k.label}</th>)}
                </tr></thead>
                <tbody className="divide-y divide-border">
                  {aktif.map(c => <BarisDiikuti key={c.id} c={c} buka={buka === c.id} onBuka={() => toggle(c.id)} />)}
                  {lihatLewat && lewat.map(c => <BarisDiikuti key={c.id} c={c} buka={buka === c.id} onBuka={() => toggle(c.id)} />)}
                </tbody>
              </table>
            </div>
            {lewat.length > 0 && <button type="button" onClick={() => setLihatLewat(v => !v)}
              className="flex items-center gap-1.5 text-xs text-ink-3 transition-colors hover:text-ink">
              <ChevronRight size={12} className={`transition-transform ${lihatLewat ? 'rotate-90' : ''}`} />
              {lihatLewat ? 'Sembunyikan' : 'Tampilkan'} {lewat.length} campaign yang semua produk kita sudah kedaluwarsa
            </button>}
          </>}
      </section>

      <section className="fade-up-3 space-y-2">
        <h2 className="text-sm font-medium text-ink">Bisa didaftar <span className="tabular-nums text-ink-3">{data.terbuka.length}</span></h2>
        {data.terbuka.length === 0
          ? <p className="text-sm text-ink-3">Tidak ada campaign terbuka yang belum diikuti</p>
          : <>
            <div className="divide-y divide-border rounded-[10px] border border-border bg-bg-2 md:hidden">
              {data.terbuka.map(c => <div key={c.id} className="p-3 text-sm [overflow-wrap:anywhere]">
                <div className="font-medium text-ink">{c.judul}</div>
                <div className="mt-0.5 text-xs text-ink-3">{jenis(c)} · daftar s/d {tgl(c.daftar_sampai)}</div>
              </div>)}
            </div>
            <div className="hidden overflow-hidden rounded-[10px] border border-border bg-bg-2 md:block">
              <table className="w-full text-sm">
                <thead><tr className="border-b border-border bg-bg-3">
                  <th className={TH}>Campaign</th><th className={TH}>Jenis</th><th className={`${TH} text-right`}>Daftar sampai</th>
                </tr></thead>
                <tbody className="divide-y divide-border">{data.terbuka.map(c =>
                  <tr key={c.id} className="transition-colors hover:bg-bg-3/50">
                    <td className="px-4 py-3">
                      <div className="font-medium text-ink [overflow-wrap:anywhere]">{c.judul}</div>
                      <div className="mt-0.5 text-xs text-ink-3">{c.grup}</div>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-xs text-ink-2">{jenis(c)}</td>
                    <td className="whitespace-nowrap px-4 py-3 text-right text-xs tabular-nums text-ink-2">{tgl(c.daftar_sampai)}</td>
                  </tr>)}</tbody>
              </table>
            </div>
          </>}
        <p className="text-[11px] text-ink-3">Pendaftaran produk tetap lewat Seller Center. Harga campaign bisa disiapkan di Campaign Builder.</p>
      </section>
    </>}
  </div>
}
