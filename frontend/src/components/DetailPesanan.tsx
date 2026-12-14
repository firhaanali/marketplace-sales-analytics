import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ImageOff } from 'lucide-react'
import { getDetailPesanan, getRincianUangPesanan, urlFotoSku } from '@/api'
import { aksesUser } from '@/config/area'
import { useAuthStore } from '@/store/authStore'
import { fmtNum, fmtRp } from '@/utils/formatters'

export function FotoSku({ id, ukuran = 44 }: { id?: number | null; ukuran?: number }) {
  const [gagal, setGagal] = useState(false)
  const gaya = { width: ukuran, height: ukuran }
  if (!id || gagal) {
    return (
      <div style={gaya} className="flex shrink-0 items-center justify-center rounded-lg bg-bg-3 text-ink-3">
        <ImageOff size={Math.round(ukuran / 3)} />
      </div>
    )
  }
  return (
    <img
      src={urlFotoSku(id)}
      alt=""
      loading="lazy"
      style={gaya}
      onError={() => setGagal(true)}
      className="shrink-0 rounded-lg border border-border object-cover"
    />
  )
}

function RincianUang({ orderId }: { orderId: string }) {
  const [buka, setBuka] = useState(false)
  const { data, isLoading, isError } = useQuery({
    queryKey: ['rincian-uang', orderId],
    queryFn: () => getRincianUangPesanan(orderId),
    enabled: buka,
    staleTime: 10 * 60_000,
  })
  if (!buka) {
    return (
      <button type="button" onClick={() => setBuka(true)} className="text-[11px] font-medium text-accent hover:underline">
        Rincian uang
      </button>
    )
  }
  if (isLoading) return <div className="text-ink-3">Memuat rincian…</div>
  if (isError || !data) return <div className="text-danger">Gagal memuat rincian.</div>
  if (!data.cair) {
    return (
      <div className="text-ink-3">
        Belum cair{data.diskon_platform > 0 && <> · diskon dari TikTok {fmtRp(data.diskon_platform)} diganti saat cair</>}
      </div>
    )
  }
  return (
    <div className="space-y-0.5">
      {data.rincian.map((b, n) => (
        <div
          key={n}
          className={`flex items-baseline justify-between gap-3 ${b.jenis === 'subtotal' || b.jenis === 'total' ? 'border-t border-border pt-1 font-medium text-ink' : 'text-ink-2'}`}
        >
          <span className="min-w-0">
            {b.label}
            {b.keterangan && <span className="ml-1 text-[11px] text-ink-3">· {b.keterangan}</span>}
          </span>
          <span className={`shrink-0 tabular-nums ${b.nilai < 0 ? 'text-danger' : ''}`}>{fmtRp(b.nilai)}</span>
        </div>
      ))}
      {data.diskon_platform > 0 && (
        <div className="text-[11px] text-ink-3">Termasuk diskon dari TikTok {fmtRp(data.diskon_platform)} (ditanggung TikTok)</div>
      )}
      {data.hpp != null && (
        <>
          <div className="flex justify-between text-ink-2"><span>HPP</span><span className="tabular-nums text-danger">{fmtRp(-data.hpp)}</span></div>
          <div className="flex justify-between border-t border-border pt-1 font-medium">
            <span>Laba</span>
            <span className={`tabular-nums ${(data.laba ?? 0) < 0 ? 'text-danger' : 'text-success'}`}>{fmtRp(data.laba ?? 0)}</span>
          </div>
        </>
      )}
    </div>
  )
}

export default function DetailPesanan({ marketplace, orderId }: { marketplace: string; orderId: string }) {
  const user = useAuthStore((s) => s.user)
  const bisnis = aksesUser(user).includes('bisnis')
  const { data, isLoading, isError } = useQuery({
    queryKey: ['pesanan-detail', marketplace, orderId],
    queryFn: () => getDetailPesanan(marketplace, orderId),
    staleTime: 5 * 60_000,
  })
  if (isLoading) return <div className="py-2 text-xs text-ink-3">Memuat…</div>
  if (isError || !data) return <div className="py-2 text-xs text-danger">Gagal memuat detail.</div>
  return (
    <div className="space-y-3 text-xs">
      <div className="space-y-2">
        {data.items.map((it, n) => (
          <div key={`${it.sku}-${n}`} className="flex items-center gap-2.5">
            <FotoSku id={it.foto} ukuran={48} />
            <div className="min-w-0 flex-1">
              <div className="truncate text-ink-2" title={it.produk ?? ''}>{it.produk ?? it.sku}</div>
              <div className="truncate text-[11px] text-ink-3">
                <span className="font-mono">{it.sku}</span>{it.variasi ? ` · ${it.variasi}` : ''}
              </div>
            </div>
            <div className="shrink-0 text-right tabular-nums text-ink-2">
              {fmtNum(it.qty)} × <span className="text-ink">{fmtRp(it.net_sales)}</span>
            </div>
          </div>
        ))}
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 border-t border-border pt-2">
        <dt className="text-ink-3">Penerima</dt><dd className="text-ink-2">{data.penerima ?? '—'}</dd>
        <dt className="text-ink-3">Telepon</dt><dd className="font-mono text-ink-2">{data.telepon ?? '—'}</dd>
        <dt className="text-ink-3">Kota</dt><dd className="text-ink-2">{data.kota ?? '—'}</dd>
        <dt className="text-ink-3">Pembayaran</dt><dd className="text-ink-2">{data.pembayaran ?? '—'}</dd>
        <dt className="text-ink-3">Resi</dt>
        <dd className="text-ink-2"><span className="font-mono">{data.resi ?? '—'}</span>{data.kurir ? ` · ${data.kurir}` : ''}</dd>
      </dl>
      {bisnis && marketplace === 'tiktok' && (
        <div className="border-t border-border pt-2"><RincianUang orderId={orderId} /></div>
      )}
    </div>
  )
}
