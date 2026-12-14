import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getBiayaProduk } from '@/api'
import type { BiayaMarketplace as Biaya, BiayaProduk } from '@/api'
import { fmtNum, fmtRp } from '@/utils/formatters'

const MP = [
  { k: 'tiktok', n: 'TikTok Shop' },
  { k: 'shopee', n: 'Shopee' },
  { k: 'lazada', n: 'Lazada' },
] as const
const HARI = [30, 60, 90, 120, 180]

const persen = (v: number) => `${v.toLocaleString('id-ID', { maximumFractionDigits: 2 })}%`
const nilai = (b: Biaya) => (b.jenis === 'tetap' ? fmtRp(b.rp) : persen(b.persen))
const porsiTxt = (p: number) => `${Math.round(p * 100)}%`

function perkiraan(d: BiayaProduk): number | null {
  if (!d.biaya.length || !d.harga_median) return null
  return d.biaya.reduce((t, b) => t + (b.jenis === 'tetap' ? (b.rp / d.harga_median!) * 100 : b.persen) * b.porsi, 0)
}

const GRUP = [
  { judul: 'Hampir selalu ada (≥ 90% pesanan)', min: 0.9, maks: 1.01 },
  { judul: 'Sering (50–89%)', min: 0.5, maks: 0.9 },
  { judul: 'Kadang atau jarang (< 50%)', min: 0, maks: 0.5 },
]

function Kartu({ mp, nama, hari, produk }: { mp: string; nama: string; hari: number; produk: string }) {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['biaya-marketplace', mp, hari, produk],
    queryFn: () => getBiayaProduk(mp, produk || undefined, hari).then((r) => r.data),
    staleTime: 5 * 60_000,
  })
  const total = data ? perkiraan(data) : null
  const urut = [...(data?.biaya ?? [])].sort((a, b) => b.porsi - a.porsi || b.persen - a.persen)

  return (
    <div className="rounded-xl border border-border bg-bg-2 p-4">
      <div className="mb-3 flex items-baseline justify-between gap-2">
        <h2 className="text-base font-semibold text-ink">{nama}</h2>
        {data && data.sumber !== 'kosong' && (
          <span className="text-xs text-ink-3">
            {fmtNum(data.pesanan ?? data.baris)} pesanan · harga median {fmtRp(data.harga_median ?? 0)}
          </span>
        )}
      </div>

      {isLoading && <p className="text-sm text-ink-3">Memuat…</p>}
      {isError && <p className="text-sm text-danger">Tidak bisa dimuat.</p>}
      {data?.sumber === 'kosong' && (
        <p className="text-sm text-ink-3">
          Belum ada pesanan yang sudah cair di marketplace ini, jadi belum ada potongan yang bisa diukur.
        </p>
      )}
      {data && data.sumber !== 'kosong' && (
        <>
          <div className="mb-3 rounded-lg bg-bg-3 px-3 py-2 text-sm">
            <span className="text-ink-3">Rata-rata potongan per pesanan: </span>
            <span className="font-semibold text-ink">{total == null ? '—' : persen(total)}</span>
            {produk && data.sumber === 'toko' && (
              <p className="mt-1 text-xs text-warning">
                Pesanan produk "{produk}" kurang dari 10, jadi memakai rata-rata seluruh toko.
              </p>
            )}
            {produk && data.sumber === 'produk' && <p className="mt-1 text-xs text-ink-3">Khusus produk "{produk}".</p>}
          </div>
          {GRUP.map((g) => {
            const isi = urut.filter((b) => b.porsi >= g.min && b.porsi < g.maks)
            if (!isi.length) return null
            return (
              <div key={g.judul} className="mb-3 last:mb-0">
                <p className="mb-1 text-xs font-semibold tracking-wide text-ink-3">{g.judul}</p>
                <ul className="divide-y divide-border/50">
                  {isi.map((b) => (
                    <li key={b.kode} className="flex items-start justify-between gap-3 py-2 text-sm">
                      <div className="min-w-0">
                        <p className="text-ink">
                          {b.label}
                          {b.afiliasi && <span className="ml-1 rounded bg-accent/10 px-1.5 text-[11px] text-accent">affiliate</span>}
                        </p>
                        {b.keterangan && <p className="text-xs text-ink-3">{b.keterangan}</p>}
                      </div>
                      <div className="shrink-0 text-right">
                        <p className="tabular-nums text-ink">{nilai(b)}</p>
                        <p className="text-xs tabular-nums text-ink-3">muncul di {porsiTxt(b.porsi)}</p>
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            )
          })}
        </>
      )}
    </div>
  )
}

export default function BiayaMarketplace() {
  const [hari, setHari] = useState(120)
  const [kata, setKata] = useState('')
  const [produk, setProduk] = useState('')

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold text-ink">Biaya Marketplace</h1>
        <p className="mt-1 max-w-3xl text-sm text-ink-2">
          Potongan yang benar-benar muncul di pesanan yang sudah cair, diurutkan dari yang paling sering. "Muncul di"
          adalah bagian pesanan yang kena biaya itu. Persen dihitung dari harga yang dasar potongannya, bukan dari harga
          listing. Biaya tetap (mis. biaya infrastruktur) ditampilkan dalam Rupiah.
        </p>
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <label className="text-sm text-ink-2">
          Periode
          <select
            value={hari}
            onChange={(e) => setHari(Number(e.target.value))}
            className="ml-2 rounded-lg border border-border bg-bg-2 px-3 py-2 text-base text-ink"
          >
            {HARI.map((h) => (
              <option key={h} value={h}>{h} hari</option>
            ))}
          </select>
        </label>
        <form
          className="flex items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            setProduk(kata.trim().toLowerCase())
          }}
        >
          <label className="text-sm text-ink-2">
            Produk (opsional)
            <input
              value={kata}
              onChange={(e) => setKata(e.target.value)}
              placeholder="Cari"
              className="ml-2 w-44 rounded-lg border border-border bg-bg-2 px-3 py-2 text-base text-ink"
            />
          </label>
          <button type="submit" className="rounded-lg bg-accent px-3 py-2 text-sm text-white">Terapkan</button>
          {produk && (
            <button
              type="button"
              onClick={() => { setKata(''); setProduk('') }}
              className="rounded-lg border border-border px-3 py-2 text-sm text-ink-2"
            >
              Semua produk
            </button>
          )}
        </form>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        {MP.map((m) => (
          <Kartu key={m.k} mp={m.k} nama={m.n} hari={hari} produk={produk} />
        ))}
      </div>
    </div>
  )
}
