import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Check } from 'lucide-react'

import type { StokGudangResp, StokProdukResp } from '@/api'
import { fmtNum } from '@/utils/formatters'

type Langkah = 'hitung' | 'bandingkan' | 'kirim'

export default function AlurStok({ aktif }: { aktif: Langkah }) {
  const { data: gudang } = useQuery<StokGudangResp>({
    queryKey: ['stok-gudang', 'semua', '', 1], enabled: false,
  })
  const { data: sinkron } = useQuery<StokProdukResp>({
    queryKey: ['stok-produk', 'semua', '', 1], enabled: false,
  })
  const g = gudang?.ringkasan
  const s = sinkron?.ringkasan

  const langkah: { key: Langkah; no: number; judul: string; ket: string; ke: string; selesai: boolean }[] = [
    {
      key: 'hitung', no: 1, judul: 'Hitung gudang', ke: '/stok?tab=gudang',
      ket: g ? `${fmtNum(g.dihitung)} SKU dihitung · ${fmtNum(g.belum_dihitung)} belum` : 'Isi stok fisik tiap SKU',
      selesai: !!g && g.belum_dihitung === 0,
    },
    {
      key: 'bandingkan', no: 2, judul: 'Bandingkan kanal', ke: '/stok?tab=sinkron',
      ket: s ? `${fmtNum(s.selisih)} SKU beda · ${fmtNum(s.habis)} tampil habis` : 'Cari kanal yang stoknya beda',
      selesai: !!s && s.selisih === 0 && s.habis === 0,
    },
    {
      key: 'kirim', no: 3, judul: 'Kirim ke marketplace', ke: '/stok?tab=gudang',
      ket: 'Tab Kirim di Stok Gudang, hanya setelah BigSeller dimatikan', selesai: false,
    },
  ]

  return (
    <nav aria-label="Alur pembaruan stok" className="grid grid-cols-3 gap-1.5 sm:gap-2">
      {langkah.map((l) => (
        <Link
          key={l.key}
          to={l.ke}
          aria-current={l.key === aktif ? 'step' : undefined}
          className={`rounded-xl border p-2 text-xs transition-colors sm:p-3 sm:text-sm ${
            l.key === aktif ? 'border-accent bg-accent/10' : 'border-border bg-bg-2 hover:border-border-2'
          }`}
        >
          <div className="flex flex-col items-start gap-1 font-medium text-ink sm:flex-row sm:items-center sm:gap-2">
            <span className={`flex h-5 w-5 items-center justify-center rounded-full text-[11px] ${
              l.selesai ? 'bg-success-bg text-success' : 'bg-bg-3 text-ink-2'
            }`}>
              {l.selesai ? <Check size={12} /> : l.no}
            </span>
            {l.judul}
          </div>
          <div className="mt-1 hidden text-xs text-ink-3 sm:block">{l.ket}</div>
        </Link>
      ))}
    </nav>
  )
}
