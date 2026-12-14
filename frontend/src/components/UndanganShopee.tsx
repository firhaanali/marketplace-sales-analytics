import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { getUndanganShopee, kirimUndanganShopee, type KreatorShopee } from '@/api'
import { fmtNum, fmtRp } from '@/utils/formatters'
import { namaPendek } from '@/utils/produk'

function galatDari(e: unknown) {
  return (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail ?? 'Gagal menghubungi Shopee'
}

export const ringkas = (n: number) => n >= 1e9 ? `${fmtNum(Math.round(n / 1e8) / 10)} M` : n >= 1e6 ? `${fmtNum(Math.round(n / 1e5) / 10)} jt`
  : n >= 1e3 ? `${fmtNum(Math.round(n / 100) / 10)} rb` : fmtNum(n)
export const rentang = (r?: number[] | null, rp = false) =>
  !r?.length ? '—' : `${rp ? 'Rp' : ''}${ringkas(r[0])}${r[1] != null ? `–${ringkas(r[1])}` : '+'}`

export function FotoKreator({ k, besar = false }: { k: KreatorShopee; besar?: boolean }) {
  const [gagal, setGagal] = useState(false)
  const ukuran = besar ? 'h-12 w-12' : 'h-9 w-9'
  const inisial = (k.nama ?? k.username ?? '?').replace(/[^a-zA-Z0-9]/g, '').slice(0, 1).toUpperCase() || '?'
  return k.foto && !gagal
    ? <img src={k.foto} alt="" loading="lazy" onError={() => setGagal(true)} className={`${ukuran} shrink-0 rounded-full object-cover`} />
    : <div className={`${ukuran} flex shrink-0 items-center justify-center rounded-full bg-bg-3 text-sm font-medium text-ink-2`}>{inisial}</div>
}

function Kartu({ label, nilai, sub, aksen = false }: { label: string; nilai: string; sub?: string; aksen?: boolean }) {
  return (
    <div className="rounded-xl border border-border bg-bg-2 p-4">
      <div className="text-xs text-ink-3">{label}</div>
      <div className={`mt-1 text-2xl font-semibold tabular-nums ${aksen ? 'text-accent' : 'text-ink'}`}>{nilai}</div>
      {sub && <div className="mt-0.5 truncate text-[11px] text-ink-3">{sub}</div>}
    </div>
  )
}

export default function UndanganShopee() {
  const [maks, setMaks] = useState(5)
  const r = useQuery({ queryKey: ['undangan-shopee', maks], queryFn: () => getUndanganShopee(maks), retry: false })
  const d = r.data
  const layak = d?.produk.filter(p => p.layak).slice(0, 5) ?? []
  // Send exactly what is on screen: Shopee reorders its recommendations on every read.
  const kirim = useMutation({
    mutationFn: () => kirimUndanganShopee(d?.kreator.map(k => k.id) ?? [], layak.map(p => p.item_id)),
    onSuccess: () => r.refetch(),
  })

  const jalankan = () => {
    if (!d || !d.kreator.length || !layak.length) return
    const teks = `Kirim undangan Shopee ke ${d.kreator.map(k => k.nama ?? k.username).join(', ')} untuk ${layak.length} produk ` +
      `(komisi ${layak.map(p => `${p.komisi_pct}%`).join(', ')}) selama 30 hari? Ini membuat targeted campaign baru di Shopee.`
    if (window.confirm(teks)) kirim.mutate()
  }

  if (r.isLoading) return <p className="text-sm text-ink-3">Memuat rencana…</p>
  if (r.isError || !d) return <p className="rounded-xl bg-danger-bg p-4 text-sm text-danger">{galatDari(r.error)}</p>

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Kartu label="Siap diundang" nilai={fmtNum(d.kreator.length)} sub="otomatis 5 kreator/hari" aksen />
        <Kartu label="Produk layak" nilai={fmtNum(d.produk_layak)} sub="harga terbukti dari pesanan Shopee" />
        <Kartu label="Sudah diundang" nilai={fmtNum(d.kreator_dilewati_sudah_diundang)} sub={`${fmtNum(d.campaign_ada)} kampanye targeted`} />
        <Kartu label="Biaya Shopee toko" nilai={`${String(d.fee_shopee_pct).replace('.', ',')}%`} sub="90 hari, di luar komisi" />
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <h2 className="mr-auto text-base font-medium text-ink">Kreator yang akan diundang ({d.kreator.length})</h2>
        <label className="flex items-center gap-2 text-sm text-ink-2">Jumlah
          <select value={maks} onChange={e => setMaks(Number(e.target.value))}
            className="rounded-[8px] border border-border bg-bg-3 px-2 py-1 text-base md:text-sm">
            {[1, 3, 5, 10].map(n => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
        <button onClick={jalankan} disabled={!d.kreator.length || !layak.length || kirim.isPending}
          className="rounded-[10px] bg-accent px-4 py-2 text-sm font-medium text-white disabled:opacity-40">
          {kirim.isPending ? 'Mengirim' : 'Kirim sekarang'}
        </button>
      </div>
      {kirim.isError && <p className="text-xs text-danger">{galatDari(kirim.error)}</p>}
      {kirim.data && (
        <p className={`text-sm ${kirim.data.status === 'ok' && kirim.data.cocok ? 'text-success' : 'text-warning'}`}>
          {kirim.data.status === 'berubah' ? kirim.data.pesan : kirim.data.status === 'ok'
            ? (kirim.data.cocok ? 'Terkirim dan cocok saat dibaca ulang dari Shopee.' : 'Terkirim, tapi isi yang dibaca ulang berbeda atau belum terbaca. Cek di Seller Center.')
            : `Gagal: ${kirim.data.galat ?? kirim.data.pesan}`}
        </p>
      )}

      {d.kreator.length === 0 ? <p className="rounded-xl border border-border bg-bg-2 p-4 text-sm text-ink-2">Tidak ada kreator baru dari rekomendasi Shopee.</p> : (
        <div className="overflow-x-auto rounded-xl border border-border bg-bg-2">
          <table className="w-full min-w-[640px] text-left text-sm">
            <thead><tr className="text-xs text-ink-3">
              <th className="border-b border-border px-4 py-3 font-normal">Kreator</th>
              <th className="border-b border-border px-4 py-3 text-right font-normal">Pengikut</th>
              <th className="border-b border-border px-4 py-3 text-right font-normal">Pesanan</th>
              <th className="border-b border-border px-4 py-3 text-right font-normal">GMV kreator</th>
              <th className="border-b border-border px-4 py-3 text-right font-normal">Klik</th>
            </tr></thead>
            <tbody className="divide-y divide-border text-ink-2">
              {d.kreator.map(k => (
                <tr key={k.id}>
                  <td className="px-4 py-3"><div className="flex items-center gap-3">
                    <FotoKreator k={k} />
                    <div className="min-w-0">
                      <div className="truncate font-medium text-ink">{k.nama ?? k.username}{k.centang_oranye && <span className="ml-1 text-xs text-warning">KOL</span>}</div>
                      {k.username && <div className="truncate text-xs text-ink-3">@{k.username}</div>}
                    </div>
                  </div></td>
                  <td className="px-4 py-3 text-right tabular-nums">{fmtNum(k.pengikut ?? 0)}</td>
                  <td className="px-4 py-3 text-right tabular-nums">{rentang(k.pesanan)}</td>
                  <td className="px-4 py-3 text-right tabular-nums">{rentang(k.gmv, true)}</td>
                  <td className="px-4 py-3 text-right tabular-nums">{k.klik != null ? ringkas(k.klik) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="space-y-3">
        <h2 className="text-base font-medium text-ink">Produk & komisi yang ditawarkan ({layak.length})</h2>
        {layak.length === 0 ? <p className="rounded-xl border border-border bg-bg-2 p-4 text-sm text-ink-2">Belum ada produk dengan harga terbukti dan laba cukup untuk komisi 10%.</p> : (
          <div className="overflow-x-auto rounded-xl border border-border bg-bg-2">
            <table className="w-full min-w-[560px] text-left text-sm">
              <thead><tr className="text-xs text-ink-3">
                <th className="border-b border-border px-4 py-3 font-normal">Produk</th>
                <th className="border-b border-border px-4 py-3 text-right font-normal">Harga jual nyata</th>
                <th className="border-b border-border px-4 py-3 text-right font-normal">HPP</th>
                <th className="border-b border-border px-4 py-3 text-right font-normal">Stok</th>
                <th className="border-b border-border px-4 py-3 text-right font-normal">Komisi</th>
              </tr></thead>
              <tbody className="divide-y divide-border text-ink-2">
                {layak.map(p => (
                  <tr key={p.item_id}>
                    <td className="max-w-[280px] px-4 py-3"><div className="truncate font-medium text-ink" title={p.nama}>{namaPendek(p.nama)}</div></td>
                    <td className="px-4 py-3 text-right tabular-nums">{p.harga != null ? fmtRp(p.harga) : '—'}</td>
                    <td className="px-4 py-3 text-right tabular-nums">{p.hpp != null ? fmtRp(p.hpp) : '—'}</td>
                    <td className="px-4 py-3 text-right tabular-nums">{fmtNum(p.stok)}</td>
                    <td className="px-4 py-3 text-right font-semibold tabular-nums text-accent">{p.komisi_pct}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
