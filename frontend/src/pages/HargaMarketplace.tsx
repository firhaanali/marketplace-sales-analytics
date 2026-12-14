import { lazy, Suspense } from 'react'
import { useSearchParams } from 'react-router-dom'
import Segmen from '@/components/Segmen'
import { useAuthStore } from '@/store/authStore'

const HalamanTikTok = lazy(() => import('@/pages/HargaBerlaku'))
const HalamanShopee = lazy(() => import('@/pages/HargaShopee'))
const HalamanLazada = lazy(() => import('@/pages/LazadaHarga'))

const SEMUA = [
  { key: 'tiktok', label: 'TikTok', Page: HalamanTikTok, superadmin: false },
  { key: 'shopee', label: 'Shopee', Page: HalamanShopee, superadmin: true },
  { key: 'lazada', label: 'Lazada', Page: HalamanLazada, superadmin: true },
] as const

export default function HargaMarketplace() {
  const [params, setParams] = useSearchParams()
  const superadmin = useAuthStore((s) => s.user?.role) === 'superadmin'
  const ada = SEMUA.filter((m) => superadmin || !m.superadmin)
  const aktif = ada.find((m) => m.key === params.get('mp')) ?? ada[0]
  const Page = aktif.Page

  return (
    <div className="space-y-4">
      {ada.length > 1 && (
        <Segmen
          label="Marketplace"
          nilai={aktif.key}
          pilihan={ada.map(({ key, label }) => ({ key, label }))}
          onPilih={(mp) => setParams({ tab: 'marketplace', mp }, { replace: true })}
        />
      )}
      <Suspense fallback={<div className="p-6 text-sm text-ink-3">Memuat…</div>}>
        <Page />
      </Suspense>
    </div>
  )
}
