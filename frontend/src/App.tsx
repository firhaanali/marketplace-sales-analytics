import { lazy, Suspense, useState, useEffect } from 'react'
import { Routes, Route, Navigate } from 'react-router-dom'
import { useCatatKunjungan } from '@/hooks/useCatatKunjungan'
import { useSegarkanAkun } from '@/hooks/useSegarkanAkun'
import { SkeletonHalaman } from '@/components/ui'
import Dashboard from '@/pages/Dashboard'
const Affiliate = lazy(() => import('@/pages/Affiliate'))
const IklanHub = lazy(() => import('@/pages/hub/IklanHub'))
const Upload = lazy(() => import('@/pages/Upload'))
const StokMati = lazy(() => import('@/pages/StokMati'))
const MasterData = lazy(() => import('@/pages/MasterData'))
const KoneksiHub = lazy(() => import('@/pages/hub/KoneksiHub'))
import Login from '@/pages/Login'
const Users = lazy(() => import('@/pages/Users'))
const StokRestock = lazy(() => import('@/pages/StokRestock'))
const HargaHub = lazy(() => import('@/pages/hub/HargaHub'))
const PromosiHub = lazy(() => import('@/pages/hub/PromosiHub'))
const InsightHub = lazy(() => import('@/pages/hub/InsightHub'))
const KeuanganHub = lazy(() => import('@/pages/hub/KeuanganHub'))
const PesananHub = lazy(() => import('@/pages/hub/PesananHub'))
import Sidebar from '@/components/Sidebar'
import BottomNav from '@/components/BottomNav'
import AsistenMelayang from '@/components/AsistenMelayang'
import PromoNotifBell from '@/components/PromoNotifBell'
import NotifPesanan from '@/components/NotifPesanan'
import SyncFreshnessBadge from '@/components/SyncFreshnessBadge'
import PencarianHalaman from '@/components/PencarianHalaman'
import { Menu } from 'lucide-react'
import LoginAlertModal from '@/components/LoginAlertModal'
import ProtectedRoute from '@/components/ProtectedRoute'
import { aksesUser } from '@/config/area'
import { useSettingsStore, resolveTheme } from '@/store/settingsStore'
import { useAuthStore } from '@/store/authStore'
import { NAMA_TOKO } from '@/config/merek'

const STORAGE_KEY = 'sidebar_collapsed'

export default function App() {
  const [collapsed, setCollapsed] = useState<boolean>(() => {
    try { return localStorage.getItem(STORAGE_KEY) === 'true' } catch { return false }
  })
  const [mobileOpen, setMobileOpen] = useState(false)

  const toggle = () => {
    setCollapsed(prev => {
      const next = !prev
      try { localStorage.setItem(STORAGE_KEY, String(next)) } catch {}
      return next
    })
  }

  useEffect(() => {
    document.documentElement.style.setProperty(
      '--sidebar-width',
      collapsed ? '72px' : '240px',
    )
  }, [collapsed])

  const theme = useSettingsStore(s => s.theme)

  useEffect(() => {
    const apply = () => {
      const resolved = resolveTheme(theme)
      document.documentElement.classList.toggle('dark', resolved === 'dark')
      // Warna bilah status HP (PWA) ikut tema aplikasi, bukan hanya tema OS.
      // Sama dengan --bg di index.css.
      document.querySelectorAll('meta[name="theme-color"]').forEach(m =>
        m.setAttribute('content', resolved === 'dark' ? '#1c1917' : '#f7f5f2'))
    }
    apply()
    if (theme === 'auto' && window.matchMedia) {
      const mq = window.matchMedia('(prefers-color-scheme: dark)')
      mq.addEventListener('change', apply)
      return () => mq.removeEventListener('change', apply)
    }
  }, [theme])

  const { isLoggedIn, user } = useAuthStore()
  useCatatKunjungan(isLoggedIn())
  useSegarkanAkun(isLoggedIn())
  // Pengingat promo urusan area Bisnis — tidak ditampilkan ke user Omnichannel saja.
  const aksesBisnis = aksesUser(user).includes('bisnis')

  if (!isLoggedIn()) {
    return (
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    )
  }

  return (
    <div className="flex min-h-screen bg-bg text-ink">
      {aksesBisnis && <LoginAlertModal />}

      <Sidebar
        collapsed={collapsed}
        onToggle={toggle}
        mobileOpen={mobileOpen}
        onMobileClose={() => setMobileOpen(false)}
      />

      {/* min-w-0: item flex defaultnya min-width:auto = selebar kontennya,
          sehingga satu tabel lebar (overflow-x-auto) mendorong SELURUH halaman
          melebar di HP alih-alih menggulir di dalam kotaknya sendiri. */}
      <main
        className="flex-1 min-w-0 min-h-screen pb-[calc(4rem+env(safe-area-inset-bottom))] md:pb-0 transition-all duration-200 ease-in-out md:!ml-[var(--sidebar-width)]"
      >
        <div className="sticky top-0 z-30 flex items-center gap-3 px-3 sm:px-5 py-2 bg-bg/80 backdrop-blur-sm border-b border-border/50">
          <div className="flex items-center gap-2 md:hidden">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="p-1.5 rounded-lg text-ink-2 hover:text-ink hover:bg-bg-3 transition-colors"
              aria-label="Buka menu"
            >
              <Menu size={20} />
            </button>
            <img src="/logo-mark.png" alt="" className="h-6 w-auto" />
            <span className="font-display text-sm text-ink">{NAMA_TOKO}</span>
          </div>

          <div className="ml-auto flex items-center gap-3">
            <PencarianHalaman />
            <SyncFreshnessBadge />
            {user && user.role !== 'viewer' && <NotifPesanan />}
            {aksesBisnis && <PromoNotifBell />}
          </div>
        </div>

        <Suspense fallback={<SkeletonHalaman />}>
        <Routes>
          <Route path="/" element={<ProtectedRoute><Dashboard /></ProtectedRoute>} />
          <Route path="/affiliate" element={<ProtectedRoute roles={['superadmin']}><Affiliate /></ProtectedRoute>} />
          <Route path="/iklan" element={<ProtectedRoute><IklanHub /></ProtectedRoute>} />
          <Route path="/alat-lazada" element={<Navigate to="/promosi?tab=marketplace&mp=lazada" replace />} />
          <Route path="/stok-mati" element={<ProtectedRoute><StokMati /></ProtectedRoute>} />
          <Route path="/asisten" element={<Navigate to="/" replace />} />
          <Route path="/stok" element={<ProtectedRoute><StokRestock /></ProtectedRoute>} />
          <Route path="/harga" element={<ProtectedRoute><HargaHub /></ProtectedRoute>} />
          <Route path="/promosi" element={<ProtectedRoute><PromosiHub /></ProtectedRoute>} />
          <Route path="/insight" element={<ProtectedRoute><InsightHub /></ProtectedRoute>} />
          <Route path="/keuangan" element={<ProtectedRoute><KeuanganHub /></ProtectedRoute>} />
          <Route path="/pesanan" element={<ProtectedRoute><PesananHub /></ProtectedRoute>} />

          <Route path="/restock" element={<Navigate to="/stok" replace />} />
          <Route path="/stok-gudang" element={<Navigate to="/stok?tab=gudang" replace />} />
          <Route path="/sinkron-stok" element={<Navigate to="/stok?tab=sinkron" replace />} />
          <Route path="/alias-sku" element={<Navigate to="/stok?tab=alias" replace />} />
          <Route path="/cetak-resi" element={<Navigate to="/pesanan" replace />} />
          <Route path="/analisis-harga" element={<Navigate to="/harga?tab=analisis" replace />} />
          <Route path="/harga-jual" element={<Navigate to="/harga" replace />} />
          <Route path="/harga-berlaku" element={<Navigate to="/harga?tab=marketplace&mp=tiktok" replace />} />
          <Route path="/harga-shopee" element={<Navigate to="/harga?tab=marketplace&mp=shopee" replace />} />
          <Route path="/harga-lazada" element={<Navigate to="/harga?tab=marketplace&mp=lazada" replace />} />
          <Route path="/rekomendasi-voucher" element={<Navigate to="/harga?tab=voucher" replace />} />
          <Route path="/kalkulator" element={<Navigate to="/harga?tab=kalkulator" replace />} />
          <Route path="/promo" element={<Navigate to="/promosi" replace />} />
          <Route path="/campaign-builder" element={<Navigate to="/promosi?tab=builder" replace />} />
          <Route path="/hasil-promo" element={<Navigate to="/promosi" replace />} />
          <Route path="/flash-shopee" element={<Navigate to="/promosi?tab=marketplace&mp=shopee&jenis=flash" replace />} />
          <Route path="/bundle-shopee" element={<Navigate to="/promosi?tab=marketplace&mp=shopee&jenis=bundle" replace />} />
          <Route path="/voucher-shopee" element={<Navigate to="/promosi?tab=marketplace&mp=shopee&jenis=voucher" replace />} />
          <Route path="/kalender-iklan" element={<Navigate to="/iklan?tab=kalender" replace />} />
          <Route path="/broadcast" element={<Navigate to="/promosi?tab=broadcast" replace />} />
          <Route path="/analysis" element={<Navigate to="/insight" replace />} />
          <Route path="/peluang" element={<Navigate to="/insight?tab=peluang" replace />} />
          <Route path="/rekomendasi" element={<Navigate to="/insight?tab=marketplace" replace />} />
          <Route path="/aksi-usulan" element={<Navigate to="/insight" replace />} />
          <Route path="/laporan-keuangan" element={<Navigate to="/keuangan" replace />} />
          <Route path="/arus-kas" element={<Navigate to="/keuangan?tab=aruskas" replace />} />
          <Route path="/pengeluaran" element={<Navigate to="/keuangan?tab=pengeluaran" replace />} />
          <Route path="/penjualan" element={<Navigate to="/pesanan?tab=penjualan" replace />} />
          <Route path="/retur-bukti" element={<Navigate to="/pesanan?tab=retur" replace />} />
          <Route path="/cod-risk" element={<Navigate to="/pesanan?tab=cod" replace />} />
          <Route path="/fake-order" element={<Navigate to="/pesanan?tab=fake" replace />} />

          <Route
            path="/upload"
            element={
              <ProtectedRoute roles={['superadmin', 'staff']}>
                <Upload />
              </ProtectedRoute>
            }
          />
          <Route
            path="/master"
            element={
              <ProtectedRoute roles={['superadmin', 'staff']}>
                <MasterData />
              </ProtectedRoute>
            }
          />
          <Route
            path="/connections"
            element={
              <ProtectedRoute>
                <KoneksiHub />
              </ProtectedRoute>
            }
          />

          
          <Route path="/kemampuan-api" element={<Navigate to="/connections?tab=kemampuan" replace />} />

          <Route
            path="/users"
            element={
              <ProtectedRoute roles={['superadmin']}>
                <Users />
              </ProtectedRoute>
            }
          />

          <Route path="/login" element={<Navigate to="/" replace />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
        </Suspense>
      </main>

      <BottomNav onMenu={() => setMobileOpen(true)} />
      <AsistenMelayang />
    </div>
  )
}
