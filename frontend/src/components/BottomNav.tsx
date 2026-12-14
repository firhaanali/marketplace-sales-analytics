import { Link, useLocation } from 'react-router-dom'
import {
  BarChart2, ClipboardList, FileText, LayoutDashboard, Menu, Package,
  ScanLine, Tag, type LucideIcon,
} from 'lucide-react'

import type { Area } from '@/config/area'
import { useAreaAktif } from '@/hooks/useAreaAktif'
import { useAuthStore } from '@/store/authStore'
import { bolehBuka, type KodeIzin } from '@/utils/izin'

type Item = { to: string; Icon: LucideIcon; label: string; staff?: boolean; izin?: KodeIzin | KodeIzin[] }

// Empat halaman yang paling sering dibuka dari HP per area; sisanya lewat
// tombol Menu (sidebar lengkap). Lebih dari 5 tombol tidak muat untuk jempol.
const ITEM: Record<Area, Item[]> = {
  operasional: [
    { to: '/pesanan',      Icon: ClipboardList, label: 'Pesanan', izin: 'pesanan' },
    { to: '/pesanan?tab=scan', Icon: ScanLine,    label: 'Scan', staff: true, izin: 'pesanan' },
    { to: '/stok',         Icon: Package,       label: 'Stok', izin: 'stok' },
  ],
  bisnis: [
    { to: '/',                 Icon: LayoutDashboard, label: 'Dashboard' },
    { to: '/keuangan',         Icon: FileText,        label: 'Keuangan', izin: 'keuangan' },
    { to: '/insight',          Icon: BarChart2,       label: 'Insight', izin: ['insight', 'laba'] },
    { to: '/harga',            Icon: Tag,             label: 'Harga', izin: ['harga_promo', 'laba'] },
  ],
}

export default function BottomNav({ onMenu }: { onMenu: () => void }) {
  const { areaAktif } = useAreaAktif()
  const user = useAuthStore((s) => s.user)
  const role = user?.role
  const lokasi = useLocation()
  // Item boleh membawa ?tab=…; aktif bila alamat+tab sama, dan item tanpa tab aktif hanya bila tab-nya kosong.
  const aktifDi = (to: string) => {
    const [path, query] = to.split('?')
    if (lokasi.pathname !== path && !(path !== '/' && lokasi.pathname.startsWith(path + '/'))) return false
    const tab = new URLSearchParams(lokasi.search).get('tab')
    return query ? tab === new URLSearchParams(query).get('tab') : !ITEM[areaAktif].some((i) => i.to.startsWith(path + '?') && new URLSearchParams(i.to.split('?')[1]).get('tab') === tab)
  }
  const items = ITEM[areaAktif]
    .filter((i) => !i.staff || role === 'staff' || role === 'superadmin')
    .filter((i) => bolehBuka(user, i.izin))
    .slice(0, 4)

  return (
    <nav
      className="fixed inset-x-0 bottom-0 z-30 border-t border-border bg-bg-2/95 backdrop-blur md:hidden"
      style={{ paddingBottom: 'env(safe-area-inset-bottom)' }}
      aria-label="Menu utama"
    >
      <div className="grid h-16 grid-cols-5">
        {items.map(({ to, Icon, label }) => {
          const isActive = aktifDi(to)
          return (
            <Link
              key={to}
              to={to}
              className={`flex flex-col items-center justify-center gap-1 text-[11px] ${
                isActive ? 'font-medium text-accent' : 'text-ink-3'
              }`}
            >
              <Icon size={20} strokeWidth={isActive ? 2.2 : 1.8} />
              {label}
            </Link>
          )
        })}
        <button
          onClick={onMenu}
          className="flex flex-col items-center justify-center gap-1 text-[11px] text-ink-3"
          style={{ gridColumnStart: 5 }}
        >
          <Menu size={20} strokeWidth={1.8} />
          Menu
        </button>
      </div>
    </nav>
  )
}
