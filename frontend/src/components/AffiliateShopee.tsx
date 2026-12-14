import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getAffiliateShopee } from '@/api'
import UndanganShopee, { FotoKreator, rentang, ringkas } from '@/components/UndanganShopee'
import { fmtNum, fmtRp } from '@/utils/formatters'
import { namaPendek } from '@/utils/produk'

type Tab = 'produk' | 'kreator' | 'undangan'
const TAB: Record<Tab, string> = { produk: 'Produk affiliate', kreator: 'Kreator rekomendasi', undangan: 'Rencana undangan' }

const PLATFORM: Record<string, string> = {
  shopee_video: 'Shopee Video', shopee_live: 'Shopee Live', shopee_livestreaming: 'Shopee Live', instagram: 'Instagram', tiktok: 'TikTok',
  facebook: 'Facebook', youtube: 'YouTube',
}

function Kotak({ label, nilai }: { label: string; nilai: string }) {
  return (
    <div className="rounded-[12px] border border-border bg-bg-2 p-4">
      <div className="text-xs text-ink-3">{label}</div>
      <div className="mt-1 text-xl font-medium tabular-nums text-ink">{nilai}</div>
    </div>
  )
}

export default function AffiliateShopee() {
  const [tab, setTab] = useState<Tab>('produk')
  const { data, isLoading, isError } = useQuery({ queryKey: ['affiliate-shopee'], queryFn: getAffiliateShopee, staleTime: 10 * 60_000 })
  if (isLoading) return <div className="text-sm text-ink-3">Memuat data Shopee</div>
  if (isError || !data) return <div className="text-sm text-danger">Data Affiliate Shopee tidak bisa dimuat.</div>
  if (!data.terhubung) return <div className="text-sm text-ink-2">{data.pesan ?? 'App Affiliate Shopee belum terhubung.'}</div>
  const k = data.kinerja
  const nilai = (v: number | null | undefined, f: (n: number) => string) => (v == null ? '-' : f(v))

  return (
    <div className="space-y-5">
      <div className="tabbar rounded-lg bg-bg-3 p-1 sm:inline-flex" role="tablist" aria-label="Data affiliate Shopee">
        {(Object.keys(TAB) as Tab[]).map((t) => (
          <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            className={`rounded-md px-4 py-1.5 text-sm transition-colors ${tab === t ? 'bg-bg-2 text-ink ring-1 ring-border-2' : 'text-ink-2 hover:text-ink'}`}>
            {TAB[t]}
          </button>
        ))}
      </div>

      {tab === 'produk' && k && (
        <section className="space-y-2">
          <div className="text-xs text-ink-3">30 hari sampai {data.data_sampai ?? '-'} (pesanan terkonfirmasi)</div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Kotak label="Penjualan affiliate" nilai={nilai(k.penjualan, fmtRp)} />
            <Kotak label="Pesanan" nilai={nilai(k.pesanan, fmtNum)} />
            <Kotak label="Komisi dibayar" nilai={nilai(k.komisi, fmtRp)} />
            <Kotak label="ROI" nilai={nilai(k.roi, (n) => `${fmtNum(n)}x`)} />
            <Kotak label="Klik" nilai={nilai(k.klik, fmtNum)} />
            <Kotak label="Pembeli baru" nilai={k.pembeli_baru == null ? '-' : `${fmtNum(k.pembeli_baru)} dari ${fmtNum(k.pembeli ?? 0)}`} />
            <Kotak label="Konversi klik" nilai={k.klik && k.pesanan != null ? `${((k.pesanan / k.klik) * 100).toFixed(1).replace('.', ',')}%` : '-'} />
          </div>
        </section>
      )}

      {tab === 'produk' && data.produk && (
        <section className="space-y-2">
          <p className="text-xs tabular-nums text-ink-3">{fmtNum(data.produk.length)} produk di kampanye terbuka</p>
          <div className="overflow-x-auto rounded-[12px] border border-border bg-bg-2">
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-ink-3">
                <tr><th className="px-3 py-2 font-medium">Produk</th><th className="px-3 py-2 text-right font-medium">Komisi</th><th className="px-3 py-2 font-medium">Status</th></tr>
              </thead>
              <tbody className="divide-y divide-border">
                {data.produk.map((p) => (
                  <tr key={`${p.campaign_id}-${p.item_id}`}>
                    <td className="max-w-[28rem] truncate px-3 py-2 text-ink" title={p.nama ?? undefined}>{namaPendek(p.nama)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{p.komisi_pct != null ? `${p.komisi_pct}%` : '-'}</td>
                    <td className="px-3 py-2 text-ink-2">{p.status === 'Ongoing' ? 'Berjalan' : p.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {tab === 'kreator' && data.kreator && (
        <section className="space-y-2">
          <p className="text-xs tabular-nums text-ink-3">{fmtNum(data.kreator.length)} kreator</p>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {data.kreator.map((a) => (
              <div key={a.id} className="rounded-[12px] border border-border bg-bg-2 p-3">
                <div className="flex items-center gap-3">
                  <FotoKreator k={a} besar />
                  <div className="min-w-0">
                    <div className="truncate text-sm font-medium text-ink">{a.nama ?? a.username}{a.centang_oranye && <span className="ml-1 text-xs text-warning">KOL</span>}</div>
                    {a.username && <div className="truncate text-xs text-ink-3">@{a.username}</div>}
                  </div>
                </div>
                <div className="mt-3 grid grid-cols-3 gap-2 text-xs">
                  <div><div className="text-[11px] text-ink-3">Pesanan</div><div className="tabular-nums text-ink">{rentang(a.pesanan)}</div></div>
                  <div><div className="text-[11px] text-ink-3">GMV</div><div className="tabular-nums text-ink">{rentang(a.gmv, true)}</div></div>
                  <div><div className="text-[11px] text-ink-3">Klik</div><div className="tabular-nums text-ink">{a.klik != null ? ringkas(a.klik) : '—'}</div></div>
                </div>
                <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-ink-3">
                  {(a.medsos.length ? a.medsos : [{ platform: a.platform, pengikut: a.pengikut }]).filter((m) => m.platform).map((m, i) => (
                    <span key={i}>{PLATFORM[m.platform ?? ''] ?? m.platform} {fmtNum(m.pengikut ?? 0)}</span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {tab === 'undangan' && <UndanganShopee />}

      {data.galat && Object.keys(data.galat).length > 0 && (
        <div className="text-xs text-ink-3">Sebagian data gagal dimuat: {Object.keys(data.galat).join(', ')}</div>
      )}
    </div>
  )
}
