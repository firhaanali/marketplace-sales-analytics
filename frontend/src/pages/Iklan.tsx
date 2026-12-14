import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getIklanRencana, getSyncOverview } from '@/api'
import type { IklanAksi, IklanKampanye, IklanKandidat, PenilaianIklan } from '@/api'
import { fmtNum, fmtRp } from '@/utils/formatters'
import WaktuRamai from '@/components/WaktuRamai'
import BiayaIklanMp from '@/components/BiayaIklanMp'

const LABEL_NILAI: Record<PenilaianIklan, string> = {
  untung: 'Untung', impas: 'Impas', rugi: 'Rugi', tidak_layak: 'Tidak layak', belum_cukup_data: 'Belum cukup data',
}
const WARNA_NILAI: Record<PenilaianIklan, string> = {
  untung: 'bg-success-bg text-success', impas: 'bg-warning-bg text-warning', rugi: 'bg-danger-bg text-danger',
  tidak_layak: 'bg-danger-bg text-danger', belum_cukup_data: 'bg-bg-3 text-ink-3',
}
const WARNA_AKSI: Record<IklanAksi['aksi'], string> = {
  jeda: 'bg-danger-bg text-danger', pertahankan: 'bg-bg-3 text-ink-2', nyalakan: 'bg-success-bg text-success',
}
const roasTxt = (v?: number | null) => v == null ? '—' : v.toLocaleString('id-ID', { maximumFractionDigits: 2 })

function Lencana({ kelas, teks }: { kelas: string; teks: string }) {
  return <span className={`inline-block rounded-[6px] px-2 py-1 text-xs ${kelas}`}>{teks}</span>
}
function NilaiBadge({ p }: { p?: PenilaianIklan }) {
  return p ? <Lencana kelas={WARNA_NILAI[p] ?? 'bg-bg-3 text-ink-3'} teks={LABEL_NILAI[p] ?? p} /> : <span>—</span>
}

export default function Iklan() {
  const [hari, setHari] = useState(7)
  const [budget, setBudget] = useState(100000)
  const { data: sync } = useQuery({ queryKey: ['sync-overview'], queryFn: () => getSyncOverview().then(r => r.data), staleTime: 60_000 })
  const shopId: string | null = sync?.shops?.find((s: { marketplace?: string; shop_id?: string }) => s.marketplace === 'shopee')?.shop_id ?? null

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['iklan-rencana', shopId, hari, budget],
    queryFn: () => getIklanRencana(shopId as string, hari, budget).then(r => r.data),
    enabled: !!shopId, staleTime: 60_000,
  })
  const gagal = isError || (data && data.status && data.status !== 'ok')
  const kampanye: IklanKampanye[] = data?.kampanye ?? []
  const aksi: IklanAksi[] = data?.rencana?.aksi ?? []
  const kandidat: IklanKandidat[] = data?.kandidat_teratas ?? []
  const ringkas = data?.rencana?.ringkas

  return <div className="w-full space-y-5 px-4 py-6 sm:px-6 lg:px-8">
    <div>
      <h1 className="text-2xl font-medium text-ink">Iklan</h1>
    </div>
    <BiayaIklanMp />
    <WaktuRamai />
    <h2 className="pt-2 text-lg font-medium text-ink">Iklan Shopee</h2>
    <div className="rounded-xl border border-warning/30 bg-warning-bg p-3 text-sm text-warning">SIMULASI, belum ada yang diubah. Halaman ini hanya menampilkan; tidak ada kampanye yang dijeda atau dinyalakan.</div>

    <div className="flex flex-wrap items-end gap-3 text-sm text-ink-2">
      <label className="space-y-1"><div className="text-xs text-ink-3">Periode</div>
        <select value={hari} onChange={e => setHari(Number(e.target.value))} className="rounded-lg border border-border bg-bg-2 px-3 py-2 text-base md:text-sm">
          {[3, 7, 14, 30].map(h => <option key={h} value={h}>{h} hari</option>)}
        </select></label>
      <label className="space-y-1"><div className="text-xs text-ink-3">Budget harian (Rp)</div>
        <input type="number" min={0} step={10000} value={budget} onChange={e => setBudget(Math.max(0, Number(e.target.value) || 0))}
          className="w-40 rounded-lg border border-border bg-bg-2 px-3 py-2 text-base tabular-nums md:text-sm" /></label>
    </div>

    {sync && !shopId && <div className="rounded-xl border border-warning/30 bg-warning-bg p-4 text-sm text-warning">Toko Shopee belum terhubung.</div>}
    {isLoading && <p className="text-sm text-ink-3">Memuat…</p>}
    {gagal && <div className="flex flex-wrap items-center gap-3 rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">
      <span>Data iklan tidak bisa dimuat{data?.pesan || data?.error ? `: ${data.pesan ?? data.error}` : ''}.</span>
      <button onClick={() => refetch()} className="rounded-lg border border-danger/40 px-3 py-1 text-xs">Coba lagi</button>
    </div>}

    {data && !gagal && <>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-xl border border-border bg-bg-2 p-4"><div className="text-sm text-ink-3">Dipertahankan</div><div className="text-xl font-medium tabular-nums text-ink">{fmtNum(ringkas?.pertahankan ?? 0)}</div></div>
        <div className="rounded-xl border border-border bg-bg-2 p-4"><div className="text-sm text-ink-3">Dijeda</div><div className={`text-xl font-medium tabular-nums ${(ringkas?.jeda ?? 0) > 0 ? 'text-danger' : 'text-ink'}`}>{fmtNum(ringkas?.jeda ?? 0)}</div></div>
        <div className="rounded-xl border border-border bg-bg-2 p-4"><div className="text-sm text-ink-3">Dinyalakan</div><div className="text-xl font-medium tabular-nums text-ink">{fmtNum(ringkas?.nyalakan ?? 0)}</div></div>
        <div className="rounded-xl border border-border bg-bg-2 p-4"><div className="text-sm text-ink-3">Budget terpakai</div><div className="text-xl font-medium tabular-nums text-ink">{fmtRp(data.rencana?.budget_terpakai ?? 0)}</div><div className="text-xs text-ink-3">dari {fmtRp(data.rencana?.budget_harian ?? budget)} per hari</div></div>
      </div>
      <p className="text-xs text-ink-3">Periode {data.periode ?? '—'} · biaya marketplace {data.asumsi?.biaya_marketplace_pct ?? '—'}%</p>

      <section className="space-y-2">
        <h2 className="text-base font-medium text-ink">Penilaian kampanye</h2>
        {kampanye.length === 0 ? <p className="text-sm text-ink-3">Tidak ada data kampanye pada periode ini.</p> : <div className="rounded-xl border border-border bg-bg-2">
          <div className="divide-y divide-border md:hidden">{kampanye.map((k, i) => <div key={k.campaign_id ?? i} className="space-y-2 p-4 text-sm text-ink-2 [overflow-wrap:anywhere]">
            <div className="flex items-start justify-between gap-2"><div className="font-medium text-ink">{k.nama ?? '—'}</div><NilaiBadge p={k.penilaian} /></div>
            <div className="text-xs text-ink-3">{k.berjalan ? 'Sedang berjalan' : 'Tidak berjalan'} · stok {k.stok ?? '—'}</div>
            <div className="grid grid-cols-2 gap-1"><div>Biaya: <span className="tabular-nums">{fmtRp(k.biaya)}</span></div><div>GMV: <span className="tabular-nums">{fmtRp(k.gmv)}</span></div>
              <div>ROAS: <span className="tabular-nums">{roasTxt(k.roas)}</span></div><div>Impas: <span className="tabular-nums">{roasTxt(k.roas_impas)}</span></div></div>
            <div className={(k.laba_setelah_iklan ?? 0) < 0 ? 'text-danger' : ''}>Laba setelah iklan: <span className="tabular-nums">{k.laba_setelah_iklan == null ? '—' : fmtRp(k.laba_setelah_iklan)}</span></div>
            {k.alasan && <div className="text-xs text-ink-3">{k.alasan}</div>}
          </div>)}</div>
          <div className="hidden overflow-x-auto md:block"><table className="w-full border-collapse text-left text-sm"><thead><tr>
            {['Kampanye', 'Penilaian', 'Biaya', 'GMV', 'ROAS', 'ROAS impas', 'Laba setelah iklan', 'Stok', 'Alasan'].map(h => <th key={h} className="border-b border-border px-4 py-3 text-xs text-ink-3">{h}</th>)}
          </tr></thead><tbody>{kampanye.map((k, i) => <tr key={k.campaign_id ?? i} className="border-b border-border align-top text-ink-2">
            <td className="px-4 py-3 text-ink">{k.nama ?? '—'}<div className="text-xs text-ink-3">{k.berjalan ? 'Sedang berjalan' : 'Tidak berjalan'}</div></td>
            <td className="px-4 py-3"><NilaiBadge p={k.penilaian} /></td>
            <td className="px-4 py-3 tabular-nums">{fmtRp(k.biaya)}</td><td className="px-4 py-3 tabular-nums">{fmtRp(k.gmv)}</td>
            <td className="px-4 py-3 tabular-nums">{roasTxt(k.roas)}</td><td className="px-4 py-3 tabular-nums">{roasTxt(k.roas_impas)}</td>
            <td className={`px-4 py-3 tabular-nums ${(k.laba_setelah_iklan ?? 0) < 0 ? 'text-danger' : ''}`}>{k.laba_setelah_iklan == null ? '—' : fmtRp(k.laba_setelah_iklan)}</td>
            <td className="px-4 py-3 tabular-nums">{k.stok ?? '—'}</td><td className="px-4 py-3 text-xs text-ink-3">{k.alasan ?? '—'}</td>
          </tr>)}</tbody></table></div>
        </div>}
      </section>

      <section className="space-y-2">
        <h2 className="text-base font-medium text-ink">Rencana (simulasi)</h2>
        {aksi.length === 0 ? <p className="text-sm text-ink-3">Tidak ada aksi yang direncanakan.</p> : <div className="divide-y divide-border rounded-xl border border-border bg-bg-2">
          {aksi.map((a, i) => <div key={`${a.campaign_id ?? a.item_id ?? i}-${a.aksi}`} className="flex flex-wrap items-start gap-3 p-4 text-sm text-ink-2 [overflow-wrap:anywhere]">
            <Lencana kelas={WARNA_AKSI[a.aksi] ?? 'bg-bg-3 text-ink-2'} teks={a.aksi} />
            <div className="min-w-0 flex-1"><div className="text-ink">{a.nama ?? '—'}</div><div className="text-xs text-ink-3">{a.alasan ?? ''}</div></div>
            {a.budget != null && <div className="tabular-nums text-xs text-ink-3">budget {fmtRp(a.budget)}</div>}
          </div>)}
        </div>}
      </section>

      <section className="space-y-2">
        <h2 className="text-base font-medium text-ink">Kandidat teratas</h2>
        {kandidat.length === 0 ? <p className="text-sm text-ink-3">Belum ada kandidat dengan HPP dan harga lengkap.</p> : <div className="rounded-xl border border-border bg-bg-2">
          <div className="divide-y divide-border md:hidden">{kandidat.map((c, i) => <div key={c.item_id ?? i} className="space-y-1 p-4 text-sm text-ink-2 [overflow-wrap:anywhere]">
            <div className="font-medium text-ink">{c.nama ?? '—'}</div>
            <div>Stok {fmtNum(c.stok ?? 0)} · laku {fmtNum(c.unit_30hari ?? 0)}/30 hari</div>
            <div>Harga {c.harga ? fmtRp(c.harga) : '—'} · HPP {c.hpp ? fmtRp(c.hpp) : '—'} · ROAS impas {roasTxt(c.roas_impas)}</div>
            {c.punya_kampanye_berjalan && <div className="text-xs text-ink-3">Sudah punya kampanye berjalan</div>}
          </div>)}</div>
          <div className="hidden overflow-x-auto md:block"><table className="w-full border-collapse text-left text-sm"><thead><tr>
            {['Produk', 'Stok', 'Laku 30 hari', 'Harga', 'HPP', 'ROAS impas', 'Kampanye'].map(h => <th key={h} className="border-b border-border px-4 py-3 text-xs text-ink-3">{h}</th>)}
          </tr></thead><tbody>{kandidat.map((c, i) => <tr key={c.item_id ?? i} className="border-b border-border text-ink-2">
            <td className="px-4 py-3 text-ink">{c.nama ?? '—'}</td><td className="px-4 py-3 tabular-nums">{fmtNum(c.stok ?? 0)}</td>
            <td className="px-4 py-3 tabular-nums">{fmtNum(c.unit_30hari ?? 0)}</td><td className="px-4 py-3 tabular-nums">{c.harga ? fmtRp(c.harga) : '—'}</td>
            <td className="px-4 py-3 tabular-nums">{c.hpp ? fmtRp(c.hpp) : '—'}</td><td className="px-4 py-3 tabular-nums">{roasTxt(c.roas_impas)}</td>
            <td className="px-4 py-3 text-xs text-ink-3">{c.punya_kampanye_berjalan ? 'Berjalan' : '—'}</td>
          </tr>)}</tbody></table></div>
        </div>}
      </section>
    </>}
    <p className="text-xs text-ink-3">Impas = ROAS minimum agar iklan tidak rugi.</p>
  </div>
}
