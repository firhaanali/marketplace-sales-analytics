import { useState } from 'react'
import { useBatasHP } from '@/hooks/useBatasHP'
import MuatLagi from '@/components/MuatLagi'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { createSKUAlias, deleteSKUAlias, getSKUAliasSuggestions, listSKUAliases, terapkanAliasPasti } from '@/api'
import { Card, CardBody, CardHeader, useToast } from '@/components/ui'

function extractErrMsg(e: unknown, fallback: string): string {
  if (e && typeof e === 'object' && 'response' in e) {
    const resp = (e as { response?: { data?: { detail?: string } } }).response
    if (resp?.data?.detail) return resp.data.detail
  }
  if (e instanceof Error) return e.message
  return fallback
}

export default function SKUAliasPanel() {
  const qc = useQueryClient()
  const toast = useToast()
  const [marketplace, setMarketplace] = useState<'shopee' | 'tiktok' | 'lazada'>('shopee')

  const { data: suggestions, isLoading: loadSugg } = useQuery({
    queryKey: ['sku-alias-suggestions', marketplace],
    queryFn:  () => getSKUAliasSuggestions({ marketplace, min_confidence: 20 }).then(r => r.data),
    retry:    1,
    staleTime: 5 * 60 * 1000,
  })

  const { data: existing = [], isLoading: loadExisting } = useQuery({
    queryKey: ['sku-alias-list', marketplace],
    queryFn:  () => listSKUAliases(marketplace).then(r => r.data),
    retry:    1,
  })
  const lihatAlias = useBatasHP(existing, 15, marketplace)

  const { data: pasti } = useQuery({
    queryKey: ['sku-alias-pasti', marketplace],
    queryFn:  () => terapkanAliasPasti(marketplace, true).then(r => r.data),
  })
  const daftarAlias = (suggestions?.suggestions ?? []).filter(s => s.kelompok !== 'belum_terdaftar')
  const belumTerdaftar = (suggestions?.suggestions ?? []).filter(s => s.kelompok === 'belum_terdaftar')
  const perProdukBelum = Object.entries(belumTerdaftar.reduce<Record<string, number>>((a, s) => {
    const p = s.alias_sku.split('-')[0].trim()
    a[p] = (a[p] ?? 0) + 1
    return a
  }, {}))

  const pastiMut = useMutation({
    mutationFn: () => terapkanAliasPasti(marketplace).then(r => r.data),
    onSuccess: (d) => {
      toast.success(`${d.disimpan} alias disimpan`)
      qc.invalidateQueries({ queryKey: ['sku-alias-suggestions'] })
      qc.invalidateQueries({ queryKey: ['sku-alias-list'] })
      qc.invalidateQueries({ queryKey: ['sku-alias-pasti'] })
    },
    onError: () => toast.error('Gagal menyimpan alias'),
  })

  const createMut = useMutation({
    mutationFn: createSKUAlias,
    onSuccess: () => {
      toast.success('Alias dibuat, HPP lookup akan auto-resolve')
      qc.invalidateQueries({ queryKey: ['sku-alias-suggestions'] })
      qc.invalidateQueries({ queryKey: ['sku-alias-list'] })
    },
    onError: (e: unknown) => toast.error(extractErrMsg(e, 'Gagal create alias')),
  })

  const deleteMut = useMutation({
    mutationFn: deleteSKUAlias,
    onSuccess: () => {
      toast.success('Alias dihapus')
      qc.invalidateQueries({ queryKey: ['sku-alias-suggestions'] })
      qc.invalidateQueries({ queryKey: ['sku-alias-list'] })
    },
    onError: (e: unknown) => toast.error(extractErrMsg(e, 'Gagal hapus')),
  })

  return (
    <div className="space-y-5 fade-up">
      <div className="flex items-center gap-3">
        <span className="text-xs font-medium text-ink-3">Marketplace:</span>
        {(['shopee', 'tiktok', 'lazada'] as const).map(m => (
          <button
            key={m}
            onClick={() => setMarketplace(m)}
            className={`text-xs px-3 py-1.5 rounded-[6px] border font-medium transition-colors capitalize ${
              marketplace === m
                ? 'bg-accent text-white border-accent'
                : 'bg-bg-2 text-ink-2 border-border hover:text-ink hover:bg-bg-3'
            }`}
          >{m}</button>
        ))}
      </div>

      <div className="rounded-[10px] border border-border bg-bg-2 px-4 py-3 text-xs text-ink-2 leading-relaxed">
        <strong>Tujuan:</strong> SKU di {marketplace} yang ditulis beda dari SKU master tidak dikenali sebagai
        produk yang sama, Sinkron Stok menganggapnya &quot;cuma di satu kanal&quot; dan laporan laba tidak menemukan HPP-nya.
        Buat alias {marketplace}-SKU → SKU master untuk memasangkannya. Saran dicocokkan dari kemiripan nama produk + variasi.
      </div>

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2 w-full">
            <span className="text-sm font-medium text-ink">
              Saran Mapping <span className="text-ink-3 font-normal">({daftarAlias.length} SKU perlu alias)</span>
            </span>
            {(pasti?.jumlah ?? 0) > 0 && (
              <button
                disabled={pastiMut.isPending}
                onClick={() => {
                  const contoh = pasti!.pasangan.slice(0, 8).map(p => `${p.alias_sku} → ${p.canonical_sku}`).join('\n')
                  if (confirm(`Simpan ${pasti!.jumlah} alias ${marketplace} yang ejaan SKU-nya sama?\n\n${contoh}${pasti!.jumlah > 8 ? '\n…' : ''}`)) pastiMut.mutate()
                }}
                className="rounded-[8px] bg-accent px-3 py-1.5 text-xs font-medium text-white disabled:opacity-40"
              >
                {pastiMut.isPending ? 'Menyimpan…' : `Samakan ${pasti!.jumlah} SKU ejaan sama`}
              </button>
            )}
          </div>
        </CardHeader>
        <CardBody className="p-0">
          {loadSugg ? (
            <div className="py-10 text-center text-sm text-ink-3">Memuat…</div>
          ) : !suggestions || daftarAlias.length === 0 ? (
            <div className="py-8 text-center text-xs text-ink-3">Semua SKU {marketplace} sudah terpasang</div>
          ) : (
            <div className="overflow-x-auto max-h-[500px]">
              <table className="kartu-hp w-full text-sm">
                <thead className="sticky top-0 bg-bg-3 border-b border-border">
                  <tr>
                    <th className="px-4 py-2.5 text-left text-[11px] text-ink-3 font-medium">SKU {marketplace}</th>
                    <th className="px-4 py-2.5 text-left text-[11px] text-ink-3 font-medium">Qty</th>
                    <th className="px-4 py-2.5 text-left text-[11px] text-ink-3 font-medium">Kandidat match</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {daftarAlias.map(s => (
                    <tr key={s.alias_sku}>
                      <td className="px-4 py-2.5 align-top">
                        <div className="text-xs font-mono text-ink">{s.alias_sku}</div>
                        {s.product_name && <div className="text-[11px] text-ink-3 truncate max-w-[280px]">{s.product_name}</div>}
                        {s.variation && <div className="text-[11px] text-ink-3">var: {s.variation}</div>}
                      </td>
                      <td className="px-4 py-2.5 align-top text-xs text-ink-2">
                        {s.asal === 'listing'
                          ? <span className="text-ink-3">listing · belum terjual</span>
                          : s.qty_sold}
                      </td>
                      <td className="sel-blok px-4 py-2.5">
                        {s.candidates.length === 0 ? (
                          <span className="text-[11px] text-ink-3">Tidak ada kandidat</span>
                        ) : (
                          <div className="space-y-1.5">
                            {s.candidates.map(c => (
                              <div key={c.canonical_sku} className="flex items-center gap-2 text-xs">
                                <span className={`shrink-0 text-[11px] font-medium ${c.confidence >= 70 ? 'text-success' : c.confidence >= 40 ? 'text-warning' : 'text-ink-3'}`}>
                                  {c.confidence}%
                                </span>
                                <div className="flex-1 min-w-0">
                                  <div className="font-mono text-ink">{c.canonical_sku}</div>
                                  {c.nama_produk && <div className="text-[11px] text-ink-3 truncate max-w-[300px]">{c.nama_produk}</div>}
                                </div>
                                <button
                                  onClick={() => createMut.mutate({
                                    alias_sku:     s.alias_sku,
                                    canonical_sku: c.canonical_sku,
                                    marketplace:   marketplace,
                                    confidence:    c.confidence,
                                    source:        'auto_suggest',
                                  })}
                                  className="shrink-0 px-2 py-0.5 text-[11px] font-medium rounded-[5px] bg-accent text-white hover:opacity-90"
                                >
                                  Apply →
                                </button>
                              </div>
                            ))}
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {perProdukBelum.length > 0 && (
            <div className="border-t border-border px-4 py-3 text-xs text-ink-2">
              <span className="font-medium text-ink">Belum ada di Master SKU ({belumTerdaftar.length} varian):</span>{' '}
              {perProdukBelum.map(([p, n]) => `${p} (${n})`).join(', ')}
              {' · '}
              <a href="/master" className="text-accent underline underline-offset-2">daftarkan + isi HPP</a>
            </div>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader>
          <span className="text-sm font-medium text-ink">
            Alias Tersimpan <span className="text-ink-3 font-normal">({existing.length})</span>
          </span>
        </CardHeader>
        <CardBody className="p-0">
          {loadExisting ? (
            <div className="py-10 text-center text-sm text-ink-3">Memuat…</div>
          ) : existing.length === 0 ? (
            <div className="py-8 text-center text-xs text-ink-3">Belum ada alias untuk {marketplace}</div>
          ) : (<>
            <div className="overflow-x-auto">
              <table className="kartu-hp w-full text-sm">
                <thead>
                  <tr className="bg-bg-3 border-b border-border">
                    {['Alias SKU', 'Canonical SKU', 'Source', 'Confidence', 'Created', ''].map(h => (
                      <th key={h} className="px-4 py-2.5 text-left text-[11px] text-ink-3 font-medium">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {lihatAlias.tampil.map(a => (
                    <tr key={a.id} className="hover:bg-bg-3/40">
                      <td className="px-4 py-2 font-mono text-xs text-ink">{a.alias_sku}</td>
                      <td className="px-4 py-2 font-mono text-xs text-ink-2">{a.canonical_sku}</td>
                      <td className="px-4 py-2 text-[11px] text-ink-3">{a.source}</td>
                      <td className="px-4 py-2 text-[11px] text-ink-3">{a.confidence != null ? `${a.confidence}%` : '—'}</td>
                      <td className="px-4 py-2 text-[11px] text-ink-3">
                        {a.created_at ? new Date(a.created_at).toLocaleDateString('id-ID', { day: '2-digit', month: 'short' }) : '—'}
                      </td>
                      <td className="px-4 py-2 text-right">
                        <button
                          onClick={() => { if (confirm(`Hapus alias ${a.alias_sku}?`)) deleteMut.mutate(a.id) }}
                          className="text-[11px] text-danger hover:underline"
                        >Hapus</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="p-3 md:hidden"><MuatLagi sisa={lihatAlias.sisa} onClick={lihatAlias.lagi} /></div>
          </>)}
        </CardBody>
      </Card>
    </div>
  )
}