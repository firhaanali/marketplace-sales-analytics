import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { getKanalAsal, getOptimasiListing } from '@/api'
import { fmtNum, fmtRp } from '@/utils/formatters'
import { namaPendek } from '@/utils/produk'

const KODE: Record<string, { label: string; cara?: string }> = {
  MAIN_IMG_NUMBER_LESS_THAN_FIVE: { label: 'Foto kurang dari 5' },
  SEO_DIAGNOSTIC_ITEM: { label: 'Judul kurang kata kunci' },
  MAIN_IMG_FIRST_IMG_MISSING_PRODUCT_SUBSTANCE: { label: 'Foto utama kurang jelas' },
  MAIN_IMG_FIRST_IMG_PSORIASIS: { label: 'Foto ada logo / tanda air' },
  DESCRIPTION_HAVE_TOO_LONG_PARAGRAPH: { label: 'Paragraf deskripsi terlalu panjang', cara: 'Pecah deskripsi menjadi paragraf pendek atau poin-poin.' },
}

const BAGIAN: Record<string, string> = {
  IMAGE: 'Foto', TITLE: 'Judul', DESCRIPTION: 'Deskripsi', ATTRIBUTE: 'Atribut', VIDEO: 'Video',
  SIZE_CHART: 'Panduan ukuran', PRICE: 'Harga', CATEGORY: 'Kategori',
}

function KartuKanal({ data }: { data: Record<string, { pesanan: number; pcs: number; omzet: number }> }) {
  const baris = [
    { k: 'TIKTOK_SHOP', label: 'TikTok' },
    { k: 'TOKOPEDIA', label: 'Tokopedia' },
  ].filter(b => data[b.k])
  if (!baris.length) return null
  return (
    <div className="grid grid-cols-2 gap-3">
      {baris.map(b => (
        <div key={b.k} className="rounded-xl border border-border bg-bg-2 p-4">
          <div className="text-xs text-ink-3">{b.label} · 30 hari</div>
          <div className="mt-1 text-2xl font-semibold tabular-nums text-ink">{fmtNum(data[b.k].pesanan)} <span className="text-sm font-normal text-ink-3">pesanan</span></div>
          <div className="mt-0.5 text-[11px] tabular-nums text-ink-3">{fmtNum(data[b.k].pcs)} pcs · {fmtRp(data[b.k].omzet)}</div>
        </div>
      ))}
    </div>
  )
}

export default function OptimasiListing() {
  const [semua, setSemua] = useState(false)
  const [kode, setKode] = useState<string | null>(null)
  const { data, isLoading, isError, refetch, isFetching } = useQuery({
    queryKey: ['optimasi-listing'], queryFn: () => getOptimasiListing(), placeholderData: keepPreviousData, staleTime: 30 * 60_000,
  })
  const kanal = useQuery({ queryKey: ['kanal-asal', 30], queryFn: () => getKanalAsal(30), staleTime: 30 * 60_000 })
  if (isLoading) return <p className="text-sm text-ink-3">Memeriksa listing TikTok…</p>
  if (isError || !data) return <div className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">Diagnosis listing tidak bisa dimuat. <button className="underline" onClick={() => refetch()}>Coba lagi</button></div>
  if (data.status !== 'ok') return <p className="text-sm text-ink-2">TikTok belum terhubung.</p>
  const labelKode = (k: string | null | undefined, bagian?: string | null) =>
    KODE[k ?? '']?.label ?? `${BAGIAN[bagian ?? ''] ?? bagian ?? 'Lainnya'}${k ? ` (${k.toLowerCase().replace(/_/g, ' ')})` : ''}`
  const jumlah = new Map<string, { label: string; n: number }>()
  for (const p of data.produk) for (const k of new Set((p.masalah ?? []).map(m => m.kode ?? ''))) {
    const m = (p.masalah ?? []).find(x => (x.kode ?? '') === k)
    const j = jumlah.get(k) ?? { label: labelKode(k, m?.bagian), n: 0 }
    j.n += 1
    jumlah.set(k, j)
  }
  const pilihan = [...jumlah.entries()].sort((a, b) => b[1].n - a[1].n)
  const daftar = (semua && !kode ? data.produk : data.produk.filter(p => p.masalah && p.masalah.length > 0))
    .filter(p => !kode || (p.masalah ?? []).some(m => (m.kode ?? '') === kode))

  return (
    <div className="space-y-4">
      {kanal.data && <KartuKanal data={kanal.data.kanal} />}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-ink-2">
          <span className="font-medium text-ink">{fmtNum(data.perlu_perbaikan ?? 0)}</span> dari {fmtNum(data.produk.length)} produk TikTok perlu diperbaiki
          {data.diperiksa_pada && <span className="text-ink-3"> · diperiksa {new Date(data.diperiksa_pada * 1000).toLocaleString('id-ID', { dateStyle: 'short', timeStyle: 'short' })}</span>}
        </p>
        <label className="flex items-center gap-2 text-sm text-ink-2">
          <input type="checkbox" checked={semua} onChange={e => { setSemua(e.target.checked); if (e.target.checked) setKode(null) }} /> Tampilkan semua produk
        </label>
      </div>
      {pilihan.length > 0 && (
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => setKode(null)}
            className={`rounded-full border px-3 py-1 text-xs ${kode === null ? 'border-accent bg-accent text-white' : 'border-border text-ink-2 hover:text-ink'}`}>
            Semua masalah ({fmtNum(data.perlu_perbaikan ?? 0)})
          </button>
          {pilihan.map(([k, j]) => (
            <button key={k} type="button" onClick={() => setKode(kode === k ? null : k)}
              className={`rounded-full border px-3 py-1 text-xs ${kode === k ? 'border-accent bg-accent text-white' : 'border-border text-ink-2 hover:text-ink'}`}>
              {j.label} ({fmtNum(j.n)})
            </button>
          ))}
        </div>
      )}
      {daftar.length === 0 ? (
        <p className="rounded-xl border border-border bg-bg-2 p-4 text-sm text-ink-2">Tidak ada masalah listing dari TikTok.</p>
      ) : (
        <div className="divide-y divide-border rounded-xl border border-border bg-bg-2">
          {daftar.map(p => (
            <div key={p.product_id} className="flex flex-col gap-2 p-4 md:flex-row md:gap-6">
              <div className="min-w-0 md:w-64 md:shrink-0">
                <div className="truncate font-medium text-ink" title={p.nama ?? undefined}>{namaPendek(p.nama)}</div>
                <div className="text-xs tabular-nums text-ink-3">Terjual 30 hari {fmtNum(p.terjual_30h)} · stok {fmtNum(p.stok)}</div>
              </div>
              <div className="flex-1 space-y-1.5 text-sm">
                {p.masalah == null ? <span className="text-ink-3">Diagnosis tidak terbaca</span>
                  : p.masalah.length === 0 ? <span className="text-ink-3">Tidak ada masalah</span>
                  : p.masalah.map((m, i) => (
                    <div key={i} className="flex gap-2">
                      <span className="h-fit shrink-0 rounded-[6px] bg-warning-bg px-2 py-0.5 text-[11px] font-medium text-warning">{BAGIAN[m.bagian ?? ''] ?? m.bagian ?? '—'}</span>
                      <span className="text-ink-2">
                        <span className="font-medium text-ink">{labelKode(m.kode, m.bagian)}</span>
                        {(m.cara || KODE[m.kode ?? '']?.cara) && <span className="block text-xs">{m.cara || KODE[m.kode ?? '']?.cara}</span>}
                        {m.saran.length > 0 && <span className="block text-xs text-ink-3">Saran: {m.saran.join(' · ')}</span>}
                      </span>
                    </div>
                  ))}
              </div>
            </div>
          ))}
        </div>
      )}
      {(data.galat?.length ?? 0) > 0 && <p className="text-xs text-ink-3">Sebagian produk tidak terbaca dari TikTok.</p>}
      <button onClick={() => getOptimasiListing(true).then(() => refetch())} disabled={isFetching}
        className="text-xs text-ink-3 underline hover:text-ink-2">Periksa ulang sekarang</button>
    </div>
  )
}
