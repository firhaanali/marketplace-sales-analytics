import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getReturBukti, tandaiReturFraud } from '@/api'
import { useAuthStore } from '@/store/authStore'
import { fmtRp } from '@/utils/formatters'
import AksiRetur from '@/components/AksiRetur'

const SELLER_CENTER: Record<string, string> = {
  tiktok: 'https://seller-id.tokopedia.com/',
  shopee: 'https://seller.shopee.co.id/',
}

export default function PengajuanRetur({ marketplace, orderId }: { marketplace: string; orderId: string }) {
  const qc = useQueryClient()
  const bisaTandai = useAuthStore((st) => st.isStaffOrAbove())
  const superadmin = useAuthStore((st) => st.isSuperAdmin())
  const { data } = useQuery({
    queryKey: ['retur-bukti-pesanan', marketplace, orderId],
    queryFn: () => getReturBukti({ order_id: orderId }).then((r) => r.data.retur?.filter((x) => x.marketplace === marketplace) ?? []),
  })
  const tandai = useMutation({
    mutationFn: ({ sn, fraud }: { sn: string; fraud: boolean }) => tandaiReturFraud(marketplace, sn, fraud),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['retur-bukti-pesanan', marketplace, orderId] }),
  })
  if (!data || data.length === 0) return null

  return (
    <div className="mt-3 space-y-3">
      {data.map((r) => (
        <div key={r.return_sn} className="space-y-2 rounded-[10px] border border-border bg-bg-2 p-3 text-sm text-ink">
          <div className="font-medium">Pengajuan retur pembeli</div>
          <div><span className="text-ink-3">Alasan: </span>{r.alasan_label ?? r.alasan_kode ?? 'tidak disebut'}</div>
          {r.alasan_tulisan && <div className="text-ink-2">"{r.alasan_tulisan}"</div>}
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-2">
            <span>Refund {fmtRp(r.refund_amount)}</span>
            {r.sisa_hari_sanggah != null && (
              <span className={r.sisa_hari_sanggah <= 1 ? 'font-medium text-danger' : ''}>
                {r.sisa_hari_sanggah >= 0 ? `Sisa ${r.sisa_hari_sanggah} hari untuk menyanggah` : 'Batas sanggah sudah lewat'}
              </span>
            )}
            {r.status && <span>Status {r.status}</span>}
          </div>
          {r.tanda.length > 0 && <div className="text-xs text-warning">Perlu dicek: {r.tanda.join(', ')}</div>}
          {(r.foto_pembeli.length > 0 || r.video_pembeli.length > 0) && (
            <div className="flex flex-wrap gap-2">
              {r.foto_pembeli.slice(0, 6).map((u, i) => (
                <a key={i} href={u} target="_blank" rel="noreferrer noopener">
                  <img src={u} alt="Bukti pembeli" className="h-16 w-16 rounded-[8px] object-cover" />
                </a>
              ))}
              {r.video_pembeli.slice(0, 2).map((u, i) => (
                <a key={`v${i}`} href={u} target="_blank" rel="noreferrer noopener"
                  className="flex h-16 w-16 items-center justify-center rounded-[8px] bg-bg-3 text-xs text-ink-2">Video</a>
              ))}
            </div>
          )}
          <div className="flex flex-wrap items-center gap-3 pt-1">
            {bisaTandai && (
              <button onClick={() => tandai.mutate({ sn: r.return_sn, fraud: !r.fraud })} disabled={tandai.isPending}
                className={`rounded-[10px] px-3 py-2 text-xs font-medium disabled:opacity-40 ${r.fraud ? 'bg-danger-bg text-danger' : 'border border-border text-ink-2'}`}>
                {r.fraud ? 'Ditandai fraud (batalkan)' : 'Tandai fraud'}
              </button>
            )}
            {SELLER_CENTER[marketplace] && (
              <a href={SELLER_CENTER[marketplace]} target="_blank" rel="noreferrer noopener"
                className="text-xs text-accent underline underline-offset-2">
                Buka Seller Center untuk setujui atau sanggah
              </a>
            )}
          </div>
          {tandai.isError && <div className="text-xs text-danger">Gagal menyimpan tanda.</div>}
          {superadmin && <AksiRetur marketplace={marketplace} returnSn={r.return_sn} refund={r.refund_amount} orderId={orderId} />}
        </div>
      ))}
    </div>
  )
}
