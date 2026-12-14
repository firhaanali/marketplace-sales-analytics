import { useEffect, useRef, useState } from 'react'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { ExternalLink as IkonLink, RefreshCw as IkonUlang } from 'lucide-react'
import {
  getAffiliateKolaborasi,
  getAffiliateSampel,
  getAffiliateKandidat,
  getAffiliatePenjualanKreator,
  getAffiliatePesananKreator,
  getAffiliateUndanganRencana,
  getAffiliateUndanganStatus,
  type AffiliateKolaborasi,
  type AffiliateSampel,
  type AffiliateResponse,
  type KandidatKreator,
  type KreatorTerbukti,
  type PesananKreator,
  type UndanganRencanaResponse,
  type UndanganStatusResponse,
} from '@/api'
import { fmtNum, fmtRp } from '@/utils/formatters'
import Segmen from '@/components/Segmen'
import AffiliateShopee from '@/components/AffiliateShopee'
import { POLA_MEREK } from '@/config/merek'

type Tab = 'kolaborasi' | 'sampel' | 'terbukti' | 'kreator' | 'undangan'

const TAB: Record<Tab, { label: string; jelas: string }> = {
  kolaborasi: {
    label: 'Produk affiliate',
    jelas: 'Produk yang boleh dipromosikan semua kreator dengan komisi. Dipajang = ada di etalase kreator.',
  },
  sampel: {
    label: 'Permintaan sampel',
    jelas: 'Permintaan sampel gratis dari kreator, dengan saran beri atau tolak. Keputusan tetap di Seller Center.',
  },
  terbukti: {
    label: 'Kreator terbukti',
    jelas: 'Kreator yang sudah menjual produk toko (pesanan affiliate 60 hari). Diundang lebih dulu tanpa batas ukuran akun; penjualan lewat tautan (situs cashback) dan di bawah 2 pcs dilewati.',
  },
  kreator: {
    label: 'Kandidat kreator',
    jelas: 'Kreator fashion wanita yang lolos syarat, urut skor. GMV = penjualan kreator di seluruh TikTok, bukan omzet toko.',
  },
  undangan: {
    label: 'Rencana undangan',
    jelas: 'Status undangan terkirim dan calon berikutnya dengan usulan komisi. Undangan otomatis maksimal 10 kreator per 24 jam.',
  },
}

const angka = (v?: string | number | null) => (v == null || v === '' || !Number.isFinite(Number(v)) ? undefined : Number(v))
const persen = (v?: number | null) => (v == null ? '—' : `${new Intl.NumberFormat('id-ID', { maximumFractionDigits: 1 }).format(v)}%`)
const tanggal = (detik?: number | null) =>
  detik == null || !Number.isFinite(detik) ? '—' : new Date(detik * 1000).toLocaleDateString('id-ID', { day: 'numeric', month: 'short', year: 'numeric' })
const ringkas = (n?: number | null) =>
  n == null ? '—' : new Intl.NumberFormat('id-ID', { notation: 'compact', maximumFractionDigits: 1 }).format(n)
// TikTok returns creator GMV in USD, so never assume Rupiah.
const uang = (m?: { amount?: string; currency?: string } | null) => {
  const n = angka(m?.amount)
  if (n == null) return '—'
  if (!m?.currency || m.currency === 'IDR') return fmtRp(n)
  return `${m.currency} ${ringkas(n)}`
}

function pecahJudul(judul?: string) {
  const [depan, jenis] = (judul || '').split('|').map((s) => s.trim())
  return { nama: depan.replace(POLA_MEREK, '').trim() || '—', jenis: jenis || '' }
}

const STATUS_SAMPEL: Record<string, { label: string; cls: string }> = {
  PENDING: { label: 'Menunggu keputusan', cls: 'bg-warning-bg text-warning' },
  COMPLETED: { label: 'Selesai', cls: 'bg-success-bg text-success' },
  WITHDRAW_CANCELLED: { label: 'Dibatalkan kreator', cls: 'bg-bg-3 text-ink-3' },
  OVERDUE_CANCELLED: { label: 'Kedaluwarsa', cls: 'bg-bg-3 text-ink-3' },
  REJECT_CANCELLED: { label: 'Ditolak', cls: 'bg-bg-3 text-ink-3' },
  UNFULFILL_CANCELLED: { label: 'Kreator tidak membuat konten', cls: 'bg-danger-bg text-danger' },
  SELLER_NOT_SHIP_CANCELLED: { label: 'Sampel tidak dikirim', cls: 'bg-danger-bg text-danger' },
}
const PESAN_STATUS: Record<string, string> = {
  kosong: 'Tidak ada data.', izin_ditolak: 'Izin akses TikTok ditolak.', dibatasi: 'Dibatasi TikTok, coba lagi sebentar lagi.',
  belum_terotorisasi: 'Otorisasi ulang di Koneksi API.', request_tidak_valid: 'Permintaan ke TikTok tidak valid.',
  timeout: 'TikTok terlalu lama merespons.', gagal: 'Data tidak bisa dimuat.', field_tak_dikenal: 'Format data TikTok belum dikenali.',
}

function Foto({ src, bulat = false }: { src?: string; bulat?: boolean }) {
  const cls = `h-11 w-11 shrink-0 bg-bg-3 object-cover ${bulat ? 'rounded-full' : 'rounded-lg'}`
  return src ? <img src={src} alt="" loading="lazy" referrerPolicy="no-referrer" className={cls} /> : <div className={cls} />
}

function Profil({ username }: { username?: string }) {
  if (!username) return null
  return (
    <a href={`https://www.tiktok.com/@${username}`} target="_blank" rel="noreferrer"
      className="inline-flex items-center gap-1 text-xs text-ink-3 hover:text-accent">
      @{username} <IkonLink size={12} strokeWidth={1.5} />
    </a>
  )
}

function Angka({ label, nilai }: { label: string; nilai: string }) {
  return (
    <div className="min-w-0">
      <div className="text-[11px] text-ink-3">{label}</div>
      <div className="text-sm font-medium tabular-nums text-ink">{nilai}</div>
    </div>
  )
}

const STATUS_TERBUKTI: Record<KreatorTerbukti['undangan'], { label: string; cls: string }> = {
  siap: { label: 'Siap diundang', cls: 'bg-success-bg text-success' },
  mencari_id: { label: 'Mencari ID', cls: 'bg-warning-bg text-warning' },
  sudah_diundang: { label: 'Sudah diundang', cls: 'bg-bg-3 text-ink-3' },
  kurang_bukti: { label: 'Dilewati', cls: 'bg-bg-3 text-ink-3' },
}

const porsiLive = (k: KreatorTerbukti) => (k.qty ? Math.round(((k.jenis.LIVE ?? 0) / k.qty) * 100) : 0)
const produkTeratas = (k: KreatorTerbukti) =>
  Object.entries(k.produk).slice(0, 3).map(([p, n]) => `${p} ${fmtNum(n)}`).join(', ')

function BagiHasil({ k }: { k: KreatorTerbukti }) {
  const l = k.laba
  if (!l || !l.pcs_cair) return <span className="text-ink-3">{l?.pcs_belum_cair ? `${fmtNum(l.pcs_belum_cair)} pcs belum cair` : '—'}</span>
  const seller = l.laba_seller >= l.komisi_cair
  return (
    <span title={`Dari ${fmtNum(l.pcs_cair)} pcs yang sudah cair${l.pcs_belum_cair ? `; ${fmtNum(l.pcs_belum_cair)} pcs belum cair` : ''}${l.tanpa_hpp ? `; ${fmtNum(l.tanpa_hpp)} baris tanpa HPP` : ''}`}>
      <span className={l.laba_seller < 0 ? 'text-danger' : 'text-ink'}>{fmtRp(l.laba_seller)}</span>
      <span className="text-ink-3"> vs </span>
      <span>{fmtRp(l.komisi_cair)}</span>
      <span className={`ml-1 text-xs ${seller ? 'text-success' : 'text-warning'}`}>{seller ? 'seller' : 'kreator'}</span>
    </span>
  )
}

function RingkasanBagiHasil({ kreator }: { kreator: KreatorTerbukti[] }) {
  const t = kreator.reduce((a, k) => {
    const l = k.laba
    if (!l) return a
    return { laba: a.laba + l.laba_seller, komisi: a.komisi + l.komisi_cair, pcs: a.pcs + l.pcs_cair,
      belum: a.belum + l.pcs_belum_cair, tanpaHpp: a.tanpaHpp + l.tanpa_hpp }
  }, { laba: 0, komisi: 0, pcs: 0, belum: 0, tanpaHpp: 0 })
  if (!t.pcs) return null
  return (
    <div className="rounded-xl border border-border bg-bg-2 p-4">
      <div className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        <Angka label="Laba bersih seller" nilai={fmtRp(t.laba)} />
        <Angka label="Komisi kreator" nilai={fmtRp(t.komisi)} />
        <Angka label="Laba per Rp1 komisi" nilai={t.komisi ? `Rp${(t.laba / t.komisi).toFixed(2).replace('.', ',')}` : '—'} />
        <Angka label="Pcs cair / belum" nilai={`${fmtNum(t.pcs)} / ${fmtNum(t.belum)}`} />
      </div>
      <p className="mt-2 text-xs text-ink-3">
        Pesanan affiliate yang sudah cair. Laba = settlement − HPP (komisi sudah terpotong).
        {t.tanpaHpp > 0 && <span className="text-warning"> {fmtNum(t.tanpaHpp)} baris tanpa HPP: laba terbaca terlalu tinggi.</span>}
      </p>
    </div>
  )
}

const JENIS: Record<string, string> = { LIVE: 'Live', VIDEO: 'Video', SHOWCASE: 'Etalase', LINKSHARE: 'Link' }

function PesananKreatorPanel({ username, onTutup }: { username: string; onTutup: () => void }) {
  const q = useQuery({ queryKey: ['affiliate-pesanan-kreator', username], queryFn: () => getAffiliatePesananKreator(username), staleTime: 5 * 60_000 })
  const rows: PesananKreator[] = q.data?.pesanan ?? []
  const cair = rows.filter((r) => r.laba != null)
  const laba = cair.reduce((a, r) => a + (r.laba ?? 0), 0)
  const komisi = cair.reduce((a, r) => a + (r.komisi ?? 0), 0)
  const rugi = cair.filter((r) => (r.laba ?? 0) < 0)
  const jam = (w: string | null) => (w ? new Date(w).toLocaleDateString('id-ID', { day: 'numeric', month: 'short' }) : '—')
  return (
    <div className="space-y-3 rounded-xl border border-border bg-bg-2 p-4">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-ink">Pesanan {username}</h3>
        <button type="button" onClick={onTutup} className="rounded-md px-2 py-1 text-xs text-ink-2 hover:bg-bg-3">Tutup</button>
      </div>
      {q.isLoading ? <div className="flex justify-center py-4"><Spinner /></div>
        : q.isError ? <p className="text-sm text-danger">Pesanan kreator tidak bisa dimuat.</p>
        : !rows.length ? <p className="text-sm text-ink-2">Belum ada pesanan tercatat.</p>
        : (
          <>
            <p className="text-xs tabular-nums text-ink-3">
              {fmtNum(cair.length)} cair: laba Anda {fmtRp(laba)} vs komisi {fmtRp(komisi)}
              {rugi.length > 0 && <span className="text-danger"> · {fmtNum(rugi.length)} pesanan rugi ({fmtRp(rugi.reduce((a, r) => a + (r.laba ?? 0), 0))})</span>}
            </p>
            <div className="max-h-[420px] overflow-auto">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-bg-2 text-ink-3">
                  <tr>
                    <th className="px-2 py-2 font-normal">Tanggal</th>
                    <th className="px-2 py-2 font-normal">SKU</th>
                    <th className="px-2 py-2 font-normal">Jenis</th>
                    <th className="px-2 py-2 text-right font-normal">Dibayar</th>
                    <th className="px-2 py-2 text-right font-normal">Komisi</th>
                    <th className="px-2 py-2 text-right font-normal">Uang cair</th>
                    <th className="px-2 py-2 text-right font-normal">HPP</th>
                    <th className="px-2 py-2 text-right font-normal">Laba Anda</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border tabular-nums text-ink-2">
                  {rows.map((r) => (
                    <tr key={`${r.order_id}-${r.sku}`} className={(r.laba ?? 0) < 0 ? 'bg-danger-bg' : ''}>
                      <td className="whitespace-nowrap px-2 py-1.5">{jam(r.waktu)}</td>
                      <td className="whitespace-nowrap px-2 py-1.5">{r.sku}{r.qty > 1 && ` ×${r.qty}`}</td>
                      <td className="px-2 py-1.5">{JENIS[r.jenis ?? ''] ?? r.jenis ?? '—'}</td>
                      <td className="px-2 py-1.5 text-right">{fmtRp(r.bayar)}</td>
                      <td className="whitespace-nowrap px-2 py-1.5 text-right">{r.komisi == null ? '—' : `${fmtRp(r.komisi)} (${persen(r.komisi_pct)})`}</td>
                      <td className="px-2 py-1.5 text-right">{r.cair == null ? 'belum cair' : fmtRp(r.cair)}</td>
                      <td className="px-2 py-1.5 text-right">{r.hpp == null ? '—' : r.tanpa_hpp ? 'kosong' : fmtRp(r.hpp)}</td>
                      <td className={`px-2 py-1.5 text-right ${(r.laba ?? 0) < 0 ? 'text-danger' : 'text-ink'}`}>{r.laba == null ? '—' : fmtRp(r.laba)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
    </div>
  )
}

function TabTerbukti() {
  const q = useQuery({ queryKey: ['affiliate-penjualan-kreator'], queryFn: () => getAffiliatePenjualanKreator(60), staleTime: 5 * 60_000 })
  const [buka, setBuka] = useState<string | null>(null)
  if (q.isLoading) return <div className="flex justify-center py-8"><Spinner /></div>
  if (q.isError || !q.data) return <div className="rounded-xl bg-danger-bg p-4 text-sm text-danger">Penjualan kreator tidak bisa dimuat.</div>
  const d = q.data
  const kreator = d.kreator
  const total = kreator.reduce((a, k) => a + k.omzet, 0)
  if (!kreator.length) return <p className="rounded-xl border border-border bg-bg-2 p-4 text-sm text-ink-2">Belum ada penjualan affiliate.</p>
  const Status = ({ k }: { k: KreatorTerbukti }) => (
    <span className={`inline-block whitespace-nowrap rounded-[6px] px-2 py-0.5 text-xs font-medium ${STATUS_TERBUKTI[k.undangan].cls}`}>
      {STATUS_TERBUKTI[k.undangan].label}
    </span>
  )
  return (
    <div className="space-y-3">
      <p className="text-xs tabular-nums text-ink-3">
        {fmtNum(kreator.length)} kreator · {fmtNum(d.pesanan_dibaca ?? 0)} pesanan dibaca{d.lengkap === false && ' (sebagian, terbaru dulu)'}
      </p>
      <RingkasanBagiHasil kreator={kreator} />
      {buka && <PesananKreatorPanel username={buka} onTutup={() => setBuka(null)} />}
      <div className="divide-y divide-border rounded-xl border border-border bg-bg-2 md:hidden">
        {kreator.map((k) => (
          <div key={k.username} className="space-y-2 p-4 text-sm">
            <div className="flex items-start justify-between gap-2">
              <Profil username={k.username} />
              <Status k={k} />
            </div>
            <div className="grid grid-cols-3 gap-2 text-xs">
              <Angka label="Terjual" nilai={`${fmtNum(k.qty)} pcs`} />
              <Angka label="Omzet" nilai={fmtRp(k.omzet)} />
              <Angka label="LIVE" nilai={`${porsiLive(k)}%`} />
            </div>
            <button type="button" onClick={() => setBuka(k.username)} className="block text-left text-xs">
              <span className="text-ink-3">Laba seller vs komisi: </span><BagiHasil k={k} />
            </button>
            <div className="truncate text-xs text-ink-3">{produkTeratas(k)}</div>
          </div>
        ))}
      </div>
      <div className="hidden rounded-xl border border-border bg-bg-2 md:block">
        <table className="w-full text-left text-sm">
          <thead>
            <tr className="text-xs text-ink-3">
              <th className="border-b border-border px-4 py-3 font-normal">Kreator</th>
              <th className="border-b border-border px-4 py-3 text-right font-normal">Terjual</th>
              <th className="border-b border-border px-4 py-3 text-right font-normal">Omzet</th>
              <th className="border-b border-border px-4 py-3 text-right font-normal">Porsi</th>
              <th className="border-b border-border px-4 py-3 text-right font-normal">Komisi</th>
              <th className="border-b border-border px-4 py-3 text-right font-normal">Laba seller vs komisi (cair)</th>
              <th className="border-b border-border px-4 py-3 text-right font-normal">LIVE</th>
              <th className="border-b border-border px-4 py-3 font-normal">Produk</th>
              <th className="border-b border-border px-4 py-3 font-normal">Terakhir</th>
              <th className="border-b border-border px-4 py-3 font-normal">Undangan</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border text-ink-2">
            {kreator.map((k) => (
              <tr key={k.username}>
                <td className="px-4 py-3"><Profil username={k.username} /></td>
                <td className="px-4 py-3 text-right tabular-nums">{fmtNum(k.qty)}</td>
                <td className="px-4 py-3 text-right tabular-nums text-ink">{fmtRp(k.omzet)}</td>
                <td className="px-4 py-3 text-right tabular-nums">{persen(total ? (k.omzet / total) * 100 : 0)}</td>
                <td className="px-4 py-3 text-right tabular-nums">{fmtRp(k.komisi)}</td>
                <td className="whitespace-nowrap px-4 py-3 text-right tabular-nums">
                  <button type="button" onClick={() => setBuka(k.username)} className="hover:underline" title="Lihat pesanan">
                    <BagiHasil k={k} />
                  </button>
                </td>
                <td className="px-4 py-3 text-right tabular-nums">{porsiLive(k)}%</td>
                <td className="max-w-[220px] truncate px-4 py-3 text-xs" title={produkTeratas(k)}>{produkTeratas(k)}</td>
                <td className="whitespace-nowrap px-4 py-3 text-xs">{tanggal(k.terakhir)}</td>
                <td className="px-4 py-3"><Status k={k} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function BarisProduk({ item }: { item: AffiliateKolaborasi }) {
  const { nama, jenis } = pecahJudul(item.product?.title)
  const min = angka(item.product?.original_price?.minimum_amount)
  const max = angka(item.product?.original_price?.maximum_amount)
  const rate = item.current_commission?.rate
  const pajang = item.showcase_creator_count ?? 0
  const konten = item.content_creator_count ?? 0
  const aktif = item.product?.status === 'LIVE'
  return {
    produk: (
      <div className="flex min-w-0 items-center gap-3">
        <Foto src={item.product?.main_image_url} />
        <div className="min-w-0">
          <div className="font-medium text-ink">{nama}</div>
          <div className="truncate text-xs text-ink-3">{jenis}</div>
        </div>
      </div>
    ),
    harga: <span className="tabular-nums">{min == null ? '—' : fmtRp(min)}{max != null && min !== max && ` – ${fmtRp(max)}`}</span>,
    stok: <span className="tabular-nums">{fmtNum(item.product?.inventory)}</span>,
    komisi: (
      <div>
        <span className="font-medium tabular-nums text-ink">{persen(rate == null ? undefined : rate / 100)}</span>
        <div className="text-xs text-ink-3">sejak {tanggal(item.current_commission?.start_time)}</div>
      </div>
    ),
    kreator: (
      <div className="tabular-nums">
        <span className="text-ink">{fmtNum(pajang)}</span> dipajang · <span className="text-ink">{fmtNum(konten)}</span> berkonten
        {pajang > 0 && <div className="text-xs text-ink-3">{persen((konten / pajang) * 100)} jadi konten</div>}
      </div>
    ),
    status: (
      <span className="inline-flex items-center gap-1.5 text-xs">
        <span className={`h-2 w-2 rounded-full ${aktif ? 'bg-success' : 'bg-ink-3'}`} />
        {aktif ? 'Aktif' : item.product?.status || '—'}
      </span>
    ),
  }
}

function TabelProduk({ data }: { data: AffiliateKolaborasi[] }) {
  const baris = data.map((item, i) => ({ key: item.id ?? String(i), ...BarisProduk({ item }) }))
  return (
    <>
      <div className="divide-y divide-border md:hidden">
        {baris.map((b) => (
          <div key={b.key} className="space-y-2 p-4 text-sm text-ink-2">
            {b.produk}
            <div className="flex flex-wrap justify-between gap-2">{b.harga}<span>Stok {b.stok}</span>{b.status}</div>
            <div className="flex flex-wrap justify-between gap-2">{b.komisi}{b.kreator}</div>
          </div>
        ))}
      </div>
      <div className="hidden md:block">
        <table className="w-full text-left text-sm">
          <thead>
            <tr className="text-xs text-ink-3">
              {['Produk', 'Harga', 'Stok', 'Komisi', 'Kreator', 'Status'].map((h) => (
                <th key={h} className={`border-b border-border px-4 py-3 font-normal ${h === 'Stok' ? 'text-right' : ''}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-border text-ink-2">
            {baris.map((b) => (
              <tr key={b.key}>
                <td className="max-w-[360px] px-4 py-3">{b.produk}</td>
                <td className="whitespace-nowrap px-4 py-3">{b.harga}</td>
                <td className="px-4 py-3 text-right">{b.stok}</td>
                <td className="px-4 py-3">{b.komisi}</td>
                <td className="px-4 py-3">{b.kreator}</td>
                <td className="px-4 py-3">{b.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}

const SARAN: Record<string, { label: string; cls: string }> = {
  beri: { label: 'Saran: beri sampel', cls: 'text-success' },
  pertimbangkan: { label: 'Saran: pertimbangkan', cls: 'text-warning' },
  tolak: { label: 'Saran: tolak', cls: 'text-danger' },
}

function Saran({ item }: { item: AffiliateSampel }) {
  const s = item.saran
  if (!s || item.status !== 'PENDING') return null
  const g = SARAN[s.keputusan] ?? SARAN.pertimbangkan
  return (
    <div className="rounded-lg bg-bg-3 px-3 py-2 md:col-span-3">
      <div className={`text-xs font-medium ${g.cls}`}>{g.label}</div>
      <ul className="mt-0.5 text-xs text-ink-2">{s.alasan.map((a) => <li key={a}>· {a}</li>)}</ul>
    </div>
  )
}

function KartuSampel({ item }: { item: AffiliateSampel }) {
  const c = item.creator
  const { nama } = pecahJudul(item.product?.title)
  const st = STATUS_SAMPEL[item.status ?? ''] ?? { label: item.status || '—', cls: 'bg-bg-3 text-ink-3' }
  const rate = angka(item.commission_rate)
  const penuh = angka(c?.fulfillment_percentage)
  const adaPesanan = item.order_id && item.order_id !== '0'
  return (
    <div className="grid gap-3 p-4 text-sm md:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_minmax(0,0.9fr)] md:items-center">
      <div className="flex min-w-0 items-center gap-3">
        <Foto src={c?.avatar_url} bulat />
        <div className="min-w-0">
          <div className="truncate font-medium text-ink">{c?.nickname || '—'}</div>
          <Profil username={c?.username} />
          <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
            <Angka label="Pengikut" nilai={ringkas(c?.follower_count)} />
            <Angka label="Pemenuhan" nilai={persen(penuh)} />
            <Angka label="GMV kreator" nilai={uang(c?.gmv)} />
          </div>
        </div>
      </div>
      <div className="flex min-w-0 items-center gap-3">
        <Foto src={item.product?.sku_image_url} />
        <div className="min-w-0">
          <div className="font-medium text-ink">{nama}</div>
          <div className="truncate text-xs text-ink-3">{item.product?.sku_name || '—'} · komisi {persen(rate == null ? undefined : rate * 100)}</div>
        </div>
      </div>
      <div className="md:text-right">
        <span className={`inline-block rounded-[6px] px-2 py-0.5 text-xs font-medium ${st.cls}`}>{st.label}</span>
        <div className="mt-1 text-xs text-ink-3">
          {item.status === 'PENDING' ? `Putuskan sebelum ${tanggal(item.approve_expiration_time)}` : adaPesanan ? 'Sampel sudah dikirim' : ''}
        </div>
      </div>
      <Saran item={item} />
    </div>
  )
}

function DaftarSampel({ data }: { data: AffiliateSampel[] }) {
  return <div className="divide-y divide-border">{data.map((item, i) => <KartuSampel key={item.id ?? i} item={item} />)}</div>
}

// Filter dijalankan TikTok (status PENDING: 453 → 2), bukan di halaman.
const FILTER_SAMPEL: [string, string][] = [
  ['PENDING', 'Menunggu keputusan'], ['COMPLETED', 'Selesai'], ['OVERDUE_CANCELLED', 'Kedaluwarsa'],
  ['WITHDRAW_CANCELLED', 'Dibatalkan kreator'], ['REJECT_CANCELLED', 'Ditolak'], ['', 'Semua'],
]

function rentangUsia(v: string | number) {
  const m = String(v).match(/(\d+)\D+(\d+)/)
  return m ? `${m[1]}–${m[2]}` : String(v).replace(/^AGE_?/i, '').replace(/_/g, ' ')
}

function PorsiGmv({ k }: { k: KandidatKreator }) {
  const total = k.gmv_video + k.gmv_live
  const gmv = uang({ amount: String(k.gmv), currency: k.mata_uang ?? undefined })
  if (total <= 0) return <div className="text-xs text-ink-3">GMV {gmv}</div>
  const pLive = (k.gmv_live / total) * 100
  const kuat = pLive >= 70 ? 'Kuat di live' : pLive <= 30 ? 'Kuat di video' : 'Video & live seimbang'
  return (
    <div className="space-y-1">
      <div className="flex justify-between text-xs"><span className="text-ink">{kuat}</span><span className="tabular-nums text-ink-3">GMV {gmv}</span></div>
      <div className="flex h-1.5 overflow-hidden rounded-full bg-bg-3">
        <div className="bg-accent" style={{ width: `${pLive}%` }} />
      </div>
      <div className="flex justify-between text-[11px] tabular-nums text-ink-3"><span>Live {persen(pLive)}</span><span>Video {persen(100 - pLive)}</span></div>
    </div>
  )
}

function KartuKandidat({ k }: { k: KandidatKreator }) {
  const usia = k.usia.slice(0, 2).map(rentangUsia).join(', ')
  return (
    <div className="space-y-3 rounded-xl border border-border bg-bg-2 p-4">
      <div className="flex items-start gap-3">
        <Foto src={k.avatar_url ?? undefined} bulat />
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-2">
            <span className="truncate font-medium text-ink">{k.nickname || k.username}</span>
            <span className="shrink-0 text-xs tabular-nums text-ink-3" title="Skor kecocokan dengan toko (0–100)">
              Skor <span className="font-medium text-accent">{Math.round(k.skor)}</span>
            </span>
          </div>
          <Profil username={k.username} />
          <div className="text-xs text-ink-2">Pengikut: {persen(k.gender_pct)} perempuan{usia && ` · usia ${usia}`}</div>
        </div>
      </div>
      <div className="grid grid-cols-3 gap-2">
        <Angka label="Pengikut" nilai={ringkas(k.follower_count)} />
        <Angka label="Tayangan/video" nilai={ringkas(k.avg_video_view ?? undefined)} />
        <Angka label="Penonton/live" nilai={ringkas(k.avg_live_uv ?? undefined)} />
      </div>
      <PorsiGmv k={k} />
      <div className="flex flex-wrap gap-1">
        <span className="rounded-[6px] bg-bg-3 px-2 py-0.5 text-[11px] text-ink-2">Level {k.creator_level}</span>
        {k.kategori.slice(0, 2).map((n) => <span key={n} className="rounded-[6px] bg-bg-3 px-2 py-0.5 text-[11px] text-ink-2">{n}</span>)}
        {k.alasan.map((a) => <span key={a} className="rounded-[6px] bg-success-bg px-2 py-0.5 text-[11px] text-success">{a}</span>)}
      </div>
      <div className="text-[11px] text-ink-3">
        {k.minggu_tercatat >= 4 ? `GMV ada di ${Math.round((k.konsisten ?? 0) * 4)} dari 4 minggu terakhir` : `Riwayat ${k.minggu_tercatat} minggu, konsistensi dinilai setelah 4 minggu`}
      </div>
    </div>
  )
}

function DaftarKandidat() {
  const q = useInfiniteQuery({
    queryKey: ['affiliate-kandidat'],
    queryFn: ({ pageParam }) => getAffiliateKandidat(pageParam),
    initialPageParam: 0,
    getNextPageParam: (last) => last.berikutnya ?? undefined,
    staleTime: 5 * 60_000,
  })
  const ujung = useRef<HTMLDivElement>(null)
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = q
  useEffect(() => {
    const el = ujung.current
    if (!el || !hasNextPage) return
    const obs = new IntersectionObserver((e) => { if (e[0].isIntersecting && !isFetchingNextPage) fetchNextPage() }, { rootMargin: '400px' })
    obs.observe(el)
    return () => obs.disconnect()
  }, [hasNextPage, isFetchingNextPage, fetchNextPage])

  if (q.isLoading) return <Spinner />
  if (q.isError) return <p className="rounded-xl bg-danger-bg p-4 text-sm text-danger">Kandidat tidak bisa dimuat.</p>
  const awal = q.data?.pages[0]
  if (awal?.status === 'migrasi_belum') return <p className="rounded-xl bg-warning-bg p-4 text-sm text-warning">Tabel kandidat belum dibuat, migrasi 060 belum diterapkan di database.</p>
  const items = q.data?.pages.flatMap((p) => p.items) ?? []
  const pt = awal?.putaran
  return (
    <div className="space-y-3">
      <p className="text-xs tabular-nums text-ink-3">
        {fmtNum(awal?.lolos)} lolos syarat dari {fmtNum(awal?.total_dipindai)} kreator dipindai
        {pt?.putaran_mulai ? ` · pemindaian berjalan (halaman ${pt.halaman})` : ''}
      </p>
      {items.length === 0 && (
        <p className="rounded-xl border border-border bg-bg-2 p-4 text-sm text-ink-2">
          {awal?.total_dipindai ? 'Belum ada kreator yang lolos semua syarat.' : 'Pemindaian pertama sedang berjalan di latar, satu halaman tiap ±4 menit. Kembali lagi nanti.'}
        </p>
      )}
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {items.map((k) => <KartuKandidat key={k.username} k={k} />)}
      </div>
      <div ref={ujung} className="flex justify-center py-4">{isFetchingNextPage && <Spinner />}</div>
    </div>
  )
}

function Spinner() {
  return <IkonUlang size={18} strokeWidth={1.5} className="animate-spin text-ink-3" aria-label="Memuat" />
}

function DaftarTikTok({ tab, status = '' }: { tab: 'kolaborasi' | 'sampel'; status?: string }) {
  const q = useInfiniteQuery<AffiliateResponse<AffiliateKolaborasi | AffiliateSampel>>({
    queryKey: ['affiliate', tab, status],
    queryFn: ({ pageParam }) => (tab === 'kolaborasi' ? getAffiliateKolaborasi(pageParam as string) : getAffiliateSampel(pageParam as string, status)).then((r) => r.data),
    initialPageParam: '',
    getNextPageParam: (last) => (last.status === 'sukses' && last.halaman_berikutnya) || undefined,
    retry: false, staleTime: 60_000,
  })
  const ujung = useRef<HTMLDivElement>(null)
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = q
  useEffect(() => {
    const el = ujung.current
    if (!el || !hasNextPage) return
    const obs = new IntersectionObserver((e) => { if (e[0].isIntersecting && !isFetchingNextPage) fetchNextPage() }, { rootMargin: '400px' })
    obs.observe(el)
    return () => obs.disconnect()
  }, [hasNextPage, isFetchingNextPage, fetchNextPage])

  if (q.isLoading) return <div className="flex justify-center py-8"><Spinner /></div>
  if (q.isError) return <p className="rounded-xl bg-danger-bg p-4 text-sm text-danger">Data affiliate tidak bisa dimuat. Periksa koneksi lalu coba lagi.</p>
  const halaman = q.data?.pages ?? []
  const awal = halaman[0]
  const akhir = halaman[halaman.length - 1]
  if (awal && awal.status !== 'sukses' && awal.status !== 'kosong') {
    return <div className="rounded-xl bg-warning-bg p-4 text-sm text-warning">{PESAN_STATUS[awal.status ?? ''] ?? 'Status data tidak dikenali.'}{awal.request_id && <div className="mt-1 text-xs [overflow-wrap:anywhere]">ID permintaan: {awal.request_id}</div>}</div>
  }
  const semuaData = halaman.flatMap((p) => (p.status === 'sukses' ? p.data ?? [] : []))
  const data = tab === 'kolaborasi' ? (semuaData as AffiliateKolaborasi[]).filter((i) => i.product?.status === 'LIVE') : semuaData
  if (awal?.status === 'kosong' || (data.length === 0 && !hasNextPage)) {
    return <p className="rounded-xl border border-border bg-bg-2 p-4 text-sm text-ink-2">{status === 'PENDING' ? 'Tidak ada kreator yang sedang meminta sampel.' : 'Tidak ada data.'}</p>
  }
  return (
    <div className="space-y-3">
      <p className="text-xs tabular-nums text-ink-3">{fmtNum(data.length)} {tab === 'kolaborasi' ? 'produk aktif' : 'dimuat'}</p>
      <div className="rounded-xl border border-border bg-bg-2">
        {tab === 'kolaborasi' ? <TabelProduk data={data as AffiliateKolaborasi[]} /> : <DaftarSampel data={data as AffiliateSampel[]} />}
      </div>
      <div ref={ujung} className="flex justify-center py-4">
        {isFetchingNextPage && <Spinner />}
        {akhir && akhir.status !== 'sukses' && (
          <button type="button" onClick={() => fetchNextPage()} className="text-xs text-ink-3 hover:text-ink">{PESAN_STATUS[akhir.status ?? ''] ?? 'Gagal memuat'} coba lagi</button>
        )}
      </div>
    </div>
  )
}

function StatusUndangan() {
  const q = useQuery<UndanganStatusResponse>({
    queryKey: ['affiliate-undangan-status'],
    queryFn: getAffiliateUndanganStatus,
    staleTime: 60_000,
  })
  if (q.isLoading) return <div className="flex justify-center py-4"><Spinner /></div>
  if (q.isError) {
    return (
      <div className="rounded-xl bg-danger-bg p-4 text-sm text-danger">
        Status undangan tidak bisa dimuat dari TikTok. Coba lagi nanti.
      </div>
    )
  }
  const kolab = q.data?.kolaborasi ?? []
  if (!kolab.length) {
    return <div className="rounded-xl bg-bg-2 p-4 text-sm text-ink-3">Belum ada undangan terkirim.</div>
  }
  const semua = kolab.flatMap((k) => k.kreator ?? [])
  const memajang = semua.filter((c) => (c.produk_dipajang ?? 0) > 0).length
  const berkonten = semua.filter((c) => (c.produk_konten ?? 0) > 0).length
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h3 className="text-sm font-semibold text-ink">Undangan terkirim</h3>
        <span className="text-xs text-ink-2">
          {fmtNum(semua.length)} kreator diundang · {fmtNum(memajang)} sudah memajang produk · {fmtNum(berkonten)} sudah membuat konten
        </span>
      </div>
      <p className="text-xs text-ink-3">
        Status TikTok hanya "NORMAL"; respons kreator terlihat dari produk dipajang dan konten.
      </p>
      <div className="overflow-x-auto rounded-xl border border-border bg-bg-2">
        <table className="w-full min-w-[560px] text-sm">
          <thead>
            <tr className="text-xs text-ink-3">
              <th className="border-b border-border px-4 py-3 text-left font-normal">Kreator</th>
              <th className="border-b border-border px-4 py-3 text-left font-normal">Dikirim</th>
              <th className="border-b border-border px-4 py-3 text-left font-normal">Status</th>
              <th className="border-b border-border px-4 py-3 text-right font-normal">Produk dipajang</th>
              <th className="border-b border-border px-4 py-3 text-right font-normal">Konten</th>
            </tr>
          </thead>
          <tbody>
            {kolab.flatMap((k) =>
              k.galat
                ? [(
                    <tr key={k.id}>
                      <td colSpan={5} className="px-4 py-2 text-xs text-danger">Kolaborasi {k.id}: {k.galat}</td>
                    </tr>
                  )]
                : (k.kreator ?? []).map((c) => (
                    <tr key={`${k.id}-${c.username}`} className="border-b border-border/50 last:border-0">
                      <td className="px-4 py-2 text-ink">{c.nama || c.username}</td>
                      <td className="px-4 py-2 text-ink-2">{new Date(k.dikirim).toLocaleDateString('id-ID')}</td>
                      <td className="px-4 py-2 text-ink-2">{c.status}</td>
                      <td className="px-4 py-2 text-right tabular-nums text-ink">{fmtNum(c.produk_dipajang ?? 0)}</td>
                      <td className="px-4 py-2 text-right tabular-nums text-ink">{fmtNum(c.produk_konten ?? 0)}</td>
                    </tr>
                  )),
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function TabUndangan() {
  const q = useQuery<UndanganRencanaResponse>({
    queryKey: ['affiliate-undangan-rencana'],
    queryFn: getAffiliateUndanganRencana,
    staleTime: 60_000,
  })

  if (q.isLoading) return <div className="flex justify-center py-8"><Spinner /></div>
  if (q.isError) {
    return (
      <div className="rounded-xl bg-danger-bg p-4 text-sm text-danger">
        Rencana undangan tidak bisa dimuat. Periksa koneksi lalu coba lagi.
      </div>
    )
  }

  const d = q.data
  if (d?.status === 'migrasi_belum') {
    return (
      <div className="rounded-xl bg-warning-bg p-4 text-sm text-warning">
        {d.pesan || 'Terapkan migrasi 061_kreator_undangan.sql di database.'}
      </div>
    )
  }

  const batas = d?.batas
  const dilewati = d?.dilewati
  const kreator = d?.kreator ?? []
  const produk = d?.produk ?? []
  const lolosSyarat = d?.kandidat_lolos_syarat ?? 0

  return (
    <div className="space-y-6">
      <StatusUndangan />
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-warning/30 bg-warning-bg px-4 py-3 text-sm text-warning">
        <div className="flex items-center gap-2">
          <span className="rounded-md bg-warning/20 px-2 py-0.5 text-xs font-semibold tracking-wider text-warning">
            CALON
          </span>
          <span>Calon berikutnya, kreator di bawah ini belum diundang.</span>
        </div>
        <button
          type="button"
          onClick={() => q.refetch()}
          className="inline-flex items-center gap-1.5 text-xs text-ink-2 hover:text-ink"
        >
          <IkonUlang size={13} strokeWidth={1.5} className={q.isFetching ? 'animate-spin' : ''} />
          Hitung ulang
        </button>
      </div>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-xl border border-border bg-bg-2 p-4">
          <div className="text-xs text-ink-3">Kandidat lolos syarat</div>
          <div className="mt-1 text-2xl font-semibold tabular-nums text-ink">{fmtNum(lolosSyarat)}</div>
          <div className="mt-0.5 text-[11px] text-ink-3">Koleksi latar belakang</div>
        </div>
        <div className="rounded-xl border border-border bg-bg-2 p-4">
          <div className="text-xs text-ink-3">Siap diundang hari ini</div>
          <div className="mt-1 text-2xl font-semibold tabular-nums text-accent">{fmtNum(kreator.length)}</div>
          <div className="mt-0.5 text-[11px] text-ink-3">Batas kuota {batas?.per_hari ?? 10}/hari</div>
        </div>
        <div className="rounded-xl border border-border bg-bg-2 p-4">
          <div className="text-xs text-ink-3">Kandidat dilewati</div>
          <div className="mt-1 text-2xl font-semibold tabular-nums text-ink">
            {fmtNum((dilewati?.terlalu_besar ?? 0) + (dilewati?.sudah_diundang ?? 0) + (dilewati?.tanpa_id ?? 0))}
          </div>
          <div className="mt-0.5 text-[11px] text-ink-3">
            {dilewati?.terlalu_besar ? `${dilewati.terlalu_besar} terlalu besar` : ''}
            {dilewati?.sudah_diundang ? ` · ${dilewati.sudah_diundang} pernah diundang` : ''}
            {dilewati?.tanpa_id ? ` · ${dilewati.tanpa_id} belum ada ID` : ''}
          </div>
        </div>
        <div className="rounded-xl border border-border bg-bg-2 p-4">
          <div className="text-xs text-ink-3">Biaya TikTok toko</div>
          <div className="mt-1 text-2xl font-semibold tabular-nums text-ink">
            {persen(batas?.biaya_marketplace_pct)}
          </div>
          <div className="mt-0.5 truncate text-[11px] text-ink-3" title={batas?.sumber_biaya}>
            {batas?.sumber_biaya || 'terukur'}
          </div>
        </div>
      </div>

      <div className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-base font-medium text-ink">Kreator yang akan diundang ({kreator.length})</h2>
          <span className="text-xs text-ink-3">
            Maks pengikut {ringkas(batas?.maks_pengikut)}
            {batas?.maks_gmv_usd != null && ` · maks GMV $${ringkas(batas.maks_gmv_usd)}`}
          </span>
        </div>

        {kreator.length === 0 ? (
          <p className="rounded-xl border border-border bg-bg-2 p-4 text-sm text-ink-2">
            Belum ada kreator yang memenuhi kriteria undangan hari ini. Pastikan pengumpul kandidat sudah berjalan dan migrasi diterapkan.
          </p>
        ) : (
          <>
            <div className="divide-y divide-border rounded-xl border border-border bg-bg-2 md:hidden">
              {kreator.map((k, idx) => (
                <div key={k.username || idx} className="space-y-2 p-4 text-sm">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="truncate font-medium text-ink">{k.nickname || k.username || '—'}</div>
                      <Profil username={k.username} />
                    </div>
                    <span className="rounded-[6px] bg-bg-3 px-2 py-0.5 text-xs text-ink-2">
                      Level {k.creator_level ?? '—'}
                    </span>
                  </div>
                  <div className="grid grid-cols-3 gap-2 pt-1 text-xs">
                    <Angka label="Pengikut" nilai={ringkas(k.follower_count)} />
                    <Angka
                      label="GMV kreator"
                      nilai={
                        typeof k.gmv === 'object'
                          ? uang(k.gmv)
                          : k.gmv != null
                            ? `USD ${ringkas(Number(k.gmv))}`
                            : '—'
                      }
                    />
                    <Angka label={k.sumber === 'terbukti' ? 'Terjual 60 hari' : 'Skor toko'}
                      nilai={k.sumber === 'terbukti' ? `${fmtNum(k.qty ?? 0)} pcs` : k.skor != null ? String(Math.round(k.skor)) : '—'} />
                  </div>
                </div>
              ))}
            </div>

            <div className="hidden rounded-xl border border-border bg-bg-2 md:block">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="text-xs text-ink-3">
                    <th className="border-b border-border px-4 py-3 font-normal">Kreator</th>
                    <th className="border-b border-border px-4 py-3 font-normal">Level</th>
                    <th className="border-b border-border px-4 py-3 text-right font-normal">Pengikut</th>
                    <th className="border-b border-border px-4 py-3 text-right font-normal">GMV kreator</th>
                    <th className="border-b border-border px-4 py-3 text-right font-normal">Skor / terjual</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border text-ink-2">
                  {kreator.map((k, idx) => (
                    <tr key={k.username || idx}>
                      <td className="px-4 py-3">
                        <div className="font-medium text-ink">{k.nickname || k.username || '—'}</div>
                        <Profil username={k.username} />
                      </td>
                      <td className="px-4 py-3">
                        <span className="rounded-[6px] bg-bg-3 px-2 py-0.5 text-xs text-ink-2">
                          Level {k.creator_level ?? '—'}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums">{fmtNum(k.follower_count)}</td>
                      <td className="px-4 py-3 text-right tabular-nums">
                        {typeof k.gmv === 'object'
                          ? uang(k.gmv)
                          : k.gmv != null
                            ? `USD ${ringkas(Number(k.gmv))}`
                            : '—'}
                      </td>
                      <td className="px-4 py-3 text-right font-medium tabular-nums text-accent">
                        {k.sumber === 'terbukti' ? `${fmtNum(k.qty ?? 0)} pcs terjual` : k.skor != null ? Math.round(k.skor) : '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>

      <div className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-base font-medium text-ink">Produk & Usulan Komisi ({produk.length})</h2>
          <span className="text-xs text-ink-3">
            Harga riwayat 60 hari · HPP bulk · komisi minimum 10% s.d. 15%
          </span>
        </div>

        {produk.length === 0 ? (
          <p className="rounded-xl border border-border bg-bg-2 p-4 text-sm text-ink-2">
            Belum ada produk kolaborasi yang terdaftar atau dapat dinilai.
          </p>
        ) : (
          <>
            <div className="divide-y divide-border rounded-xl border border-border bg-bg-2 md:hidden">
              {produk.map((p, idx) => (
                <div key={p.product_id || idx} className="space-y-2 p-4 text-sm">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="font-medium text-ink">{p.nama || '—'}</div>
                      <div className="text-xs text-ink-3">ID: {p.product_id}</div>
                    </div>
                    <span
                      className={`inline-block rounded-[6px] px-2 py-0.5 text-xs font-medium ${
                        p.layak ? 'bg-success-bg text-success' : 'bg-bg-3 text-ink-3'
                      }`}
                    >
                      {p.layak ? 'Layak' : 'Belum layak'}
                    </span>
                  </div>
                  <div className="flex flex-wrap justify-between gap-2 text-xs">
                    <span>Harga: <strong className="text-ink">{p.harga != null ? fmtRp(p.harga) : '—'}</strong></span>
                    <span>HPP: <strong className="text-ink">{p.hpp != null ? fmtRp(p.hpp) : '—'}</strong></span>
                    <span>Stok: <strong className="text-ink">{fmtNum(p.stok)}</strong></span>
                  </div>
                  <div className="flex flex-wrap justify-between gap-2 border-t border-border pt-2 text-xs">
                    <span>Komisi terbuka: <span className="text-ink">{persen(p.komisi_terbuka_pct)}</span></span>
                    <span>
                      Usulan undangan:{' '}
                      <span className={`font-semibold ${p.komisi_undangan_pct ? 'text-accent' : 'text-ink-3'}`}>
                        {persen(p.komisi_undangan_pct)}
                      </span>
                    </span>
                  </div>
                </div>
              ))}
            </div>

            <div className="hidden rounded-xl border border-border bg-bg-2 md:block">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="text-xs text-ink-3">
                    <th className="border-b border-border px-4 py-3 font-normal">Produk</th>
                    <th className="border-b border-border px-4 py-3 text-right font-normal">Harga jual nyata</th>
                    <th className="border-b border-border px-4 py-3 text-right font-normal">HPP</th>
                    <th className="border-b border-border px-4 py-3 text-right font-normal">Stok aktif</th>
                    <th className="border-b border-border px-4 py-3 text-right font-normal">Komisi terbuka</th>
                    <th className="border-b border-border px-4 py-3 text-right font-normal">Usulan undangan</th>
                    <th className="border-b border-border px-4 py-3 text-center font-normal">Kelayakan</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border text-ink-2">
                  {produk.map((p, idx) => (
                    <tr key={p.product_id || idx}>
                      <td className="max-w-[280px] px-4 py-3">
                        <div className="truncate font-medium text-ink" title={p.nama}>{p.nama || '—'}</div>
                        <div className="text-xs text-ink-3">ID: {p.product_id}</div>
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums">{p.harga != null ? fmtRp(p.harga) : '—'}</td>
                      <td className="px-4 py-3 text-right tabular-nums">{p.hpp != null ? fmtRp(p.hpp) : '—'}</td>
                      <td className="px-4 py-3 text-right tabular-nums">{fmtNum(p.stok)}</td>
                      <td className="px-4 py-3 text-right tabular-nums">{persen(p.komisi_terbuka_pct)}</td>
                      <td className="px-4 py-3 text-right font-semibold tabular-nums text-accent">
                        {p.komisi_undangan_pct ? persen(p.komisi_undangan_pct) : '—'}
                      </td>
                      <td className="px-4 py-3 text-center">
                        <span
                          className={`inline-block rounded-[6px] px-2 py-0.5 text-xs font-medium ${
                            p.layak ? 'bg-success-bg text-success' : 'bg-bg-3 text-ink-3'
                          }`}
                        >
                          {p.layak ? 'Layak' : 'Belum layak'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </div>
  )
}

function TabSampel() {
  const [status, setStatus] = useState('PENDING')
  return (
    <div className="space-y-3">
      <div className="tabbar gap-2" role="group" aria-label="Status permintaan">
        {FILTER_SAMPEL.map(([k, l]) => (
          <button key={k} type="button" onClick={() => setStatus(k)} aria-pressed={status === k}
            className={`rounded-[6px] border px-3 py-1 text-xs transition-colors ${status === k ? 'border-accent bg-accent/10 text-accent' : 'border-border bg-bg-2 text-ink-2 hover:text-ink'}`}>
            {l}
          </button>
        ))}
      </div>
      <DaftarTikTok key={status} tab="sampel" status={status} />
    </div>
  )
}

export default function Affiliate() {
  const [params] = useSearchParams()
  // ?tab=sampel opens straight on sample requests (link in the sample-request email)
  const [tab, setTab] = useState<Tab>(() => (params.get('tab') ?? '') in TAB ? params.get('tab') as Tab : 'kolaborasi')
  const [mp, setMp] = useState<'tiktok' | 'shopee'>('tiktok')
  return (
    <div className="min-w-0 w-full space-y-5 px-4 py-6 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-display text-3xl text-ink">Affiliate</h1>
        <Segmen label="Marketplace" nilai={mp} onPilih={setMp}
          pilihan={[{ key: 'tiktok', label: 'TikTok' }, { key: 'shopee', label: 'Shopee' }]} />
      </div>

      {mp === 'shopee' ? <AffiliateShopee /> : <>

      <div className="tabbar rounded-lg bg-bg-3 p-1 sm:inline-flex" role="tablist" aria-label="Data affiliate">
        {(Object.keys(TAB) as Tab[]).map((t) => (
          <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            className={`rounded-md px-4 py-1.5 text-sm transition-colors ${tab === t ? 'bg-bg-2 text-ink ring-1 ring-border-2' : 'text-ink-2 hover:text-ink'}`}>
            {TAB[t].label}
          </button>
        ))}
      </div>

      <p className="max-w-3xl text-sm text-ink-2">{TAB[tab].jelas}</p>

      {tab === 'terbukti' ? (
        <TabTerbukti />
      ) : tab === 'kreator' ? (
        <DaftarKandidat />
      ) : tab === 'sampel' ? (
        <TabSampel />
      ) : tab === 'undangan' ? (
        <TabUndangan />
      ) : (
        <DaftarTikTok key={tab} tab={tab} />
      )}
      </>}
    </div>
  )
}
