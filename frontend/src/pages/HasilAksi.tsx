import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { RefreshCw as IkonUlang } from 'lucide-react'
import { getHasilAksi, type HasilAksiItem, type VerdictAksi } from '@/api'
import { fmtNum, fmtRp } from '@/utils/formatters'

const VERDICT: Record<VerdictAksi, { label: string; cls: string }> = {
  naik: { label: 'Penjualan naik', cls: 'bg-success-bg text-success' },
  turun: { label: 'Penjualan turun', cls: 'bg-danger-bg text-danger' },
  datar: { label: 'Tidak berubah', cls: 'bg-bg-3 text-ink-2' },
  menunggu: { label: 'Belum 7 hari', cls: 'bg-bg-3 text-ink-3' },
  tidak_laku: { label: 'Tidak laku', cls: 'bg-bg-3 text-ink-3' },
  data_sedikit: { label: 'Data sedikit', cls: 'bg-bg-3 text-ink-3' },
  menjual: { label: 'Sudah menjual', cls: 'bg-success-bg text-success' },
  belum_menjual: { label: 'Belum menjual', cls: 'bg-warning-bg text-warning' },
}

const MP: Record<string, string> = { tiktok: 'TikTok', shopee: 'Shopee', lazada: 'Lazada' }
const tgl = (s: string) => new Date(s).toLocaleDateString('id-ID', { day: 'numeric', month: 'short' })
const rentang = (r?: number[] | null) => (!r ? '—' : r[0] === r[1] ? fmtRp(r[0]) : `${fmtRp(r[0])}–${fmtRp(r[1])}`)
const perHari = (n?: number | null) => (n == null ? '—' : new Intl.NumberFormat('id-ID', { maximumFractionDigits: 1 }).format(n))

function Lencana({ v, undangan = false }: { v: VerdictAksi; undangan?: boolean }) {
  const x = v === 'menunggu' && undangan ? { ...VERDICT.menunggu, label: 'Belum 14 hari' }
    : VERDICT[v] ?? { label: v, cls: 'bg-bg-3 text-ink-3' }
  return <span className={`inline-block whitespace-nowrap rounded-[6px] px-2 py-0.5 text-xs font-medium ${x.cls}`}>{x.label}</span>
}

function Kartu({ label, nilai, sub, cls = 'text-ink' }: { label: string; nilai: number; sub: string; cls?: string }) {
  return (
    <div className="rounded-xl border border-border bg-bg-2 p-4">
      <div className="text-xs text-ink-3">{label}</div>
      <div className={`mt-1 text-2xl font-semibold tabular-nums ${cls}`}>{fmtNum(nilai)}</div>
      <div className="mt-0.5 truncate text-[11px] text-ink-3">{sub}</div>
    </div>
  )
}

function TabelHarga({ data }: { data: HasilAksiItem[] }) {
  if (!data.length) return <p className="rounded-xl border border-border bg-bg-2 p-4 text-sm text-ink-2">Belum ada perubahan harga yang bisa dinilai (60 hari).</p>
  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-bg-2">
      <table className="w-full min-w-[720px] text-left text-sm">
        <thead><tr className="text-xs text-ink-3">
          <th className="border-b border-border px-4 py-3 font-normal">Produk</th>
          <th className="border-b border-border px-4 py-3 font-normal">Tanggal</th>
          <th className="border-b border-border px-4 py-3 font-normal">Harga</th>
          <th className="border-b border-border px-4 py-3 text-right font-normal">Pcs/hari sebelum</th>
          <th className="border-b border-border px-4 py-3 text-right font-normal">Pcs/hari sesudah</th>
          <th className="border-b border-border px-4 py-3 text-right font-normal">Toko/hari</th>
          <th className="border-b border-border px-4 py-3 font-normal">Hasil</th>
        </tr></thead>
        <tbody className="divide-y divide-border text-ink-2">
          {data.map((a) => (
            <tr key={`${a.marketplace}-${a.produk}-${a.waktu}`}>
              <td className="px-4 py-3">
                <div className="font-medium capitalize text-ink">{a.produk}</div>
                <div className="text-xs text-ink-3">{MP[a.marketplace] ?? a.marketplace}</div>
              </td>
              <td className="whitespace-nowrap px-4 py-3 text-xs">{tgl(a.waktu)}</td>
              <td className="whitespace-nowrap px-4 py-3 text-xs tabular-nums">
                {rentang(a.harga_dari)} → <span className="text-ink">{rentang(a.harga_ke)}</span>
              </td>
              <td className="px-4 py-3 text-right tabular-nums">{perHari(a.sebelum?.pcs_per_hari)}</td>
              <td className="px-4 py-3 text-right tabular-nums">{perHari(a.sesudah.pcs_per_hari)}</td>
              <td className="whitespace-nowrap px-4 py-3 text-right text-xs tabular-nums text-ink-3">
                {perHari(a.toko_pcs_per_hari?.sebelum)} → {perHari(a.toko_pcs_per_hari?.sesudah)}
              </td>
              <td className="px-4 py-3"><Lencana v={a.verdict} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const TIPE_PROMO: Record<string, string> = { bundle: 'Bundel', addon: 'Add-on', flash: 'Flash sale', voucher: 'Voucher', diskon: 'Diskon', komisi: 'Komisi kreator', judul: 'Judul baru' }

function TabelPromo({ data }: { data: HasilAksiItem[] }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-bg-2">
      <table className="w-full min-w-[720px] text-left text-sm">
        <thead><tr className="text-xs text-ink-3">
          <th className="border-b border-border px-4 py-3 font-normal">Promo</th>
          <th className="border-b border-border px-4 py-3 font-normal">Periode</th>
          <th className="border-b border-border px-4 py-3 text-right font-normal">Pcs/hari sebelum</th>
          <th className="border-b border-border px-4 py-3 text-right font-normal">Pcs/hari selama</th>
          <th className="border-b border-border px-4 py-3 text-right font-normal">Toko/hari</th>
          <th className="border-b border-border px-4 py-3 font-normal">Hasil</th>
        </tr></thead>
        <tbody className="divide-y divide-border text-ink-2">
          {data.map((a) => (
            <tr key={`${a.marketplace}-${a.nama}-${a.waktu}`}>
              <td className="max-w-[280px] px-4 py-3">
                <div className="truncate font-medium text-ink" title={a.nama}>{a.nama}</div>
                <div className="truncate text-xs capitalize text-ink-3">{TIPE_PROMO[a.tipe ?? ''] ?? a.tipe} · {MP[a.marketplace] ?? a.marketplace} · {a.produk}</div>
              </td>
              <td className="whitespace-nowrap px-4 py-3 text-xs">{tgl(a.waktu)} – {a.berakhir ? tgl(a.berakhir) : '—'}</td>
              <td className="px-4 py-3 text-right tabular-nums">{perHari(a.sebelum?.pcs_per_hari)}</td>
              <td className="px-4 py-3 text-right tabular-nums">{perHari(a.sesudah.pcs_per_hari)}</td>
              <td className="whitespace-nowrap px-4 py-3 text-right text-xs tabular-nums text-ink-3">
                {perHari(a.toko_pcs_per_hari?.sebelum)} → {perHari(a.toko_pcs_per_hari?.sesudah)}
              </td>
              <td className="px-4 py-3"><Lencana v={a.verdict} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function TabelUndangan({ data }: { data: HasilAksiItem[] }) {
  if (!data.length) return <p className="rounded-xl border border-border bg-bg-2 p-4 text-sm text-ink-2">Belum ada undangan kreator 60 hari terakhir.</p>
  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-bg-2">
      <table className="w-full min-w-[560px] text-left text-sm">
        <thead><tr className="text-xs text-ink-3">
          <th className="border-b border-border px-4 py-3 font-normal">Kreator</th>
          <th className="border-b border-border px-4 py-3 font-normal">Diundang</th>
          <th className="border-b border-border px-4 py-3 text-right font-normal">Terjual sesudah</th>
          <th className="border-b border-border px-4 py-3 text-right font-normal">Omzet</th>
          <th className="border-b border-border px-4 py-3 font-normal">Hasil</th>
        </tr></thead>
        <tbody className="divide-y divide-border text-ink-2">
          {data.map((a) => (
            <tr key={`${a.marketplace}-${a.kreator}`}>
              <td className="px-4 py-3">
                <div className="font-medium text-ink">{a.kreator}</div>
                <div className="text-xs text-ink-3">{MP[a.marketplace] ?? a.marketplace}</div>
              </td>
              <td className="whitespace-nowrap px-4 py-3 text-xs">{tgl(a.waktu)}</td>
              <td className="px-4 py-3 text-right tabular-nums">{fmtNum(a.sesudah.pcs)} pcs</td>
              <td className="px-4 py-3 text-right tabular-nums">{fmtRp(a.sesudah.omzet)}</td>
              <td className="px-4 py-3"><Lencana v={a.verdict} undangan /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function HasilAksi() {
  const [segar, setSegar] = useState(false)
  const [semua, setSemua] = useState(false)
  const q = useQuery({ queryKey: ['hasil-aksi', segar], queryFn: () => getHasilAksi(segar), staleTime: 10 * 60_000 })
  if (q.isLoading) return <p className="text-sm text-ink-3">Memuat hasil aksi…</p>
  if (q.isError || !q.data) return <p className="rounded-xl bg-danger-bg p-4 text-sm text-danger">Hasil aksi tidak bisa dimuat.</p>
  const d = q.data
  const harga = d.aksi.filter((a) => a.jenis === 'harga')
  // Prices set on products that sold nothing before or after (e.g. new Lazada listings) say nothing about the price.
  const hargaDinilai = harga.filter((a) => a.verdict !== 'tidak_laku')
  const tidakLaku = harga.length - hargaDinilai.length
  const undangan = d.aksi.filter((a) => a.jenis === 'undangan')
  const promo = d.aksi.filter((a) => a.jenis === 'promo' || a.jenis === 'komisi')
  const judul = d.aksi.filter((a) => a.jenis === 'judul')
  const r = (j: string, v: string) => d.ringkasan[j]?.[v] ?? 0
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Kartu label="Harga & promo: naik" nilai={r('harga', 'naik') + r('promo', 'naik') + r('komisi', 'naik') + r('judul', 'naik')} sub="melebihi tren toko" cls="text-success" />
        <Kartu label="Harga & promo: turun" nilai={r('harga', 'turun') + r('promo', 'turun') + r('komisi', 'turun') + r('judul', 'turun')} sub="di bawah tren toko"
          cls={r('harga', 'turun') + r('promo', 'turun') + r('komisi', 'turun') + r('judul', 'turun') ? 'text-danger' : 'text-ink'} />
        <Kartu label="Kreator sudah menjual" nilai={r('undangan', 'menjual')} sub={`dari ${fmtNum(undangan.length)} diundang`} cls="text-success" />
        <Kartu label="Menunggu dinilai" nilai={r('harga', 'menunggu') + r('promo', 'menunggu') + r('komisi', 'menunggu') + r('judul', 'menunggu') + r('undangan', 'menunggu')} sub="aksi < 7 hari / undangan < 14 hari" />
      </div>
      {Object.keys(d.galat).length > 0 && (
        <p className="text-xs text-warning">Sebagian tidak terbaca: {Object.keys(d.galat).join(', ')}</p>
      )}
      <div className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-base font-medium text-ink">Perubahan harga ({hargaDinilai.length})</h2>
          <button type="button" onClick={() => (segar ? q.refetch() : setSegar(true))}
            className="inline-flex items-center gap-1.5 text-xs text-ink-2 hover:text-ink">
            <IkonUlang size={13} strokeWidth={1.5} className={q.isFetching ? 'animate-spin' : ''} /> Hitung ulang
          </button>
        </div>
        <TabelHarga data={semua ? harga : hargaDinilai} />
        {tidakLaku > 0 && (
          <button type="button" onClick={() => setSemua((x) => !x)} className="text-xs text-ink-3 hover:text-ink">
            {semua ? 'Sembunyikan' : 'Tampilkan'} {fmtNum(tidakLaku)} perubahan pada produk yang tidak laku sebelum maupun sesudah
          </button>
        )}
      </div>
      {promo.length > 0 && (
        <div className="space-y-3">
          <h2 className="text-base font-medium text-ink">Promo & komisi ({promo.length})</h2>
          <TabelPromo data={promo} />
        </div>
      )}
      {judul.length > 0 && (
        <div className="space-y-3">
          <h2 className="text-base font-medium text-ink">Perubahan judul ({judul.length})</h2>
          <TabelPromo data={judul} />
        </div>
      )}
      <div className="space-y-3">
        <h2 className="text-base font-medium text-ink">Undangan kreator ({undangan.length})</h2>
        <TabelUndangan data={undangan} />
      </div>
    </div>
  )
}
