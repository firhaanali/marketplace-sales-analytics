import { useEffect, useState } from 'react'

import { aturKirim, pratinjauAturKirim, type MarketplaceResi } from '@/api'
import Lapisan from '@/components/ui/Lapisan'

type Paket = { marketplace: MarketplaceResi; packageId: string; shopId?: string; order?: string }
type Baris = Paket & {
  tahap: 'baca' | 'siap' | 'ditolak' | 'preorder' | 'jalan' | 'selesai' | 'gagal' | 'dilewati'
  konfirmasi?: string
  info?: string
}

const pesan = (e: unknown, cadangan: string) =>
  (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || cadangan

export default function AturMassalModal({ paket, onTutup, onSelesai }: {
  paket: Paket[]; onTutup: () => void; onSelesai: () => void
}) {
  const [baris, setBaris] = useState<Baris[]>(paket.map((p) => ({ ...p, tahap: 'baca' })))
  const [paksa, setPaksa] = useState(false)
  const [jalan, setJalan] = useState(false)
  const [selesai, setSelesai] = useState(false)

  const ubah = (i: number, b: Partial<Baris>) => setBaris((prev) => prev.map((x, k) => (k === i ? { ...x, ...b } : x)))

  useEffect(() => {
    let batal = false
    ;(async () => {
      for (let i = 0; i < paket.length && !batal; i++) {
        try {
          const d = (await pratinjauAturKirim(paket[i].marketplace, paket[i].packageId, paket[i].shopId)).data
          if (!d.dapat_diatur) ubah(i, { tahap: 'ditolak', info: d.alasan_tolak ?? 'Tidak bisa diatur' })
          else if (d.preorder_dugaan) ubah(i, { tahap: 'preorder', konfirmasi: d.konfirmasi ?? undefined, info: `Dugaan pre-order (${d.hari_ke_batas_kirim ?? '?'} hari ke batas kirim)` })
          else ubah(i, { tahap: 'siap', konfirmasi: d.konfirmasi ?? undefined, info: `${d.kurir ?? '—'} · batas ${d.hari_ke_batas_kirim ?? '?'} hari` })
        } catch (e) {
          ubah(i, { tahap: 'ditolak', info: pesan(e, 'Paket tidak bisa dibaca') })
        }
      }
    })()
    return () => { batal = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const dibaca = baris.every((b) => b.tahap !== 'baca')
  const target = baris
    .map((b, i) => ({ b, i }))
    .filter(({ b }) => b.konfirmasi && (b.tahap === 'siap' || (b.tahap === 'preorder' && paksa)))

  async function jalankan() {
    setJalan(true)
    let berhenti = false
    for (const [urutan, { b, i }] of target.entries()) {
      if (berhenti) { ubah(i, { tahap: 'dilewati', info: 'Dihentikan karena galat sebelumnya' }); continue }
      ubah(i, { tahap: 'jalan' })
      try {
        const r = (await aturKirim({
          marketplace: b.marketplace, package_id: b.packageId, shop_id: b.shopId, konfirmasi: b.konfirmasi!, paksa_preorder: b.tahap === 'preorder' || paksa,
        })).data
        ubah(i, { tahap: 'selesai', info: `${r.sebelum} → ${r.sesudah} · resi ${r.resi ?? 'menunggu terbit'}` })
        if (urutan === 0 && r.sebelum === r.sesudah) { berhenti = true }
      } catch (e) {
        ubah(i, { tahap: 'gagal', info: pesan(e, 'Gagal mengatur pengiriman') })
        berhenti = true
      }
    }
    setJalan(false)
    setSelesai(true)
    onSelesai()
  }

  const LABEL: Record<Baris['tahap'], string> = {
    baca: 'membaca…', siap: 'siap', ditolak: 'ditolak', preorder: 'pre-order', jalan: 'mengatur…',
    selesai: 'selesai', gagal: 'gagal', dilewati: 'dilewati',
  }
  const WARNA: Record<Baris['tahap'], string> = {
    baca: 'text-ink-3', siap: 'text-ink-2', ditolak: 'text-danger', preorder: 'text-warning', jalan: 'text-accent',
    selesai: 'text-success', gagal: 'text-danger', dilewati: 'text-ink-3',
  }

  return (
    <Lapisan className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true">
      <div className="flex max-h-[85vh] w-full max-w-xl flex-col rounded-xl border border-border bg-bg-2 p-5 shadow-xl">
        <h2 className="text-base font-semibold text-ink">Atur pengiriman {paket.length} paket</h2>
        <p className="mt-1 text-xs text-danger">
          Menulis ke marketplace (TikTok/Shopee: resi diterbitkan dan kurir dijadwalkan menjemput; Lazada: dikemas lalu siap kirim), untuk setiap paket yang siap.
          Tidak bisa dibatalkan dengan mudah. Paket pertama dijalankan dulu dan dicek; proses berhenti di galat pertama.
        </p>

        <div className="mt-3 min-h-0 flex-1 space-y-1 overflow-y-auto pr-1">
          {baris.map((b) => (
            <div key={b.packageId} className="flex items-start justify-between gap-3 rounded-[8px] bg-bg-3/50 px-3 py-2 text-xs">
              <div className="min-w-0">
                <div className="truncate font-mono text-ink-2">{b.order ?? b.packageId}</div>
                {b.info && <div className="text-[11px] text-ink-3">{b.info}</div>}
              </div>
              <span className={`shrink-0 font-medium ${WARNA[b.tahap]}`}>{LABEL[b.tahap]}</span>
            </div>
          ))}
        </div>

        {baris.some((b) => b.tahap === 'preorder') && !selesai && (
          <label className="mt-3 flex items-start gap-2 text-xs text-warning">
            <input type="checkbox" checked={paksa} onChange={(e) => setPaksa(e.target.checked)} className="mt-0.5" />
            Ikutkan paket yang diduga pre-order (barang belum tentu siap)
          </label>
        )}

        <div className="mt-4 flex justify-end gap-2">
          <button onClick={onTutup} disabled={jalan} className="rounded-[10px] border border-border bg-bg-3 px-3.5 py-2 text-sm text-ink-2 disabled:opacity-40">
            {selesai ? 'Tutup' : 'Batal'}
          </button>
          {!selesai && (
            <button
              onClick={jalankan}
              disabled={!dibaca || jalan || target.length === 0}
              className="rounded-[10px] bg-ink px-3.5 py-2 text-sm font-medium text-bg disabled:opacity-40"
            >
              {jalan ? 'Mengatur…' : `Atur ${target.length} paket`}
            </button>
          )}
        </div>
      </div>
    </Lapisan>
  )
}
