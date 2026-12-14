import { lazy } from 'react'
import { TrendingUp, Tag, Ticket, Store, Percent } from 'lucide-react'
import HubTabs, { type HubTab } from '@/components/HubTabs'
import SubTampilan from '@/components/SubTampilan'

const HargaJual = lazy(() => import('@/pages/HargaJual'))
const Kalkulator = lazy(() => import('@/pages/Kalkulator'))

function HargaJualGabung() {
  return <SubTampilan pilihan={[
    { key: 'jual', label: 'Harga & laba', Page: HargaJual },
    { key: 'kalkulator', label: 'Kalkulator', Page: Kalkulator },
  ]} />
}

const TABS: HubTab[] = [
  { key: 'jual', izin: 'harga_promo', label: 'Harga Jual & Laba', Icon: Tag,        Page: HargaJualGabung },
  { key: 'analisis', izin: 'harga_promo', label: 'Analisis Harga',    Icon: TrendingUp, Page: lazy(() => import('@/pages/AnalisisHarga')) },
  { key: 'marketplace', izin: 'harga_promo', label: 'Per marketplace', Icon: Store, Page: lazy(() => import('@/pages/HargaMarketplace')) },
  { key: 'voucher', izin: 'harga_promo', label: 'Rekomendasi Voucher', Icon: Ticket,   Page: lazy(() => import('@/pages/RekomendasiVoucher')) },
  { key: 'biaya', izin: 'laba', label: 'Biaya Marketplace', Icon: Percent,    Page: lazy(() => import('@/pages/BiayaMarketplace')) },
]

export default function HargaHub() {
  return (
    <HubTabs
      title="Harga"
      tabs={TABS}
      alias={{
        tiktok: { tab: 'marketplace', params: { mp: 'tiktok' } },
        shopee: { tab: 'marketplace', params: { mp: 'shopee' } },
        lazada: { tab: 'marketplace', params: { mp: 'lazada' } },
        kalkulator: { tab: 'jual', params: { lihat: 'kalkulator' } },
      }}
    />
  )
}
