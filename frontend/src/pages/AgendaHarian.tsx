import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getAgendaHarian, putuskanUsulan, type AgendaHarian as Agenda, type RekamJejak } from '@/api'
import { fmtNum } from '@/utils/formatters'

const JENIS: Record<string, string> = {
  harga_shopee: 'Naikkan harga Shopee',
  harga_tiktok: 'Turunkan harga TikTok',
  harga_lazada: 'Harga diskon Lazada',
  komisi_kreator_tiktok: 'Komisi khusus kreator',
  jeda_iklan_shopee: 'Jeda iklan Shopee',
}
const MP: Record<string, string> = { tiktok: 'TikTok', shopee: 'Shopee', lazada: 'Lazada' }
const VERDICT: Record<string, string> = { naik: 'naik', turun: 'turun', datar: 'tidak berubah' }

function Bagian({ judul, jumlah, children }: { judul: string; jumlah?: number; children: React.ReactNode }) {
  return (
    <section className="space-y-2">
      <h2 className="text-base font-medium text-ink">{judul}{jumlah != null && ` (${fmtNum(jumlah)})`}</h2>
      <div className="divide-y divide-border rounded-xl border border-border bg-bg-2">{children}</div>
    </section>
  )
}

const Baris = ({ children }: { children: React.ReactNode }) => <div className="px-4 py-3 text-sm text-ink-2">{children}</div>

/** Approve/reject one pending proposal. Approving may write to a store, so it asks once more. */
function TombolPutusan({ id }: { id: number }) {
  const qc = useQueryClient()
  const [pesan, setPesan] = useState<{ teks: string; ok: boolean } | null>(null)
  const m = useMutation({
    mutationFn: (setuju: boolean) => putuskanUsulan(id, setuju),
    onSuccess: (r) => {
      const ok = r.status === 'selesai' || r.status === 'ditolak'
      setPesan({ ok, teks: r.status === 'ditolak' ? 'Ditolak.' : r.status === 'selesai'
        ? (r.terverifikasi === false ? 'Dikirim, tetapi hasilnya belum terbaca di marketplace. Cek manual.' : 'Dijalankan.')
        : `Gagal: ${r.galat ?? 'tidak diketahui'}` })
      qc.invalidateQueries({ queryKey: ['agenda-harian'] })
    },
    onError: (e: unknown) => {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setPesan({ ok: false, teks: detail ?? 'Gagal mengirim keputusan.' })
    },
  })
  if (pesan) return <div className={`mt-2 text-xs ${pesan.ok ? 'text-success' : 'text-danger'}`}>{pesan.teks}</div>
  return (
    <div className="mt-2 flex gap-2">
      <button type="button" disabled={m.isPending}
        onClick={() => window.confirm('Jalankan usulan ini ke toko? Gerbang harga/margin dicek ulang sebelum dikirim.') && m.mutate(true)}
        className="rounded-md bg-accent px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50">
        {m.isPending ? 'Memproses…' : 'Setujui'}
      </button>
      <button type="button" disabled={m.isPending} onClick={() => m.mutate(false)}
        className="rounded-md border border-border px-3 py-1.5 text-xs font-medium text-ink-2 hover:text-ink disabled:opacity-50">
        Tolak
      </button>
    </div>
  )
}

const rekam = (r: RekamJejak) =>
  r.berhasil + r.gagal === 0 ? 'belum ada hasil serupa' : `${r.berhasil} berhasil · ${r.gagal} gagal`

export default function AgendaHarian() {
  const q = useQuery({ queryKey: ['agenda-harian'], queryFn: getAgendaHarian, staleTime: 15 * 60_000 })
  if (q.isLoading) return <p className="text-sm text-ink-3">Menyusun agenda…</p>
  if (q.isError || !q.data) return <p className="rounded-xl bg-danger-bg p-4 text-sm text-danger">Agenda tidak bisa dimuat.</p>
  const d: Agenda = q.data
  const kosong = !d.menunggu.length && !d.restock.length && !d.dipilih.length && !d.ditahan.length
    && !d.baru_dinilai.length && !d.undangan.menjual.length && !d.listing?.perlu && !d.listing?.selesai.length
  return (
    <div className="space-y-6">
      {!d.persetujuan_telegram && (
        <p className="text-xs text-ink-3">Persetujuan lewat Telegram dimatikan, jadi usulan diputuskan di halaman ini.</p>
      )}
      {Object.keys(d.galat).length > 0 && (
        <p className="text-xs text-warning">Sebagian tidak terbaca: {Object.keys(d.galat).join(', ')}</p>
      )}
      {kosong && <p className="rounded-xl border border-border bg-bg-2 p-4 text-sm text-ink-2">Tidak ada yang perlu dikerjakan hari ini.</p>}

      {d.dipilih.length > 0 && (
        <Bagian judul="Kandidat usulan hari ini" jumlah={d.dipilih.length}>
          {d.dipilih.map((p) => (
            <Baris key={`${p.jenis}-${p.target}`}>
              <div className="text-xs font-medium text-ink">{JENIS[p.jenis] ?? p.jenis}</div>
              <div className="mt-0.5">{p.ringkasan}</div>
              <div className="mt-1 text-xs text-ink-3">Rekam jejak: {rekam(p.rekam)}</div>
            </Baris>
          ))}
        </Bagian>
      )}

      {d.menunggu.length > 0 && (
        <Bagian judul="Menunggu persetujuan" jumlah={d.menunggu.length}>
          {d.menunggu.map((u) => (
            <Baris key={u.id}>
              <div className="text-xs font-medium text-ink">#{u.id} · {JENIS[u.jenis] ?? u.jenis}</div>
              <div className="mt-0.5">{u.ringkasan}</div>
              <TombolPutusan id={u.id} />
            </Baris>
          ))}
        </Bagian>
      )}

      {d.restock.length > 0 && (
        <Bagian judul="Restock mendesak" jumlah={d.restock.length}>
          {d.restock.map((r) => (
            <Baris key={r.sku}>
              <div className="flex flex-wrap items-baseline justify-between gap-x-4">
                <span className="font-medium text-ink">{r.produk}</span>
                <span className="tabular-nums text-xs">
                  stok {fmtNum(r.stok)}{r.hari_tersisa != null && ` · habis ±${Math.round(r.hari_tersisa)} hari`} · pesan {fmtNum(r.pesan)} pcs
                </span>
              </div>
            </Baris>
          ))}
        </Bagian>
      )}

      {(d.baru_dinilai.length > 0 || d.undangan.menjual.length > 0) && (
        <Bagian judul="Hasil yang baru bisa dinilai">
          {d.baru_dinilai.map((a) => (
            <Baris key={`${a.jenis}-${a.marketplace}-${a.nama}`}>
              <span className="capitalize text-ink">{a.nama}</span> {MP[a.marketplace] ?? a.marketplace}: penjualan{' '}
              <span className={a.verdict === 'naik' ? 'text-success' : a.verdict === 'turun' ? 'text-danger' : ''}>
                {VERDICT[a.verdict] ?? a.verdict}
              </span>{' '}
              <span className="tabular-nums text-ink-3">({a.sebelum ?? 0} → {a.sesudah ?? 0} pcs)</span>
            </Baris>
          ))}
          {d.undangan.menjual.length > 0 && (
            <Baris>Kreator undangan yang sudah menjual: {d.undangan.menjual.join(', ')} · dari {fmtNum(d.undangan.total)} diundang</Baris>
          )}
        </Bagian>
      )}

      {d.listing && (d.listing.selesai.length > 0 || d.listing.perlu > 0) && (
        <Bagian judul="Listing TikTok & Tokopedia">
          {d.listing.selesai.length > 0 && (
            <Baris><span className="text-success">Baru beres:</span> {d.listing.selesai.map((x) => `${x.produk} (${x.masalah})`).join(', ')}</Baris>
          )}
          {d.listing.perlu > 0 && (
            <Baris>
              {fmtNum(d.listing.perlu)} produk perlu perbaikan: {Object.entries(d.listing.per_kode).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${k} ${n}`).join(', ')}.{' '}
              <a href="/insight?tab=optimasi" className="text-accent hover:underline">Buka Optimasi Listing</a>
            </Baris>
          )}
        </Bagian>
      )}

      {d.ditahan.length > 0 && (
        <Bagian judul="Ditahan karena hasil sebelumnya buruk" jumlah={d.ditahan.length}>
          {d.ditahan.map((x) => (
            <Baris key={x.jenis}>
              {JENIS[x.jenis] ?? x.jenis}: {x.gagal} dari {x.berhasil + x.gagal} aksi serupa gagal, jadi {fmtNum(x.jumlah)} kandidat tidak diusulkan
            </Baris>
          ))}
        </Bagian>
      )}
    </div>
  )
}
