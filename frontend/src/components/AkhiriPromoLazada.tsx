import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Button } from '@/components/ui'
import {
  getLazadaShops, getLazadaPromoDaftar, previewLazadaAkhiri, executeLazadaAkhiri,
  type LazadaPromoBaris,
} from '@/api'
import Lapisan from '@/components/ui/Lapisan'

type Jenis = 'voucher' | 'flexi'
type Pilihan = { jenis: Jenis; id: string; nama: string; token: string; peringatan: string[] }

const AKTIF = ['ONGOING', 'NOT_START']
const tgl = (ms?: number) => (ms ? new Date(ms).toLocaleDateString('id-ID', { day: 'numeric', month: 'short', year: 'numeric' }) : '—')

function galat(e: unknown): string {
  const x = e as { response?: { data?: { detail?: unknown } }; message?: string }
  const d = x.response?.data?.detail
  return typeof d === 'string' ? d : x.message || 'Permintaan gagal'
}

export default function AkhiriPromoLazada() {
  const qc = useQueryClient()
  const toko = useQuery({ queryKey: ['lazada-toko'], queryFn: () => getLazadaShops().then((r) => r.data.shop_ids[0] ?? null), staleTime: 300_000 })
  const shop = toko.data ?? null
  const promo = useQuery({
    queryKey: ['lazada-promo-daftar', shop],
    queryFn: () => getLazadaPromoDaftar(shop as string).then((r) => r.data),
    enabled: !!shop,
    staleTime: 30_000,
  })
  const [pilihan, setPilihan] = useState<Pilihan | null>(null)
  const [sibuk, setSibuk] = useState(false)
  const [pesan, setPesan] = useState<{ tipe: 'ok' | 'err'; teks: string } | null>(null)

  const baris: { jenis: Jenis; p: LazadaPromoBaris }[] = [
    ...(promo.data?.voucher ?? []).map((p) => ({ jenis: 'voucher' as const, p })),
    ...(promo.data?.flexi ?? []).map((p) => ({ jenis: 'flexi' as const, p })),
  ].filter(({ p }) => AKTIF.includes(String(p.status).toUpperCase()))

  const siapkan = async (jenis: Jenis, p: LazadaPromoBaris) => {
    if (!shop) return
    setSibuk(true); setPesan(null)
    try {
      const d = (await previewLazadaAkhiri(shop, jenis, String(p.id))).data
      if (!d.ready_to_execute) setPesan({ tipe: 'err', teks: (d.errors ?? []).join('; ') || 'Tidak bisa diakhiri' })
      else setPilihan({ jenis, id: String(p.id), nama: d.promo?.nama ?? String(p.id), token: d.confirmation_token, peringatan: d.peringatan ?? [] })
    } catch (e) { setPesan({ tipe: 'err', teks: galat(e) }) }
    finally { setSibuk(false) }
  }

  const akhiri = async () => {
    if (!shop || !pilihan) return
    setSibuk(true)
    try {
      const d = (await executeLazadaAkhiri(shop, pilihan.token)).data
      setPesan(d.terverifikasi
        ? { tipe: 'ok', teks: `${pilihan.nama} sudah diakhiri (status ${d.status_sesudah}).` }
        : { tipe: 'err', teks: d.error ?? `Belum berubah di Lazada (status ${d.status_sesudah}). Periksa di Seller Center sebelum mencoba lagi.` })
      setPilihan(null)
      qc.invalidateQueries({ queryKey: ['lazada-promo-daftar'] })
    } catch (e) { setPesan({ tipe: 'err', teks: `Hasil belum pasti: ${galat(e)}. Periksa di Lazada sebelum mencoba lagi.` }); setPilihan(null) }
    finally { setSibuk(false) }
  }

  return (
    <section className="space-y-3 rounded-xl border border-border bg-bg-2 p-4">
      <h2 className="text-base font-medium text-ink">Voucher dan Flexi Combo aktif</h2>
      {promo.isLoading && <p className="text-sm text-ink-3">Memuat…</p>}
      {promo.isError && <p className="text-sm text-danger">Daftar tidak bisa dimuat.</p>}
      {pesan && (
        <p role="alert" className={`rounded-lg px-3 py-2 text-sm ${pesan.tipe === 'ok' ? 'bg-success-bg text-success' : 'bg-danger-bg text-danger'}`}>
          {pesan.teks}
        </p>
      )}
      {promo.data && baris.length === 0 && <p className="text-sm text-ink-3">Tidak ada promo yang sedang aktif.</p>}
      {baris.length > 0 && (
        <ul className="divide-y divide-border/50">
          {baris.map(({ jenis, p }) => (
            <li key={`${jenis}-${p.id}`} className="flex flex-wrap items-center justify-between gap-3 py-2 text-sm">
              <div className="min-w-0">
                <p className="text-ink">{p.voucher_name ?? p.name}</p>
                <p className="text-xs text-ink-3">
                  {jenis === 'voucher' ? 'Voucher' : 'Flexi Combo'} · {String(p.status).toLowerCase().replace('_', ' ')} · sampai {tgl(p.period_end_time ?? p.end_time)}
                </p>
              </div>
              <Button type="button" variant="outline" disabled={sibuk} onClick={() => siapkan(jenis, p)}>Akhiri</Button>
            </li>
          ))}
        </ul>
      )}

      {pilihan && (
        <Lapisan className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" role="dialog" aria-modal="true" aria-labelledby="akhiri-judul">
          <div className="w-full max-w-md rounded-xl bg-bg-2 p-5 shadow-xl">
            <h3 id="akhiri-judul" className="text-lg font-medium text-ink">Akhiri {pilihan.nama}?</h3>
            <p className="my-3 text-sm text-warning">Promo berhenti di Lazada sekarang dan tidak bisa dihidupkan lagi dari sini.</p>
            {pilihan.peringatan.map((t) => <p key={t} className="mb-2 text-sm text-ink-2">{t}</p>)}
            <div className="mt-4 flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setPilihan(null)} disabled={sibuk}>Batal</Button>
              <Button type="button" variant="danger" onClick={akhiri} disabled={sibuk}>{sibuk ? 'Memproses…' : 'Akhiri promo'}</Button>
            </div>
          </div>
        </Lapisan>
      )}
    </section>
  )
}
