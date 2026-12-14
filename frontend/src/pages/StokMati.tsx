import { Fragment, useState } from 'react'
import { ChevronDown } from 'lucide-react'
import LipatHP from '@/components/LipatHP'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { namaPendek } from '@/utils/produk'
import { getStokMati, type ProdukStokMati } from '@/api'
import { fmtNum, fmtRp } from '@/utils/formatters'
import { LABEL_MP_PENDEK } from '@/config/marketplace'

const UMUR = [
  ['belum_pernah_laku', 'Belum pernah laku'], ['<90', '<90 hari'],
  ['90-180', '90–180 hari'], ['180-365', '180–365 hari'], ['>365', '>365 hari'],
] as const
const KANAL = LABEL_MP_PENDEK

function Tier({ tier }: { tier?: ProdukStokMati['tier'] }) {
  return <span className={`rounded-full px-2 py-1 text-xs ${tier === 'mati' ? 'bg-danger-bg text-danger' : tier === 'lambat' ? 'bg-warning-bg text-warning' : 'bg-bg-3 text-ink-3'}`}>{tier ?? '—'}</span>
}

function Umur({ produk }: { produk: ProdukStokMati }) {
  return <>{UMUR.find(([key]) => key === produk.umur)?.[1] ?? '—'}{produk.hari_terakhir_laku != null && <div className="text-xs text-ink-3">Terakhir laku {fmtNum(produk.hari_terakhir_laku)} hari lalu</div>}</>
}

function Harga({ saran }: { saran?: ProdukStokMati['saran'] }) {
  const baris = (['shopee', 'tiktok', 'lazada'] as const)
    .map(mp => ({ mp, tipis: saran?.[mp], impas: saran?.[`impas_${mp}` as const] }))
    .filter(b => b.tipis != null || b.impas != null)
  if (baris.length === 0 && !saran?.catatan) return <>—</>
  return <div className="space-y-1.5">
    {baris.length > 0 && <div className="grid grid-cols-[3.5rem_auto_auto] items-baseline gap-x-4 gap-y-0.5 whitespace-nowrap tabular-nums">
      <span />
      <span className="text-[11px] text-ink-3" title="Harga terendah yang masih untung kecil">Laba tipis</span>
      <span className="text-[11px] text-ink-3" title="Di bawah harga ini setiap unit yang laku rugi">Impas</span>
      {baris.map(b => <Fragment key={b.mp}>
        <span className="text-ink-3">{KANAL[b.mp]}</span>
        <span className="text-ink">{fmtRp(b.tipis)}</span>
        <span className="text-ink-2">{fmtRp(b.impas)}</span>
      </Fragment>)}
    </div>}
    {saran?.catatan && <div className="text-warning">{saran.catatan}</div>}
  </div>
}

function PotongRugi({ nilai }: { nilai?: ProdukStokMati['potong_rugi'] }) {
  if (!nilai) return <>—</>
  return <>{fmtNum(nilai.unit)} unit · kas kembali {fmtRp(nilai.kas_kembali)} · <span className="text-danger">rugi {fmtRp(nilai.rugi)}</span></>
}

function Kanal({ kanal }: { kanal?: Record<string, number> }) {
  return <>{Object.entries(kanal ?? {}).map(([key, value]) => `${KANAL[key] ?? key} ${fmtNum(value)}`).join(' · ') || '—'}</>
}

function KartuMati({ p }: { p: ProdukStokMati }) {
  const [buka, setBuka] = useState(false)
  return <div className="text-sm text-ink-2 [overflow-wrap:anywhere]">
    <button onClick={() => setBuka(x => !x)} aria-expanded={buka} className="flex w-full items-start gap-3 p-4 text-left">
      <div className="min-w-0 flex-1">
        <div className="font-semibold text-ink">{namaPendek(p.nama)}</div>
        <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-3">
          <Tier tier={p.tier} /><span>{fmtNum(p.unit)} unit</span><span>terjual 90 hari: {fmtNum(p.terjual90)}</span>
        </div>
      </div>
      <div className="shrink-0 text-right"><div className="font-semibold text-ink">{fmtRp(p.modal)}</div><ChevronDown size={16} className={`ml-auto mt-1 text-ink-3 transition-transform ${buka ? 'rotate-180' : ''}`} /></div>
    </button>
    {buka && <div className="space-y-2 border-t border-border px-4 pb-4 pt-3">
      <div>Umur: <Umur produk={p} /></div>
      <div>Kanal: <Kanal kanal={p.kanal} /></div><div>Potong rugi: <PotongRugi nilai={p.potong_rugi} /></div><div>Harga cairkan: <Harga saran={p.saran} /></div>
    </div>}
  </div>
}

export default function StokMati() {
  const [tampil, setTampil] = useState(15)
  const { data, isLoading, isError } = useQuery({
    queryKey: ['stok-mati'],
    queryFn: () => getStokMati().then(r => r.data),
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  })
  const ringkasan = data?.ringkasan
  const produk = [...(data?.produk ?? [])].sort((a, b) => (b.modal ?? 0) - (a.modal ?? 0))

  return <div className="w-full space-y-4 px-4 py-4 sm:space-y-5 sm:px-6 sm:py-6 lg:px-8">
    <div><h1 className="text-2xl font-semibold text-ink">Stok Mati</h1></div>
    {isError && <div className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">Laporan stok mati tidak bisa dimuat.</div>}
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <div className="rounded-xl border border-border bg-bg-2 p-4"><div className="text-sm text-ink-3">Modal tertahan</div><div className="text-xl font-semibold text-ink">{fmtRp(ringkasan?.modal_tertahan)}</div><div className="mt-0.5 text-xs text-ink-3 sm:hidden">{fmtNum(ringkasan?.produk)} produk · {fmtNum(ringkasan?.unit)} unit</div></div>
      <div className="hidden rounded-xl border border-border bg-bg-2 p-4 sm:block"><div className="text-sm text-ink-3">Produk</div><div className="text-xl font-semibold text-ink">{fmtNum(ringkasan?.produk)}</div></div>
      <div className="hidden rounded-xl border border-border bg-bg-2 p-4 sm:block"><div className="text-sm text-ink-3">Unit</div><div className="text-xl font-semibold text-ink">{fmtNum(ringkasan?.unit)}</div></div>
      {(ringkasan?.potong_rugi?.produk ?? 0) > 0 && <div className="rounded-xl border border-border bg-bg-2 p-4">
        <div className="text-sm text-ink-3">Kandidat potong rugi</div>
        <div className="text-xl font-semibold text-ink">{fmtNum(ringkasan?.potong_rugi?.produk)} produk</div>
        <div className="text-xs text-ink-3">Kas kembali {fmtRp(ringkasan?.potong_rugi?.kas_kembali)} dari modal {fmtRp(ringkasan?.potong_rugi?.modal)} · <span className="text-danger">rugi {fmtRp(ringkasan?.potong_rugi?.rugi)}</span></div>
      </div>}
    </div>
    {(ringkasan?.sku_tanpa_hpp ?? 0) > 0 && <p className="text-sm text-warning">Belum termasuk {fmtNum(ringkasan?.sku_tanpa_hpp)} SKU tanpa HPP</p>}
    <LipatHP judul="Per umur stok"><div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-5">
      {UMUR.map(([key, label]) => <div key={key} className="rounded-lg border border-border bg-bg-2 p-3 text-sm"><div className="text-ink-3">{label}</div><div className="text-ink">{fmtNum(ringkasan ? ringkasan.per_umur?.[key]?.produk ?? 0 : undefined)} produk · {fmtRp(ringkasan ? ringkasan.per_umur?.[key]?.modal ?? 0 : undefined)}</div></div>)}
    </div></LipatHP>
    {isLoading ? <p className="text-sm text-ink-3">Memuat…</p> : !isError && produk.length === 0 ? <p className="text-sm text-ink-3">Tidak ada stok mati.</p> : null}
    {data?.total_produk != null && data.total_produk > produk.length && <p className="text-sm text-ink-3">Menampilkan {fmtNum(produk.length)} dari {fmtNum(data.total_produk)} produk.</p>}
    {produk.length > 0 && <div className="rounded-xl border border-border bg-bg-2">
      <div className="divide-y divide-border md:hidden">{produk.slice(0, tampil).map((p, i) => <KartuMati key={p.kunci ?? i} p={p} />)}
        {produk.length > tampil && <button onClick={() => setTampil(n => n + 15)} className="w-full py-3 text-sm text-ink-2">Muat lagi ({fmtNum(produk.length - tampil)} tersisa)</button>}</div>
      <div className="hidden overflow-x-auto md:block"><table className="w-full border-collapse text-left text-sm">
        <thead><tr>{['Produk', 'Unit', 'Modal', 'Tier', 'Umur', 'Terjual 90 hari', 'Kanal', 'Harga cairkan', 'Potong rugi'].map(h => <th key={h} className="border-b border-border px-4 py-3 text-xs text-ink-3">{h}</th>)}</tr></thead>
        <tbody>{produk.map((p, i) => <tr key={p.kunci ?? i} className="border-b border-border align-top text-ink-2">
          <td className="px-4 py-3 font-medium text-ink"><span title={p.nama ?? ''}>{namaPendek(p.nama)}</span></td><td className="px-4 py-3">{fmtNum(p.unit)}</td><td className="px-4 py-3">{fmtRp(p.modal)}</td>
          <td className="px-4 py-3"><Tier tier={p.tier} /></td><td className="px-4 py-3"><Umur produk={p} /></td><td className="px-4 py-3">{fmtNum(p.terjual90)}</td>
          <td className="px-4 py-3"><Kanal kanal={p.kanal} /></td><td className="px-4 py-3"><Harga saran={p.saran} /></td><td className="px-4 py-3"><PotongRugi nilai={p.potong_rugi} /></td>
        </tr>)}</tbody>
      </table></div>
    </div>}
    <p className="hidden text-xs text-ink-3 sm:block">Potong rugi dihitung bila semua unit laku di harga itu, setelah fee. Hanya hitungan. Bila sudah di harga itu tetap tidak laku (mis. Camelia), masalahnya trafik, bukan harga.</p>
    <p className="hidden text-xs text-ink-3 sm:block">Harga cairkan = HPP + fee + laba kecil. Di bawah impas, setiap unit yang laku rugi.</p>
  </div>
}
