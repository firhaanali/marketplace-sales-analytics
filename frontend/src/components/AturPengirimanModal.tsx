import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'

import { aturKirim, pratinjauAturKirim, type MarketplaceResi } from '@/api'
import { useToast } from '@/components/ui'
import { LABEL_MP_PENDEK } from '@/config/marketplace'
import Lapisan from '@/components/ui/Lapisan'

function pesanGalat(e: unknown, cadangan: string) {
  return (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || cadangan
}

const NAMA = LABEL_MP_PENDEK as Record<MarketplaceResi, string>

export default function AturPengirimanModal({
  marketplace, packageId, shopId, onTutup, onSelesai,
}: { marketplace: MarketplaceResi; packageId: string; shopId?: string; onTutup: () => void; onSelesai: () => void }) {
  const toast = useToast()
  const [paksa, setPaksa] = useState(false)

  const { data, isLoading, error } = useQuery({
    queryKey: ['atur-kirim-pratinjau', marketplace, packageId],
    queryFn: () => pratinjauAturKirim(marketplace, packageId, shopId).then((r) => r.data),
    gcTime: 0,
  })

  const atur = useMutation({
    mutationFn: () => aturKirim({
      marketplace, package_id: packageId, shop_id: shopId, konfirmasi: data!.konfirmasi!, paksa_preorder: paksa,
    }),
    onSuccess: (r) => {
      toast.success(`Pengiriman diatur (${r.data.sebelum} → ${r.data.sesudah}). Resi: ${r.data.resi ?? 'menunggu terbit'}`)
      onSelesai()
    },
    onError: (e) => toast.error(pesanGalat(e, 'Gagal mengatur pengiriman.')),
  })

  const batas = data?.batas_kirim
    ? new Date(data.batas_kirim * 1000).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'Asia/Jakarta' })
    : '—'
  const butuhPaksa = !!data?.preorder_dugaan
  const bisa = !!data?.dapat_diatur && !!data.konfirmasi && (!butuhPaksa || paksa) && !atur.isPending

  return (
    <Lapisan className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true">
      <div className="w-full max-w-md rounded-xl border border-border bg-bg-2 p-5 shadow-xl">
        <h2 className="text-base font-semibold text-ink">Atur pengiriman</h2>
        <p className="mt-1 text-xs text-danger">
          Menulis ke {NAMA[marketplace]}: {marketplace === 'lazada' ? 'pesanan dikemas lalu ditandai siap kirim' : 'resi diterbitkan dan kurir dijadwalkan menjemput'}. Tidak bisa dibatalkan dengan mudah.
        </p>

        {isLoading && <div className="mt-4 text-sm text-ink-3">Membaca kondisi paket…</div>}
        {!!error && <div className="mt-4 text-sm text-danger">{pesanGalat(error, 'Paket tidak bisa dibaca.')}</div>}

        {data && (
          <div className="mt-4 space-y-1.5 text-sm text-ink-2">
            <div>Pesanan: <span className="font-mono text-xs">{data.pesanan.join(', ')}</span></div>
            <div>Kurir: {data.kurir ?? '—'}{data.opsi ? ` · ${data.opsi}` : ''}</div>
            <div>
              Metode: <span className="font-medium text-ink">{marketplace === 'lazada' ? 'Dropship (dikemas lalu siap kirim)' : 'Jemput kurir'}</span>
              {data.berat_gram ? ` · berat ${data.berat_gram} g` : ''}
            </div>
            {data.alamat_jemput && <div>Alamat jemput: {data.alamat_jemput}</div>}
            <div>Status paket: {data.status_paket}{data.sub_status ? ` / ${data.sub_status}` : ''}</div>
            <div>Batas kirim: {batas}{data.hari_ke_batas_kirim != null ? ` (${data.hari_ke_batas_kirim} hari lagi)` : ''}</div>
            {!data.dapat_diatur && (
              <div className="rounded-[8px] bg-danger-bg px-3 py-2 text-xs text-danger">{data.alasan_tolak}</div>
            )}
            {butuhPaksa && (
              <label className="mt-2 flex items-start gap-2 rounded-[8px] bg-warning-bg px-3 py-2 text-xs text-warning">
                <input type="checkbox" className="mt-0.5" checked={paksa} onChange={(e) => setPaksa(e.target.checked)} />
                Batas kirim masih jauh, tampak pre-order. Saya pastikan barangnya SUDAH siap dijemput.
              </label>
            )}
          </div>
        )}

        <div className="mt-5 flex justify-end gap-2">
          <button onClick={onTutup} className="rounded-[10px] border border-border bg-bg-3 px-3.5 py-2 text-sm text-ink-2 hover:text-ink">
            Batal
          </button>
          <button
            disabled={!bisa}
            onClick={() => atur.mutate()}
            className="rounded-[10px] bg-ink px-3.5 py-2 text-sm font-medium text-bg disabled:opacity-40"
          >
            {atur.isPending ? 'Mengatur…' : 'Atur sekarang'}
          </button>
        </div>
      </div>
    </Lapisan>
  )
}
