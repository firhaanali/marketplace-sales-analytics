import { useEffect, useMemo, useState } from 'react'
import { useBatasHP } from '@/hooks/useBatasHP'
import MuatLagi from '@/components/MuatLagi'
import AlurStok from '@/components/AlurStok'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient, keepPreviousData } from '@tanstack/react-query'
import {
  AlertTriangle, ChevronDown, ChevronLeft, ChevronRight, Lock, Store, Trash2, Wand2,
} from 'lucide-react'

import {
  getCakupanMarketplace, getPratinjauRencanaStok, getStokProduk, hapusRencanaStok,
  simpanRencanaStok, type CakupanMarketplaceResp, type SaringanStok, type StokProduk, type StokSku,
} from '@/api'
import { useToast } from '@/components/ui'
import { useAuthStore } from '@/store/authStore'
import { fmtNum } from '@/utils/formatters'
import { LABEL_MP } from '@/config/marketplace'

const SARINGAN: { key: SaringanStok; label: string; hitung: keyof RingkasanHitung; satuan: string }[] = [
  { key: 'semua',      label: 'Semua',          hitung: 'produk',     satuan: 'produk' },
  { key: 'selisih',    label: 'Stok beda',      hitung: 'selisih',    satuan: 'SKU' },
  { key: 'habis',      label: 'Tampil habis',   hitung: 'habis',      satuan: 'SKU' },
  { key: 'satu_kanal', label: 'Cuma 1 kanal',   hitung: 'satu_kanal', satuan: 'SKU' },
  { key: 'rencana',    label: 'Ada rencana',    hitung: 'rencana',    satuan: 'SKU' },
]
type RingkasanHitung = { produk: number; selisih: number; habis: number; satu_kanal: number; rencana: number }

function pesanGalat(e: unknown, cadangan: string) {
  return (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || cadangan
}

export default function SinkronStokPage({ embedded = false }: { embedded?: boolean }) {
  const qc = useQueryClient()
  const toast = useToast()
  const bisaUbah = useAuthStore((s) => s.isStaffOrAbove())

  const [saring, setSaring] = useState<SaringanStok>('semua')
  const [cari, setCari] = useState('')
  const [q, setQ] = useState('')
  const [page, setPage] = useState(1)
  const [terbuka, setTerbuka] = useState<Set<string>>(new Set())
  // Perubahan yang belum disimpan: seller_sku → angka baru ('' = kembalikan).
  const [ubah, setUbah] = useState<Record<string, number | ''>>({})

  useEffect(() => {
    const t = setTimeout(() => { setQ(cari.trim()); setPage(1) }, 350)
    return () => clearTimeout(t)
  }, [cari])

  const { data, isLoading, isFetching, isError, refetch } = useQuery({
    queryKey: ['stok-produk', saring, q, page],
    queryFn: () => getStokProduk({ saring, q, page }).then((r) => r.data),
    placeholderData: keepPreviousData,
  })

  const { data: cakupan, isError: cakupanError } = useQuery({
    queryKey: ['cakupan-marketplace'],
    queryFn: () => getCakupanMarketplace().then((r) => r.data),
  })

  const { data: pratinjau } = useQuery({
    queryKey: ['stok-rencana-pratinjau'],
    queryFn: () => getPratinjauRencanaStok().then((r) => r.data),
  })

  const segarkan = () => {
    qc.invalidateQueries({ queryKey: ['stok-produk'] })
    qc.invalidateQueries({ queryKey: ['stok-rencana-pratinjau'] })
  }

  const simpan = useMutation({
    mutationFn: (items: { seller_sku: string; stok_target: number }[]) => simpanRencanaStok(items),
    onSuccess: (_, items) => {
      toast.success(`${items.length} rencana stok disimpan, belum dikirim ke marketplace.`)
      setUbah({})
      segarkan()
    },
    onError: (e) => toast.error(pesanGalat(e, 'Gagal menyimpan rencana.')),
  })

  const hapus = useMutation({
    mutationFn: (skus?: string[]) => hapusRencanaStok(skus),
    onSuccess: () => { toast.success('Rencana dihapus.'); segarkan() },
    onError: (e) => toast.error(pesanGalat(e, 'Gagal menghapus rencana.')),
  })

  const kanal = data?.kanal ?? []
  const label = (k: string) => data?.kanal_label?.[k] ?? LABEL_MP[k] ?? k
  const produk = data?.produk ?? []
  const lihat = useBatasHP(produk, 15, `${page}|${q}|${saring}`)
  const totalPages = Math.max(1, Math.ceil((data?.total ?? 0) / (data?.per_page ?? 50)))
  const otomatisBuka = saring !== 'semua' || !!q

  const siapSimpan = useMemo(
    () => Object.entries(ubah).filter(([, v]) => v !== '') as [string, number][],
    [ubah],
  )

  const gantiSaring = (s: SaringanStok) => { setSaring(s); setPage(1) }

  function aturNilai(sku: string, nilai: string) {
    setUbah((u) => {
      const n = { ...u }
      if (nilai === '') n[sku] = ''
      else {
        const v = Math.max(0, Math.floor(Number(nilai)))
        if (Number.isFinite(v)) n[sku] = v
      }
      return n
    })
  }

  function samakanKeSaran(p: StokProduk) {
    setUbah((u) => {
      const n = { ...u }
      for (const s of p.sku) {
        // Saran dari gudang berlaku juga untuk SKU yang cuma ada di satu kanal;
        // saran "stok tertinggi antar kanal" butuh minimal dua kanal.
        if (s.saran != null && s.selisih && (s.sumber_saran === 'gudang' || !s.satu_kanal)) {
          n[s.seller_sku] = s.saran
        }
      }
      return n
    })
    setTerbuka((t) => new Set(t).add(p.kunci))
  }

  function bukaTutup(kunci: string) {
    setTerbuka((t) => {
      const n = new Set(t)
      if (n.has(kunci)) n.delete(kunci)
      else n.add(kunci)
      return n
    })
  }

  if (isError) {
    return (
      <div className={embedded ? 'w-full space-y-3 pb-28 sm:space-y-5' : 'w-full space-y-3 px-4 pb-28 pt-6 sm:space-y-5 sm:px-6 lg:px-8'}>
        <div role="alert" className="rounded-xl border border-danger/30 bg-danger-bg p-4 text-sm text-danger">
          Data stok tidak bisa dimuat.{' '}
          <button className="underline font-medium hover:text-danger/80" onClick={() => refetch()}>Coba lagi</button>
        </div>
      </div>
    )
  }

  return (
    <div className={embedded ? 'w-full space-y-3 pb-28 sm:space-y-5' : 'w-full space-y-3 px-4 pb-28 pt-6 sm:space-y-5 sm:px-6 lg:px-8'}>
      <div className={embedded ? 'hidden' : undefined}>
        <h1 className="text-xl font-medium text-ink">Sinkron Stok</h1>
        <p className="mt-1 max-w-3xl text-sm text-ink-3">
          Stok setiap produk dan variannya di semua kanal. Ubah angkanya di sini
          untuk disimpan sebagai <span className="text-ink-2">rencana</span> —
          belum dikirim ke marketplace.
        </p>
      </div>

      <AlurStok aktif="bandingkan" />

      <div className="rounded-xl border border-warning/30 bg-warning-bg px-3 py-2 text-xs text-warning sm:p-4 sm:text-sm">
        <div className="flex items-start gap-2">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" />
          <p className="leading-relaxed sm:hidden">Kirim stok ke marketplace <span className="font-medium">dimatikan</span> selama BigSeller berjalan.</p>
          <p className="hidden leading-relaxed sm:block">
            Pengiriman stok ke marketplace <span className="font-medium">dimatikan</span> selama
            BigSeller berjalan: dua sistem yang menulis stok akan saling menimpa.
          </p>
        </div>
      </div>

      {cakupan && (
        <div className="tabbar !gap-x-5 items-center text-sm">
          <span className="flex items-center gap-1.5 text-ink-3"><Store size={14} /> <span className="hidden sm:inline">Katalog aktif:</span></span>
          {Object.entries(cakupan.kanal).map(([mp, v]) => (
            <span key={mp}>
              <span className="text-ink-3">{LABEL_MP[mp] ?? mp} </span>
              <span className="tabular-nums text-ink">{fmtNum(v.varian_aktif ?? 0)}</span>
              <span className="text-ink-3"> / {fmtNum(v.baris ?? 0)}</span>
            </span>
          ))}
        </div>
      )}

      {cakupanError && <p role="alert" className="text-sm text-danger">Kandidat Lazada tidak bisa dimuat.</p>}
      {cakupan && <KandidatLazada data={cakupan} />}

      {data?.ringkasan && !data.status && (
        <p className="hidden text-xs leading-relaxed text-ink-3 sm:block">
          Saran stok memakai <span className="text-ink-2">Stok Gudang</span> untuk{' '}
          {fmtNum(data.ringkasan.gudang ?? 0)} dari {fmtNum(data.ringkasan.sku)} SKU. Sisanya memakai stok
          tertinggi antar kanal, hanya aman untuk penyelarasan sekali, karena pesanan di satu kanal akan
          “dikembalikan” oleh kanal lain.{' '}
          <Link to="/stok?tab=gudang" className="text-accent underline underline-offset-2">Hitung di Stok Gudang</Link>
        </p>
      )}

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="tabbar !gap-2 sm:!flex-wrap">
          {SARINGAN.map((s) => (
            <button
              key={s.key}
              onClick={() => gantiSaring(s.key)}
              className={`rounded-[6px] border px-3 py-1.5 text-xs transition-colors ${
                saring === s.key ? 'border-accent bg-accent text-white' : 'border-border bg-bg-2 text-ink-2 hover:text-ink'
              }`}
            >
              {s.label}{' '}
              <span className="tabular-nums">{fmtNum(data?.ringkasan?.[s.hitung] ?? 0)}</span>
              <span className="hidden opacity-70 sm:inline"> {s.satuan}</span>
            </button>
          ))}
        </div>
        <input
          value={cari}
          onChange={(e) => setCari(e.target.value)}
          placeholder="Cari"
          className="w-full rounded-[10px] border border-border-2 bg-bg-2 px-3.5 py-2 text-base text-ink sm:w-[240px] sm:text-sm"
        />
      </div>

      {isLoading && <div className="text-sm text-ink-3">Memuat…</div>}
      {data?.status === 'snapshot_belum_ada' && (
        <div className="text-sm text-ink-3">{data.catatan}</div>
      )}
      {!isLoading && data && !data.status && produk.length === 0 && (
        <div className="rounded-xl border border-border bg-bg-2 p-5 text-sm text-ink-3">
          Tidak ada produk untuk saringan ini.
        </div>
      )}

      <div className={`space-y-3 ${isFetching ? 'opacity-70' : ''}`}>
        {lihat.tampil.map((p) => {
          const buka = otomatisBuka || terbuka.has(p.kunci)
          return (
            <div key={p.kunci} className="rounded-xl border border-border bg-bg-2">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
                <button
                  onClick={() => bukaTutup(p.kunci)}
                  className="flex min-w-0 flex-1 basis-full items-center gap-2 text-left sm:basis-0"
                  aria-expanded={buka}
                >
                  <ChevronDown
                    size={16}
                    className={`shrink-0 text-ink-3 transition-transform ${buka ? '' : '-rotate-90'}`}
                  />
                  <div className="min-w-0">
                    <div className="line-clamp-2 text-sm font-medium text-ink" title={p.nama ?? p.kunci}>{p.nama ?? p.kunci}</div>
                    <div className="text-[11px] text-ink-3">
                      {p.kunci} · {fmtNum(p.sku.length)} SKU
                      {(p.n_habis ?? 0) > 0 && <span className="text-danger"> · {p.n_habis} tampil habis</span>}
                      {p.n_selisih > 0 && <span className="text-danger"> · {p.n_selisih} beda</span>}
                      {p.n_rencana > 0 && <span className="text-accent"> · {p.n_rencana} rencana</span>}
                    </div>
                  </div>
                </button>
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2 pl-6 sm:pl-0">
                  <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
                    {kanal.filter((k) => k in p.total).map((k) => (
                      <span key={k}>
                        <span className="text-ink-3">{label(k)} </span>
                        <span className="tabular-nums text-ink">{fmtNum(p.total[k])}</span>
                      </span>
                    ))}
                  </div>
                  {bisaUbah && p.n_selisih > 0 && (
                    <button
                      onClick={() => samakanKeSaran(p)}
                      className="flex items-center gap-1 rounded-[8px] border border-border bg-bg-3 px-2.5 py-1.5 text-xs text-ink-2 hover:text-ink"
                      title="Isi stok baru semua SKU yang beda dengan saran: tersedia di Stok Gudang bila sudah dihitung, selain itu stok tertinggi antar kanal aktif"
                    >
                      <Wand2 size={12} /> Samakan ke saran
                    </button>
                  )}
                </div>
              </div>

              {buka && (
                <div className="px-4 pb-1 md:hidden">
                  {p.sku.map((s) => (
                    <KartuSku
                      key={s.seller_sku}
                      s={s}
                      kanal={kanal}
                      labelKanal={label}
                      nilai={ubah[s.seller_sku]}
                      bisaUbah={bisaUbah}
                      onUbah={(v) => aturNilai(s.seller_sku, v)}
                    />
                  ))}
                </div>
              )}
              {buka && (
                <div className="hidden overflow-x-auto border-t border-border px-4 pb-3 md:block">
                  <table className="w-full min-w-[560px] text-sm">
                    <thead>
                      <tr className="text-left text-xs text-ink-3">
                        <th className="py-2 pr-4 font-normal">SKU</th>
                        {kanal.map((k) => (
                          <th key={k} className="py-2 pr-4 text-right font-normal">{label(k)}</th>
                        ))}
                        <th className="py-2 pl-2 text-right font-normal">Stok baru</th>
                      </tr>
                    </thead>
                    <tbody>
                      {p.sku.map((s) => (
                        <BarisSku
                          key={s.seller_sku}
                          s={s}
                          kanal={kanal}
                          labelKanal={label}
                          nilai={ubah[s.seller_sku]}
                          bisaUbah={bisaUbah}
                          onUbah={(v) => aturNilai(s.seller_sku, v)}
                        />
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )
        })}
        <MuatLagi sisa={lihat.sisa} onClick={lihat.lagi} />
      </div>

      {(data?.total ?? 0) > 0 && (
        <div className="flex items-center justify-between text-xs text-ink-3">
          <span>{fmtNum(data!.total)} produk · halaman {page} dari {totalPages}</span>
          <div className="flex gap-1.5">
            <button
              disabled={page <= 1}
              onClick={() => setPage((x) => x - 1)}
              className="rounded-[8px] border border-border bg-bg-3 p-1.5 text-ink-2 hover:text-ink disabled:opacity-40"
              aria-label="Halaman sebelumnya"
            >
              <ChevronLeft size={14} />
            </button>
            <button
              disabled={page >= totalPages}
              onClick={() => setPage((x) => x + 1)}
              className="rounded-[8px] border border-border bg-bg-3 p-1.5 text-ink-2 hover:text-ink disabled:opacity-40"
              aria-label="Halaman berikutnya"
            >
              <ChevronRight size={14} />
            </button>
          </div>
        </div>
      )}

      {pratinjau && pratinjau.jumlah_rencana > 0 && (
        <PanelPratinjau
          data={pratinjau}
          bisaUbah={bisaUbah}
          menghapus={hapus.isPending}
          onHapus={(skus) => hapus.mutate(skus)}
        />
      )}

      {bisaUbah && Object.keys(ubah).length > 0 && (
        <div className="fixed inset-x-0 bottom-[calc(4rem+env(safe-area-inset-bottom))] z-30 border-t border-border bg-bg-2/95 px-4 py-3 backdrop-blur md:bottom-0 md:left-[var(--sidebar-width)]">
          <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3">
            <span className="text-sm text-ink-2">
              {fmtNum(siapSimpan.length)} perubahan belum disimpan
            </span>
            <div className="flex gap-2">
              <button
                onClick={() => setUbah({})}
                className="rounded-[10px] border border-border bg-bg-3 px-3.5 py-2 text-sm text-ink-2 hover:text-ink"
              >
                Batal
              </button>
              <button
                disabled={siapSimpan.length === 0 || simpan.isPending}
                onClick={() => simpan.mutate(siapSimpan.map(([seller_sku, stok_target]) => ({ seller_sku, stok_target })))}
                className="rounded-[10px] bg-ink px-3.5 py-2 text-sm font-medium text-bg hover:opacity-90 disabled:opacity-40"
              >
                {simpan.isPending ? 'Menyimpan…' : 'Simpan sebagai rencana'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function BarisSku({
  s, kanal, labelKanal, nilai, bisaUbah, onUbah,
}: {
  s: StokSku
  kanal: string[]
  labelKanal: (k: string) => string
  nilai: number | '' | undefined
  bisaUbah: boolean
  onUbah: (v: string) => void
}) {
  const [rinci, setRinci] = useState(false)
  const tampil = nilai !== undefined ? nilai : (s.rencana ?? '')
  const diubah = nilai !== undefined
  return (
    <>
    <tr className="border-t border-border">
      <td className="py-2 pr-4">
        <button
          onClick={() => setRinci((x) => !x)}
          className="text-left text-ink-2 underline decoration-dotted underline-offset-4 hover:text-ink"
          title="Lihat listing yang dibaca di tiap kanal"
        >
          {s.seller_sku}
        </button>
        {s.satu_kanal && <div className="text-[11px] text-ink-3">cuma aktif di 1 kanal</div>}
        {s.gudang && (
          <div className="text-[11px] text-ink-3">gudang: tersedia <span className="tabular-nums text-ink-2">{fmtNum(s.gudang.tersedia)}</span></div>
        )}
      </td>
      {kanal.map((k) => {
        const v = s.kanal[k]
        if (!v) return <td key={k} className="py-2 pr-4 text-right text-ink-3">—</td>
        const habis = v.aktif && v.stok === 0 && (s.saran ?? 0) > 0
        const beda = v.aktif && s.saran != null && v.stok !== s.saran
        return (
          <td key={k} className="py-2 pr-4 text-right tabular-nums">
            <span className={!v.aktif ? 'text-ink-3 line-through' : habis ? 'font-medium text-danger' : beda ? 'text-warning' : 'text-ink'}>
              {fmtNum(v.stok)}
            </span>
            {v.terkunci > 0 && (
              <span className="ml-1 inline-flex items-center gap-0.5 text-[11px] text-ink-3" title="Termasuk unit terkunci promo, stok baru tidak boleh di bawah angka ini">
                <Lock size={10} />{v.terkunci}
              </span>
            )}
            {!v.aktif && <div className="text-[11px] text-ink-3">nonaktif</div>}
            {v.aktif && v.stok_nonaktif > 0 && (
              <div className="text-[11px] text-ink-3" title="Stok di listing nonaktif/diblokir ber-SKU sama, tidak dihitung">
                +{fmtNum(v.stok_nonaktif)} nonaktif
              </div>
            )}
          </td>
        )
      })}
      <td className="py-2 pl-2 text-right">
        {bisaUbah ? (
          <input
            type="number"
            inputMode="numeric"
            min={0}
            value={tampil}
            placeholder={s.saran != null ? String(s.saran) : ''}
            onChange={(e) => onUbah(e.target.value)}
            className={`w-20 rounded-[8px] border bg-bg-3 px-2 py-1 text-right text-sm tabular-nums text-ink ${
              diubah ? 'border-accent' : s.rencana != null ? 'border-accent/40' : 'border-border'
            }`}
          />
        ) : (
          <span className="tabular-nums text-ink-2">{s.rencana ?? '—'}</span>
        )}
      </td>
    </tr>
    {rinci && (
      <tr className="bg-bg-3/60">
        <td colSpan={kanal.length + 2} className="px-3 py-2.5 text-xs">
          <DetailListing s={s} kanal={kanal} labelKanal={labelKanal} />
        </td>
      </tr>
    )}
    </>
  )
}

function DetailListing({
  s, kanal, labelKanal,
}: { s: StokSku; kanal: string[]; labelKanal: (k: string) => string }) {
  return (
    <>
      {kanal.filter((k) => s.kanal[k]).map((k) => (
        <div key={k} className="mb-1.5 last:mb-0">
          <div className="text-ink-2">{labelKanal(k)}</div>
          {s.kanal[k].detail.map((l) => (
            <div key={l.varian_id} className={`ml-3 break-words tabular-nums ${l.aktif ? 'text-ink-2' : 'text-ink-3'}`}>
              produk {l.produk_id} · varian {l.varian_id} ·{' '}
              <span className={l.aktif ? 'text-success' : 'text-danger'}>{l.status ?? '—'}</span>
              {' '}· stok {fmtNum(l.stok_total ?? l.stok)}
              {l.terkunci > 0 && <> ({fmtNum(l.terkunci)} terkunci promo)</>}
              {l.dilihat && <> · terakhir terlihat {fmtTanggal(l.dilihat)}</>}
              {l.gudang && l.gudang.length > 0 && (
                <> · gudang {l.gudang.map((g) => `${g.warehouse_id} (${fmtNum(g.quantity)})`).join(', ')}</>
              )}
            </div>
          ))}
        </div>
      ))}
    </>
  )
}

function KartuSku({
  s, kanal, labelKanal, nilai, bisaUbah, onUbah,
}: {
  s: StokSku
  kanal: string[]
  labelKanal: (k: string) => string
  nilai: number | '' | undefined
  bisaUbah: boolean
  onUbah: (v: string) => void
}) {
  const [rinci, setRinci] = useState(false)
  const tampil = nilai !== undefined ? nilai : (s.rencana ?? '')
  const diubah = nilai !== undefined
  return (
    <div className="border-t border-border py-2.5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <button
            onClick={() => setRinci((x) => !x)}
            className="max-w-full truncate text-left text-sm text-ink-2 underline decoration-dotted underline-offset-4"
          >
            {s.seller_sku}
          </button>
          <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-xs">
            {kanal.filter((k) => s.kanal[k]).map((k) => {
              const v = s.kanal[k]
              const habis = v.aktif && v.stok === 0 && (s.saran ?? 0) > 0
              const beda = v.aktif && s.saran != null && v.stok !== s.saran
              return (
                <span key={k} className="tabular-nums">
                  <span className="text-ink-3">{labelKanal(k)} </span>
                  <span className={!v.aktif ? 'text-ink-3 line-through' : habis ? 'font-medium text-danger' : beda ? 'text-warning' : 'text-ink'}>
                    {fmtNum(v.stok)}
                  </span>
                  {v.terkunci > 0 && <span className="text-ink-3" title="Terkunci promo"> · {v.terkunci} terkunci</span>}
                  {!v.aktif && <span className="text-[11px] text-ink-3"> nonaktif</span>}
                  {v.aktif && v.stok_nonaktif > 0 && (
                    <span className="text-[11px] text-ink-3"> (+{fmtNum(v.stok_nonaktif)} nonaktif)</span>
                  )}
                </span>
              )
            })}
          </div>
          {s.satu_kanal && <div className="text-[11px] text-ink-3">cuma aktif di 1 kanal</div>}
          {s.gudang && (
            <div className="text-[11px] text-ink-3">gudang: tersedia <span className="tabular-nums text-ink-2">{fmtNum(s.gudang.tersedia)}</span></div>
          )}
        </div>
        {bisaUbah ? (
          <input
            type="number"
            inputMode="numeric"
            min={0}
            value={tampil}
            placeholder={s.saran != null ? String(s.saran) : ''}
            onChange={(e) => onUbah(e.target.value)}
            aria-label={`Stok baru ${s.seller_sku}`}
            className={`w-20 shrink-0 rounded-[8px] border bg-bg-3 px-2 py-1.5 text-right text-base tabular-nums text-ink ${
              diubah ? 'border-accent' : s.rencana != null ? 'border-accent/40' : 'border-border'
            }`}
          />
        ) : (
          <span className="shrink-0 tabular-nums text-ink-2">{s.rencana ?? '—'}</span>
        )}
      </div>
      {rinci && (
        <div className="mt-2 rounded-[8px] bg-bg-3/60 px-2.5 py-2 text-xs">
          <DetailListing s={s} kanal={kanal} labelKanal={labelKanal} />
        </div>
      )}
    </div>
  )
}

function fmtTanggal(iso: string) {
  return new Date(iso).toLocaleString('id-ID', {
    day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Jakarta',
  })
}

function PanelPratinjau({
  data, bisaUbah, menghapus, onHapus,
}: {
  data: NonNullable<Awaited<ReturnType<typeof getPratinjauRencanaStok>>['data']>
  bisaUbah: boolean
  menghapus: boolean
  onHapus: (skus?: string[]) => void
}) {
  const label = (k: string) => data.kanal_label?.[k] ?? LABEL_MP[k] ?? k
  return (
    <div className="rounded-xl border border-border bg-bg-2 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-sm font-medium text-ink">Rencana tersimpan, pratinjau kirim</div>
          <div className="mt-1 text-xs text-ink-3">
            {fmtNum(data.jumlah_rencana)} SKU · {fmtNum(data.akan_dikirim)} perubahan akan dikirim
            {data.ditolak > 0 && <span className="text-danger"> · {fmtNum(data.ditolak)} ditolak</span>}
            {data.basi > 0 && <span className="text-warning"> · {fmtNum(data.basi)} stoknya sudah berubah</span>}
          </div>
          {Object.keys(data.panggilan_api).length > 0 && (
            <div className="mt-1 text-xs text-ink-3">
              Panggilan API:{' '}
              {Object.entries(data.panggilan_api).map(([k, n]) => `${label(k)} ${n}`).join(' · ')}
            </div>
          )}
        </div>
        <div className="flex gap-2">
          {bisaUbah && (
            <button
              disabled={menghapus}
              onClick={() => { if (confirm('Hapus SEMUA rencana stok?')) onHapus() }}
              className="rounded-[10px] border border-danger/30 px-3 py-2 text-xs text-danger hover:bg-danger-bg disabled:opacity-40"
            >
              Hapus semua
            </button>
          )}
          <button
            disabled
            title={data.catatan}
            className="flex cursor-not-allowed items-center gap-1.5 rounded-[10px] bg-bg-3 px-3 py-2 text-xs text-ink-3"
          >
            <Lock size={12} /> Terapkan ke marketplace
          </button>
        </div>
      </div>
      <p className="mt-3 text-xs text-ink-3">{data.catatan}</p>
      {(data.prasyarat ?? []).length > 0 && (
        <ul className="mt-2 space-y-1 text-xs text-warning">
          {data.prasyarat!.map((p) => <li key={p}>{p}</li>)}
        </ul>
      )}

      <div className="mt-4 overflow-x-auto">
        <table className="w-full min-w-[560px] text-sm">
          <thead>
            <tr className="text-left text-xs text-ink-3">
              <th className="pb-2 pr-4 font-normal">SKU</th>
              <th className="pb-2 pr-4 text-right font-normal">Target</th>
              <th className="pb-2 pr-4 font-normal">Per kanal</th>
              <th className="pb-2 font-normal"></th>
            </tr>
          </thead>
          <tbody>
            {data.rencana.map((r) => (
              <tr key={r.seller_sku} className="border-t border-border align-top">
                <td className="py-2.5 pr-4">
                  <div className="text-ink-2">{r.seller_sku}</div>
                  <div className="text-[11px] text-ink-3">{r.diubah_oleh ?? '—'}</div>
                </td>
                <td className="py-2.5 pr-4 text-right tabular-nums text-ink">{fmtNum(r.stok_target)}</td>
                <td className="py-2.5 pr-4 text-xs">
                  {r.hilang && <div className="text-danger">SKU tidak ada lagi di kanal mana pun</div>}
                  {r.perubahan.map((p) => (
                    <div key={p.kanal} className={p.status === 'ditolak' ? 'text-danger' : p.status === 'tetap' || p.status === 'dilewati' ? 'text-ink-3' : 'text-ink-2'}>
                      {label(p.kanal)}: <span className="tabular-nums">{fmtNum(p.dari)} → {fmtNum(p.menjadi)}</span>
                      {p.status === 'tetap' && ' (sudah sama)'}
                      {p.alasan && `, ${p.alasan}`}
                      {p.listing > 1 && ` · ${p.listing} listing`}
                      {p.listing_nonaktif > 0 && ` · ${p.listing_nonaktif} listing nonaktif dilewati`}
                    </div>
                  ))}
                  {Object.entries(r.berubah_sejak_rencana).map(([k, v]) => (
                    <div key={k} className="text-warning">
                      {label(k)} berubah {fmtNum(v.saat_rencana)} → {fmtNum(v.sekarang)} sejak rencana dibuat, periksa ulang target
                    </div>
                  ))}
                </td>
                <td className="py-2.5 text-right">
                  {bisaUbah && (
                    <button
                      disabled={menghapus}
                      onClick={() => onHapus([r.seller_sku])}
                      className="rounded-[8px] p-1.5 text-ink-3 hover:bg-bg-3 hover:text-danger disabled:opacity-40"
                      aria-label={`Hapus rencana ${r.seller_sku}`}
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function KandidatLazada({ data }: { data: CakupanMarketplaceResp }) {
  const [batas, setBatas] = useState(20)
  const kandidat = data.lazada_kandidat
  if (!kandidat) return <p className="text-xs text-ink-3">Daftar kandidat Lazada belum tersedia di server.</p>
  return (
    <details className="rounded-xl border border-border bg-bg-2 p-4">
      <summary className="cursor-pointer text-sm font-medium text-ink">Kandidat listing Lazada ({kandidat.items.length})</summary>
      <p className="mt-2 text-xs text-ink-3">Hanya kandidat dari TikTok aktif, bukan bukti listing belum ada. Periksa di Seller Center sebelum membuat listing.</p>
      <p className="mt-2 text-xs text-ink-3">Snapshot terbaru: {(['tiktok', 'lazada'] as const).map(mp => `${LABEL_MP[mp]}: ${data.kanal[mp]?.snapshot_terbaru ? new Date(data.kanal[mp].snapshot_terbaru!).toLocaleString('id-ID') : 'tidak tersedia'}`).join(' · ')}</p>
      {!kandidat.data_tersedia && <p className="mt-2 text-sm text-danger">Snapshot TikTok atau Lazada kosong atau tidak tersedia. Kandidat tidak dapat ditentukan.</p>}
      {kandidat.snapshot_lama.length > 0 && <p className="mt-2 text-sm text-warning">Snapshot lebih dari 24 jam: {kandidat.snapshot_lama.map(mp => LABEL_MP[mp] ?? mp).join(', ')}. Periksa ulang sebelum mengambil keputusan.</p>}
      {kandidat.data_tersedia && kandidat.items.length === 0 && <p className="mt-3 text-sm text-ink-3">Tidak ada kandidat dari pencocokan snapshot ini.</p>}
      {kandidat.items.slice(0, batas).map(item => (
        <div key={item.kunci} className="mt-3 border-t border-border pt-3 text-sm">
          <div className="font-medium text-ink">{item.produk || item.kunci}</div>
          <p className="text-xs text-ink-3">Kunci: {item.kunci} · {item.indikasi === 'belum_tercocok' ? 'Belum tercocok di snapshot Lazada' : item.indikasi === 'ada_tidak_aktif' ? 'Ada di Lazada, tidak aktif' : 'Status Lazada tidak dikenal'}{item.sumber_ambigu ? ' · Sumber TikTok ambigu' : ''}</p>
          <details className="mt-1 text-xs text-ink-3">
            <summary className="cursor-pointer">Bukti pencocokan</summary>
            <p>SKU TikTok: {item.sku_tiktok.join(', ') || '—'}</p>
            <p>ID TikTok: {item.id_tiktok.join(', ') || '—'}</p>
            <p>SKU Lazada: {item.sku_lazada.join(', ') || '—'}</p>
            <p>ID Lazada: {item.id_lazada.join(', ') || '—'} · Status: {item.status_lazada.join(', ') || '—'}</p>
          </details>
        </div>
      ))}
      {batas < kandidat.items.length && <button className="mt-3 text-sm text-accent underline" onClick={() => setBatas(n => n + 20)}>Muat lagi</button>}
    </details>
  )
}
