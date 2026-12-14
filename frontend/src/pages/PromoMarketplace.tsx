import { lazy, Suspense } from 'react'
import { useSearchParams } from 'react-router-dom'
import Segmen from '@/components/Segmen'

const Flash = lazy(() => import('@/pages/FlashSaleShopee'))
const Bundle = lazy(() => import('@/pages/BundleShopee'))
const Voucher = lazy(() => import('@/pages/VoucherShopee'))
const AlatLazada = lazy(() => import('@/pages/AlatLazada'))
const AkhiriPromoLazada = lazy(() => import('@/components/AkhiriPromoLazada'))

const MARKETPLACE = [
  { key: 'shopee', label: 'Shopee' },
  { key: 'lazada', label: 'Lazada' },
] as const
const JENIS_SHOPEE = [
  { key: 'flash', label: 'Flash sale', Page: Flash },
  { key: 'bundle', label: 'Bundle', Page: Bundle },
  { key: 'voucher', label: 'Voucher', Page: Voucher },
] as const

export default function PromoMarketplace() {
  const [params, setParams] = useSearchParams()
  const mp = params.get('mp') === 'lazada' ? 'lazada' : 'shopee'
  const jenis = JENIS_SHOPEE.find((j) => j.key === params.get('jenis')) ?? JENIS_SHOPEE[0]
  const ubah = (baru: Record<string, string>) => setParams({ tab: 'marketplace', mp, ...baru }, { replace: true })
  const Page = mp === 'shopee' ? jenis.Page : AlatLazada

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Segmen label="Marketplace" nilai={mp} pilihan={[...MARKETPLACE]} onPilih={(k) => setParams({ tab: 'marketplace', mp: k }, { replace: true })} />
        {mp === 'shopee' && (
          <Segmen label="Jenis promo" nilai={jenis.key} pilihan={JENIS_SHOPEE.map(({ key, label }) => ({ key, label }))} onPilih={(k) => ubah({ jenis: k })} />
        )}
      </div>
      <Suspense fallback={<div className="p-6 text-sm text-ink-3">Memuat…</div>}>
        <Page />
        {mp === 'lazada' && <AkhiriPromoLazada />}
      </Suspense>
    </div>
  )
}
