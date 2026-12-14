import { ChevronRight as IkonChevronRight } from 'lucide-react'
import { Lock as IkonLock } from 'lucide-react'
import { useState } from 'react'
import { useBatasHP } from '@/hooks/useBatasHP'
import MuatLagi from '@/components/MuatLagi'
import { useQuery, useMutation, useQueryClient, keepPreviousData } from '@tanstack/react-query'
import { Button } from '@/components/ui'
import { useToast } from '@/components/ui/Toast'
import { useAuthStore } from '@/store/authStore'
import {
  getInventoryStatus,
  triggerShopeeInventorySync,
  triggerLazadaInventorySync,
} from '@/api'
import { api } from '@/api'
import type { InventoryStatusBand, InventoryRemark, InventoryProductGroup, InventoryStatusItem } from '@/api'
import { fmtNum } from '@/utils/formatters'

const PAGE_SIZE = 50

const REMARK_META: Record<InventoryRemark, { label: string; cls: string }> = {
  restock_urgent: { label: 'Restock segera', cls: 'bg-danger-bg/60 text-danger border-danger/30' },
  restock:        { label: 'Restock',        cls: 'bg-warning-bg/60 text-warning border-warning/30' },
  pre_order:      { label: 'Pre-order',      cls: 'bg-accent/10 text-accent border-accent/30' },
  sehat:          { label: 'Pertahankan',    cls: 'bg-success-bg/40 text-success border-success/20' },
  overstock:      { label: 'Overstock',      cls: 'bg-accent/10 text-accent border-accent/30' },
  cairkan:        { label: 'Cairkan',        cls: 'bg-bg-3 text-ink-3 border-border' },
  habis:          { label: 'Kosong',         cls: 'bg-bg-3 text-ink-3 border-border border-dashed' },
}

const STATUS_META: Record<InventoryStatusBand, { label: string; cls: string }> = {
  stockout:   { label: 'Stockout',      cls: 'bg-danger-bg/60 text-danger border-danger/30' },
  timpang:    { label: 'Kanal Kosong',  cls: 'bg-danger-bg/30 text-danger border-danger/30' },
  low:        { label: 'Stock Rendah',  cls: 'bg-warning-bg/60 text-warning border-warning/30' },
  mismatched: { label: 'Tidak Sinkron', cls: 'bg-accent/10 text-accent border-accent/30' },
  healthy:    { label: 'Aman',          cls: 'bg-success-bg/40 text-success border-success/20' },
}

// Band baru dari backend tidak boleh mematikan halaman.
const STATUS_FALLBACK = { label: '—', cls: 'bg-bg-3 text-ink-3 border-border' }

export default function Inventory({ embedded = false }: { embedded?: boolean }) {
  const qc = useQueryClient()
  const toast = useToast()
  const isStaff = useAuthStore((s) => s.isStaffOrAbove())
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState<'all' | InventoryStatusBand>('all')
  const [remark, setRemark] = useState<'all' | InventoryRemark>('all')
  const [mode, setMode] = useState<'product' | 'sku'>('product')
  const [buka, setBuka] = useState<Set<string>>(new Set())
  const toggleProduk = (k: string) =>
    setBuka(prev => { const n = new Set(prev); n.has(k) ? n.delete(k) : n.add(k); return n })
  const [page, setPage] = useState(1)

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['inventory-status', search, filter, remark, mode, page],
    queryFn:  () => getInventoryStatus({
      q: search || undefined,
      filter_status: filter,
      filter_remark: remark,
      group_by: mode,
      limit: PAGE_SIZE,
      offset: (page - 1) * PAGE_SIZE,
    }).then(r => r.data),
    placeholderData: keepPreviousData,
    retry: 1,
    staleTime: 60 * 1000,
  })

  const segarkanNanti = () =>
    setTimeout(() => qc.invalidateQueries({ queryKey: ['inventory-status'] }), 5 * 60 * 1000)

  const tiktokSyncMut = useMutation({
    mutationFn: async () => {
      await api.post('/api/tiktok/inventory/sync')
    },
    onSuccess: () => {
      toast.success('TikTok inventory sync dimulai, ~5 menit untuk 200+ produk')
      segarkanNanti()
    },
    onError: () => toast.error('Trigger TikTok sync gagal'),
  })

  const shopeeSyncMut = useMutation({
    mutationFn: triggerShopeeInventorySync,
    onSuccess: () => {
      toast.success('Shopee inventory sync dimulai')
      segarkanNanti()
    },
    onError: () => toast.error('Trigger Shopee sync gagal, pastikan shop sudah connect'),
  })

  const lazadaSyncMut = useMutation({
    mutationFn: triggerLazadaInventorySync,
    onSuccess: () => {
      toast.success('Lazada inventory sync dimulai')
      segarkanNanti()
    },
    onError: () => toast.error('Trigger Lazada sync gagal, pastikan toko sudah connect'),
  })

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1
  const counts = data?.counts_by_status ?? {}
  const cRemark = data?.counts_remark ?? {}
  const meta = data?.meta
  // Kolom Lazada hanya bila Lazada pernah tersinkron — selain itu isinya "—" semua.
  const adaLazada = !!meta?.lazada_last_fetched
  const kolomKanal = adaLazada ? ['TikTok', 'Shopee', 'Lazada'] : ['TikTok', 'Shopee']
  const nKolom = 7 + kolomKanal.length
  // Bentuk tampilan mengikuti data yang DITERIMA, bukan tombol mode: selama
  // data mode baru dimuat, keepPreviousData masih memegang data mode lama
  // (bentuknya beda) — memakai `mode` di sini membuat halaman crash.
  const tampilProduk = data?.group_by === 'product'
  const produkList = tampilProduk ? (data?.items as InventoryProductGroup[]) : []
  const skuList = data && !tampilProduk ? (data.items as InventoryStatusItem[]) : []
  const lihatProduk = useBatasHP(produkList, 15, `${page}|${search}|${filter}`)
  const lihatSku = useBatasHP(skuList, 15, `${page}|${search}|${filter}`)

  const kanalSel = (v: { tiktok_stock: number | null; shopee_stock: number | null; lazada_stock: number | null },
                    pad: string) => (
    <>
      <td className={pad}><StockCell value={v.tiktok_stock} /></td>
      <td className={pad}><StockCell value={v.shopee_stock} /></td>
      {adaLazada && <td className={pad}><StockCell value={v.lazada_stock} /></td>}
    </>
  )

  if (isError) {
    return (
      <div className={embedded ? "w-full space-y-6" : "w-full px-4 py-6 sm:px-6 lg:px-8 space-y-6"}>
        <div role="alert" className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">
          Data inventori tidak bisa dimuat.{' '}
          <button className="underline font-medium hover:text-danger/80" onClick={() => refetch()}>Coba lagi</button>
        </div>
      </div>
    )
  }

  return (
    <div className={embedded ? "w-full space-y-6" : "w-full px-4 py-6 sm:px-6 lg:px-8 space-y-6"}>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between fade-up">
        <div>
          {!embedded && <h1 className="font-display text-3xl text-ink">Stok Produk</h1>}
          <div className="flex flex-wrap items-center gap-3 text-[11px] text-ink-3">
            <FreshnessIndicator label="TikTok" iso={meta?.tiktok_last_fetched} />
            <FreshnessIndicator
              label="Shopee"
              iso={meta?.shopee_last_fetched}
              notConnected={meta != null && !meta.shopee_synced}
            />
            {adaLazada && <FreshnessIndicator label="Lazada" iso={meta?.lazada_last_fetched} />}
            {meta != null && (
              <span className="hidden sm:inline">
                <span className="text-ink-3">Dari Stok Gudang:</span>{' '}
                <span className="text-ink-2">{fmtNum(meta.gudang_dihitung)} SKU</span>
              </span>
            )}
          </div>
        </div>
        {/* SATU tombol, bukan tiga. Yang terjual sudah disegarkan tiap sinkron
            pesanan dan seluruh katalog tiap beberapa jam, jadi tombol ini
            hanya untuk saat Anda baru mengubah sesuatu di Seller Center dan
            ingin melihatnya sekarang, kebutuhan yang jarang, dan tidak
            pernah "hanya TikTok saja". Tiga tombol sekanal memaksa memilih
            kanal padahal yang diinginkan selalu "perbarui semuanya",
            sekaligus menyita ruang paling menonjol di halaman. */}
        <div className="shrink-0">
          <Button
            variant="outline"
            size="sm"
            disabled={!isStaff}
            title={!isStaff ? 'Perlu akses staff untuk memperbarui stok' : undefined}
            loading={tiktokSyncMut.isPending || shopeeSyncMut.isPending || lazadaSyncMut.isPending}
            onClick={() => {
              if (!isStaff) return
              tiktokSyncMut.mutate()
              shopeeSyncMut.mutate()
              if (adaLazada) lazadaSyncMut.mutate()
            }}
          >
            Perbarui stok
          </Button>
        </div>
      </div>

      {/* Dua baris chip ini menyaring DIMENSI YANG BERBEDA: baris pertama
          "apa yang perlu dilakukan", baris kedua "bagaimana keadaan stoknya".
          Sebelumnya hanya baris pertama yang berlabel, sehingga baris kedua
          terbaca sebagai duplikat, apalagi keduanya diawali "Semua" dengan
          jumlah yang sama. Keduanya kini berlabel dan dibungkus satu kotak
          supaya terbaca sebagai satu area penyaring, bukan dua daftar acak. */}
      <div className="space-y-3 rounded-xl border border-border bg-bg-2 p-3.5 fade-up-1">
      <div className="flex items-center gap-2 md:hidden">
        <input
          type="text"
          value={search}
          onChange={e => { setSearch(e.target.value); setPage(1) }}
          placeholder="Cari"
          className="min-w-0 flex-1 px-3 py-1.5 text-base bg-bg-2 border border-border rounded-[8px] text-ink focus:outline-none focus:ring-1 focus:ring-accent/30"
        />
        <div className="flex shrink-0 items-center gap-1 rounded-[8px] border border-border p-0.5 bg-bg-2">
          {([['product','Produk'],['sku','SKU']] as const).map(([k,l]) => (
            <button
              key={k}
              onClick={() => { setMode(k); setPage(1) }}
              className={`text-xs px-2.5 py-1 rounded-[6px] font-medium transition-colors ${
                mode === k ? 'bg-accent text-white' : 'text-ink-2 hover:text-ink'
              }`}
            >{l}</button>
          ))}
        </div>
      </div>
      <div className="tabbar !gap-2 md:!flex-wrap md:items-center">
        <span className="hidden w-[78px] shrink-0 text-[11px] text-ink-3 font-medium md:inline">Tindakan</span>
        {([
          ['all', 'Semua', Object.values(cRemark).reduce((a, b) => a + b, 0)],
          ['restock_urgent', 'Restock segera', cRemark.restock_urgent ?? 0],
          ['restock', 'Restock', cRemark.restock ?? 0],
          ['pre_order', 'Pre-order', cRemark.pre_order ?? 0],
          ['sehat', 'Pertahankan', cRemark.sehat ?? 0],
          ['overstock', 'Overstock', cRemark.overstock ?? 0],
          ['cairkan', 'Cairkan', cRemark.cairkan ?? 0],
          ['habis', 'Kosong', cRemark.habis ?? 0],
        ] as const).map(([key, label, count]) => (
          <Chip key={key} aktif={remark === key} count={count}
                onClick={() => { setRemark(key as 'all' | InventoryRemark); setPage(1) }}>
            {label}
          </Chip>
        ))}
      </div>

      <div className="tabbar !gap-2 md:!flex-wrap md:items-center">
        <span className="hidden w-[78px] shrink-0 text-[11px] text-ink-3 font-medium md:inline">Keadaan</span>
        {([
          ['all', 'Semua', counts.all ?? 0],
          ['stockout', 'Stockout', counts.stockout ?? 0],
          ['timpang', 'Kanal Kosong', counts.timpang ?? 0],
          ['low', 'Stock Rendah', counts.low ?? 0],
          ['mismatched', 'Tidak Sinkron', counts.mismatched ?? 0],
          ['healthy', 'Aman', counts.healthy ?? 0],
        ] as const).map(([key, label, count]) => (
          <Chip key={key} aktif={filter === key} count={count}
                onClick={() => { setFilter(key as 'all' | InventoryStatusBand); setPage(1) }}>
            {label}
          </Chip>
        ))}

        <div className="ml-auto hidden items-center gap-1 rounded-[8px] border border-border p-0.5 bg-bg-2 md:flex">
          {([['product','Per Produk'],['sku','Per SKU']] as const).map(([k,l]) => (
            <button
              key={k}
              onClick={() => { setMode(k); setPage(1) }}
              className={`text-xs px-2.5 py-1 rounded-[6px] font-medium transition-colors ${
                mode === k ? 'bg-accent text-white' : 'text-ink-2 hover:text-ink'
              }`}
            >{l}</button>
          ))}
        </div>

        <input
          type="text"
          value={search}
          onChange={e => { setSearch(e.target.value); setPage(1) }}
          placeholder="Cari"
          className="hidden md:block w-full sm:w-64 px-3 py-1.5 text-base sm:text-sm bg-bg-2 border border-border rounded-[8px] text-ink focus:outline-none focus:ring-1 focus:ring-accent/30"
        />
      </div>
      </div>

      <div className="rounded-[10px] border border-border bg-bg-2 overflow-hidden fade-up-1">
        <div className="md:hidden divide-y divide-border">
          {isLoading ? (
            <div className="px-4 py-10 text-center text-ink-3 text-sm">Memuat…</div>
          ) : !data || data.items.length === 0 ? (
            <div className="px-4 py-10 text-center text-ink-3 text-sm">Tidak ada data stok</div>
          ) : tampilProduk ? (
            lihatProduk.tampil.map(g => {
              const open = buka.has(g.produk)
              return (
                <div key={g.produk}>
                  <button onClick={() => toggleProduk(g.produk)} className="w-full px-4 py-3 text-left">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          <IkonChevronRight size={14} strokeWidth={1.5} className={`inline-block text-ink-3 transition-transform ${open ? 'rotate-90' : ''}`} />
                          <span className="text-[14px] font-medium text-ink">{g.produk}</span>
                        </div>
                        <div className="text-[11px] text-ink-3 mt-0.5">
                          {g.sku_count} varian
                          {g.perlu_restock > 0 && <span className="text-danger font-medium"> · {g.perlu_restock} perlu restock</span>}
                          {g.timpang > 0 && <span className="text-danger"> · {g.timpang} kanal kosong</span>}
                        </div>
                      </div>
                      <div className="text-right shrink-0">
                        <div className="text-[11px] text-ink-3">Stok</div>
                        <StokAngka value={g.stok} />
                      </div>
                    </div>
                    <RingkasKanal v={g} adaLazada={adaLazada} qtyMo={g.qty_mo} cover={g.cover_hari} />
                    <div className="mt-2"><RemarkBadge remark={g.remark} text={g.remark_text} /></div>
                  </button>
                  {open && (
                    <div className="bg-bg-3/30 divide-y divide-border/60">
                      {g.skus.map(it => <KartuSku key={it.seller_sku} it={it} adaLazada={adaLazada} varian />)}
                    </div>
                  )}
                </div>
              )
            })
          ) : (
            lihatSku.tampil.map(it => <KartuSku key={it.seller_sku} it={it} adaLazada={adaLazada} />)
          )}
          <MuatLagi sisa={tampilProduk ? lihatProduk.sisa : lihatSku.sisa} onClick={tampilProduk ? lihatProduk.lagi : lihatSku.lagi} />
        </div>

        <div className="hidden md:block overflow-x-auto">
          <table className="w-full min-w-[860px] text-sm border-collapse">
            <thead className="bg-bg-3 border-b border-border">
              <tr>
                {[tampilProduk ? 'Produk / Varian' : 'SKU / Produk', 'Stok', ...kolomKanal,
                  'Jual/bln', 'Cukup', 'Tindakan', tampilProduk ? '' : 'Status'].map(h => (
                  <th key={h || 'x'} className="px-4 py-3 text-left text-[11px] text-ink-3 font-medium whitespace-nowrap">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {isLoading ? (
                <tr><td colSpan={nKolom} className="px-4 py-10 text-center text-ink-3 text-sm">Memuat…</td></tr>
              ) : !data || data.items.length === 0 ? (
                <tr><td colSpan={nKolom} className="px-4 py-10 text-center text-ink-3 text-sm">Tidak ada data stok</td></tr>
              ) : tampilProduk ? (
                produkList.flatMap(g => {
                  const open = buka.has(g.produk)
                  const rows = [
                    <tr key={g.produk} onClick={() => toggleProduk(g.produk)}
                        className="hover:bg-bg-3/40 cursor-pointer">
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-2">
                          <IkonChevronRight size={14} strokeWidth={1.5} className={`inline-block text-ink-3 transition-transform ${open ? 'rotate-90' : ''}`} />
                          <div className="min-w-0">
                            <div className="text-[14px] font-medium text-ink">{g.produk}</div>
                            <div className="text-[11px] text-ink-3">
                              {g.sku_count} varian
                              {g.perlu_restock > 0 && (
                                <span className="text-danger font-medium"> · {g.perlu_restock} perlu restock</span>
                              )}
                              {g.timpang > 0 && <span className="text-danger"> · {g.timpang} kanal kosong</span>}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-2.5"><StokAngka value={g.stok} /></td>
                      {kanalSel(g, 'px-4 py-2.5')}
                      <td className="px-4 py-2.5 text-[13px] text-ink-2 tabular-nums">
                        {g.qty_mo > 0 ? g.qty_mo.toFixed(1) : <span className="text-ink-3">—</span>}
                      </td>
                      <td className="px-4 py-2.5 text-[13px] tabular-nums"><Cover hari={g.cover_hari} /></td>
                      <td className="px-4 py-2.5" colSpan={2}>
                        <RemarkBadge remark={g.remark} text={g.remark_text} />
                      </td>
                    </tr>,
                  ]
                  if (open) {
                    g.skus.forEach(it => rows.push(
                      <tr key={g.produk + it.seller_sku} className="bg-bg-3/20">
                        <td className="px-4 py-2 pl-11">
                          <div className="text-[13px] font-mono text-ink-2">{it.seller_sku}</div>
                          {it.kanal_kosong.length > 0 && (
                            <div className="text-[11px] text-danger">kosong di {it.kanal_kosong.join(', ')}</div>
                          )}
                        </td>
                        <td className="px-4 py-2"><StokEfektif it={it} /></td>
                        {kanalSel(it, 'px-4 py-2')}
                        <td className="px-4 py-2 text-[13px] text-ink-2 tabular-nums">
                          {it.qty_mo > 0 ? it.qty_mo.toFixed(1) : <span className="text-ink-3">—</span>}
                        </td>
                        <td className="px-4 py-2 text-[13px] tabular-nums"><Cover hari={it.cover_hari} /></td>
                        <td className="px-4 py-2"><RemarkBadge remark={it.remark} text={it.remark_text} /></td>
                        <td className="px-4 py-2"><StatusBadge it={it} /></td>
                      </tr>
                    ))
                  }
                  return rows
                })
              ) : skuList.map(it => (
                <tr key={it.seller_sku} className="hover:bg-bg-3/40">
                  <td className="px-4 py-2.5">
                    <div className="text-[13px] font-mono text-ink">{it.seller_sku}</div>
                    {it.product_name && <div className="text-[11px] text-ink-3 truncate max-w-[400px]">{it.product_name}</div>}
                    {it.kanal_kosong.length > 0 && (
                      <div className="text-[11px] text-danger">kosong di {it.kanal_kosong.join(', ')}</div>
                    )}
                  </td>
                  <td className="px-4 py-2.5"><StokEfektif it={it} /></td>
                  {kanalSel(it, 'px-4 py-2.5')}
                  <td className="px-4 py-2.5 text-[13px] text-ink-2 tabular-nums">
                    {it.qty_mo > 0 ? it.qty_mo.toFixed(1) : <span className="text-ink-3">—</span>}
                  </td>
                  <td className="px-4 py-2.5 text-[13px] tabular-nums"><Cover hari={it.cover_hari} /></td>
                  <td className="px-4 py-2.5"><RemarkBadge remark={it.remark} text={it.remark_text} /></td>
                  <td className="px-4 py-2.5"><StatusBadge it={it} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="flex items-center justify-between px-4 py-3 border-t border-border">
          <span className="text-xs text-ink-3">
            {data && `Halaman ${page} dari ${totalPages} · ${fmtNum(data.total)} ${tampilProduk ? 'produk' : 'SKU'}`}
          </span>
          <div className="flex gap-2">
            <button
              onClick={() => setPage(p => Math.max(1, p - 1))}
              disabled={page === 1}
              className="px-3 py-1 text-xs rounded-lg border border-border text-ink-2 hover:bg-bg-3 disabled:opacity-40"
            >
              ← Prev
            </button>
            <button
              onClick={() => setPage(p => p + 1)}
              disabled={page >= totalPages}
              className="px-3 py-1 text-xs rounded-lg border border-border text-ink-2 hover:bg-bg-3 disabled:opacity-40"
            >
              Next →
            </button>
          </div>
        </div>
      </div>

      {meta && !meta.shopee_synced && (
        <div className="px-4 py-3 bg-warning-bg/30 border border-warning/30 rounded-[10px] text-xs text-warning">
          <strong>Shopee belum sync.</strong> Setelah authorize shop di Koneksi API,
          klik tombol Perbarui stok di atas. Perbandingan antar kanal aktif setelah data Shopee tersedia.
        </div>
      )}
    </div>
  )
}

function Chip({ aktif, count, onClick, children }: {
  aktif: boolean; count: number; onClick: () => void; children: React.ReactNode
}) {
  return (
    <button
      onClick={onClick}
      className={`text-xs px-3 py-1.5 rounded-[6px] border font-medium transition-colors ${
        aktif
          ? 'bg-accent text-white border-accent'
          : 'bg-bg-2 text-ink-2 border-border hover:text-ink hover:bg-bg-3'
      }`}
    >
      {children} <span className={`text-[11px] ml-1 ${aktif ? 'opacity-80' : 'opacity-60'}`}>({fmtNum(count)})</span>
    </button>
  )
}

function KartuSku({ it, adaLazada, varian }: { it: InventoryStatusItem; adaLazada: boolean; varian?: boolean }) {
  return (
    <div className={varian ? 'px-4 py-2.5 pl-8' : 'px-4 py-3'}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="font-mono text-[13px] text-ink break-all">{it.seller_sku}</div>
          {!varian && it.product_name && <div className="text-[11px] text-ink-3 line-clamp-1">{it.product_name}</div>}
        </div>
        <div className="text-right shrink-0"><StokEfektif it={it} /></div>
      </div>
      <RingkasKanal v={it} adaLazada={adaLazada} qtyMo={it.qty_mo} cover={it.cover_hari} />
      {it.kanal_kosong.length > 0 && (
        <div className="mt-1 text-[11px] text-danger">Kosong di {it.kanal_kosong.join(', ')} padahal barang ada</div>
      )}
      <div className="mt-2 flex flex-wrap gap-1.5">
        <RemarkBadge remark={it.remark} text={it.remark_text} />
        <StatusBadge it={it} />
      </div>
    </div>
  )
}

function RingkasKanal({ v, adaLazada, qtyMo, cover }: {
  v: { tiktok_stock: number | null; shopee_stock: number | null; lazada_stock: number | null }
  adaLazada: boolean; qtyMo: number; cover: number | null
}) {
  const kanal: [string, number | null][] = [['TikTok', v.tiktok_stock], ['Shopee', v.shopee_stock]]
  if (adaLazada) kanal.push(['Lazada', v.lazada_stock])
  return (
    <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5 text-xs tabular-nums">
      {kanal.map(([l, n]) => (
        <span key={l}><span className="text-ink-3">{l} </span><StockCell value={n} /></span>
      ))}
      <span><span className="text-ink-3">Jual </span><span className="text-ink-2">{qtyMo > 0 ? `${qtyMo.toFixed(1)}/bln` : '—'}</span></span>
      <span><span className="text-ink-3">Cukup </span><Cover hari={cover} /></span>
    </div>
  )
}

function RemarkBadge({ remark, text }: { remark: InventoryRemark; text: string }) {
  return (
    <span title={text}
          className={`inline-flex items-center text-[11px] px-2.5 py-1 rounded-[6px] border font-medium ${REMARK_META[remark]?.cls ?? ''}`}>
      {REMARK_META[remark]?.label ?? remark}
    </span>
  )
}

function StatusBadge({ it }: { it: InventoryStatusItem }) {
  const meta = STATUS_META[it.status] ?? STATUS_FALLBACK
  const title = it.status === 'timpang' && it.kanal_kosong.length > 0
    ? `Kosong di ${it.kanal_kosong.join(', ')} padahal barangnya ada`
    : undefined
  return (
    <span title={title} className={`inline-flex items-center gap-1 text-[11px] px-2.5 py-1 rounded-[6px] border font-medium ${meta.cls}`}>
      <span>{meta.label}</span>
    </span>
  )
}

function Cover({ hari }: { hari: number | null }) {
  if (hari == null) return <span className="text-ink-3">—</span>
  return <span className={hari < 30 ? 'text-danger font-medium' : 'text-ink-2'}>{fmtNum(hari)} hari</span>
}

function StokAngka({ value }: { value: number }) {
  const cls = value === 0 ? 'text-danger font-medium' : value < 5 ? 'text-warning font-medium' : 'text-ink font-medium'
  return <span className={`text-sm tabular-nums ${cls}`}>{fmtNum(value)}</span>
}

/** Stok efektif. Asal angka (gudang / kanal) ada di tooltip, bukan sebagai
 *  baris kedua di bawah angka: baris kedua membuat sel ini setinggi dua baris
 *  sehingga angkanya tidak sebaris dengan kolom TikTok/Shopee/Lazada. */
function StokEfektif({ it }: { it: InventoryStatusItem }) {
  const g = it.gudang
  const title = it.sumber_stok === 'gudang' && g
    ? `Stok Gudang: fisik ${g.fisik} − dipesan ${g.dipesan} = ${g.tersedia}`
    : 'Belum dihitung di Stok Gudang, memakai stok kanal aktif terbanyak'
  return (
    <span title={title} className="inline-flex items-baseline gap-1 whitespace-nowrap cursor-help">
      <StokAngka value={it.stok} />
      {it.terkunci > 0 && <span className="inline-flex items-center gap-0.5 text-[11px] text-ink-3" title="Terkunci promo"><IkonLock size={12} strokeWidth={1.5} />{fmtNum(it.terkunci)}</span>}
    </span>
  )
}

function StockCell({ value }: { value: number | null }) {
  if (value == null) return <span className="text-xs text-ink-3">—</span>
  const cls = value === 0 ? 'text-danger font-medium' : value < 5 ? 'text-warning font-medium' : 'text-ink font-medium'
  return <span className={`text-sm tabular-nums ${cls}`}>{fmtNum(value)}</span>
}

function FreshnessIndicator({ label, iso, notConnected }: {
  label: string; iso: string | null | undefined; notConnected?: boolean
}) {
  if (notConnected) {
    return <span><span className="text-ink-3">{label}:</span> <span className="text-warning">belum sync</span></span>
  }
  if (!iso) {
    return <span><span className="text-ink-3">{label}:</span> <span className="text-ink-3">—</span></span>
  }
  const date = new Date(iso)
  const mins = (Date.now() - date.getTime()) / 60_000
  const text = mins < 60 ? `${Math.floor(mins)} mnt lalu` : mins < 1440 ? `${Math.floor(mins / 60)} jam lalu` : `${Math.floor(mins / 1440)} hari lalu`
  const cls = mins < 60 ? 'text-success' : mins < 60 * 24 ? 'text-ink-2' : 'text-warning'
  return <span><span className="text-ink-3">{label}:</span> <span className={cls}>{text}</span></span>
}
