import { useState, useRef, useEffect } from 'react'
import { NavLink, useNavigate, useLocation } from 'react-router-dom'
import {
  Archive,
  ChevronDown,
  LayoutDashboard,
  Upload,
  Wallet,
  Ban,
  BarChart2,
  Database,
  Plug,
  PanelLeftClose,
  PanelLeftOpen,
  Sun,
  Moon,
  Clock,
  User,
  Users,
  LogOut,
  Eye,
  EyeOff,
  ChevronUp,
  Megaphone,
  Lightbulb,
  Package,
  Tag,
  Target,
  type LucideIcon,
  ClipboardList,
  Boxes,
} from 'lucide-react'
import { useSettingsStore, resolveTheme, type Theme } from '@/store/settingsStore'
import { useAuthStore, type UserRole } from '@/store/authStore'
import { AREA, LABEL_AREA, rumahArea, type Area } from '@/config/area'
import { useAreaAktif } from '@/hooks/useAreaAktif'
import Lapisan from '@/components/ui/Lapisan'
import { bolehBuka, type KodeIzin } from '@/utils/izin'
import { NAMA_TOKO, SUBJUDUL } from '@/config/merek'

type NavItem = {
  to: string
  Icon: LucideIcon
  label: string
  fakeOnly?: boolean
  minRole?: UserRole   // 'staff' = staff+superadmin; 'superadmin' = superadmin only
  area?: Area          // item di grup pengaturan yang tetap milik satu area (mis. Master Data berisi HPP)
  izin?: KodeIzin | KodeIzin[]   // hidden when the user's switches close these feature groups
}

// area: grup milik area kerja mana (src/config/area.ts); null = pengaturan,
// tampil di kedua area dan diatur oleh role saja.
const BASE_NAV_GROUPS: { label: string; area: Area | null; items: NavItem[] }[] = [
  {
    label: 'Utama',
    area: 'bisnis',
    items: [
      { to: '/',         Icon: LayoutDashboard, label: 'Dashboard' },
      { to: '/keuangan', Icon: Wallet,          label: 'Keuangan', izin: 'keuangan' },
      { to: '/insight',  Icon: Lightbulb,       label: 'Insight', izin: ['insight', 'laba'] },
      { to: '/stok-mati', Icon: Archive,        label: 'Stok Mati', izin: 'stok' },
      { to: '/upload',   Icon: Upload,          label: 'Upload Data',  minRole: 'staff', izin: 'master' },
    ],
  },
  {
    label: 'Penjualan',
    area: 'bisnis',
    items: [
      { to: '/harga',   Icon: Tag,       label: 'Harga', izin: ['harga_promo', 'laba'] },
      { to: '/promosi', Icon: Megaphone, label: 'Promosi', izin: ['harga_promo', 'marketplace'] },
      { to: '/affiliate', Icon: Users, label: 'Affiliate', minRole: 'superadmin', izin: 'affiliate' },
      { to: '/iklan', Icon: Target, label: 'Iklan', izin: 'iklan' },
    ],
  },
  {
    label: 'Operasional',
    area: 'operasional',
    items: [
      { to: '/pesanan', Icon: ClipboardList, label: 'Pesanan', izin: 'pesanan' },
      { to: '/stok',    Icon: Package,       label: 'Stok', izin: 'stok' },
    ],
  },
  {
    label: 'Pengaturan',
    area: null,
    items: [
      { to: '/master',      Icon: Database,   label: 'Master Data',   minRole: 'staff', area: 'bisnis', izin: 'master' },
      { to: '/connections', Icon: Plug,       label: 'Koneksi API', izin: 'sistem' },
      { to: '/users',       Icon: Users,      label: 'Manajemen Akun', minRole: 'superadmin', izin: 'sistem' },
    ],
  },
]

const ROLE_HIERARCHY: Record<UserRole, number> = {
  viewer: 0,
  staff: 1,
  superadmin: 2,
}

function hasRole(userRole: UserRole | undefined, minRole: UserRole): boolean {
  if (!userRole) return false
  return ROLE_HIERARCHY[userRole] >= ROLE_HIERARCHY[minRole]
}

type Props = {
  collapsed: boolean
  onToggle: () => void
  mobileOpen?: boolean
  onMobileClose?: () => void
}

const THEME_OPTIONS: { value: Theme; Icon: typeof Sun; label: string }[] = [
  { value: 'light', Icon: Sun,   label: 'Terang' },
  { value: 'dark',  Icon: Moon,  label: 'Gelap' },
  { value: 'auto',  Icon: Clock, label: 'Otomatis' },
]

const ROLE_BADGE: Record<UserRole, { label: string; cls: string }> = {
  superadmin: { label: 'Superadmin', cls: 'text-accent' },
  staff:      { label: 'Staff',      cls: 'text-success' },
  viewer:     { label: 'Viewer',     cls: 'text-ink-3' },
}

export default function Sidebar({ collapsed, onToggle, mobileOpen = false, onMobileClose }: Props) {
  const [profileOpen, setProfileOpen] = useState(false)
  const [konfirmasiKeluar, setKonfirmasiKeluar] = useState(false)
  const location = useLocation()
  // Grup tertutup by default kecuali memuat halaman aktif; pilihan user disimpan
  // supaya tidak menutup sendiri saat pindah halaman dalam grup yang sama.
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>({})
  const toggleGroup = (label: string) =>
    setOpenGroups(prev => ({ ...prev, [label]: !(prev[label] ?? false) }))
  const profileRef = useRef<HTMLDivElement>(null)
  const navigate = useNavigate()

  const { theme, setTheme, showFakeOrderMenu, setShowFakeOrderMenu, includeFake, setIncludeFake } = useSettingsStore()
  const { user, clearAuth } = useAuthStore()
  const resolved = resolveTheme(theme)

  const userRole = user?.role as UserRole | undefined

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (profileRef.current && !profileRef.current.contains(e.target as Node)) {
        setProfileOpen(false)
      }
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  const handleLogout = () => setKonfirmasiKeluar(true)

  useEffect(() => {
    if (!konfirmasiKeluar) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setKonfirmasiKeluar(false) }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [konfirmasiKeluar])

  const keluarSekarang = () => {
    setKonfirmasiKeluar(false)
    clearAuth()
    navigate('/login', { replace: true })
  }

  // Area kerja aktif: ikut halaman yang sedang dibuka; di halaman pengaturan
  // ikut pilihan terakhir. Pengalih hanya muncul bila user punya kedua area.
  const { akses, areaAktif, setAreaPilihan } = useAreaAktif()
  const pindahArea = (a: Area) => {
    setAreaPilihan(a)
    navigate(rumahArea(a, user))
    onMobileClose?.()
  }

  const navGroups = BASE_NAV_GROUPS
    .filter(group => group.area === null || group.area === areaAktif)
    .map(group => ({
      ...group,
      items: group.items.filter(item => {
        if (item.fakeOnly && !showFakeOrderMenu) return false
        if (item.minRole && !hasRole(userRole, item.minRole)) return false
        if (item.area && !akses.includes(item.area)) return false
        if (!bolehBuka(user, item.izin)) return false
        return true
      }),
    })).filter(g => g.items.length > 0)

  const roleBadge = userRole ? ROLE_BADGE[userRole] : null

  return (
    <>
      {mobileOpen && (
        <div
          className="fixed inset-0 bg-black/40 z-[35] md:hidden"
          onClick={onMobileClose}
          aria-label="Tutup menu"
        />
      )}

      <aside
        className={`fixed left-0 top-0 h-screen flex flex-col border-r border-border bg-bg-2 z-40 transition-[width] duration-200 ease-in-out
          ${collapsed ? 'w-[72px]' : 'w-[240px]'}
          ${mobileOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'}
        `}
      >
      <div className={`flex items-center border-b border-border shrink-0 ${collapsed ? 'justify-center px-0 py-4' : 'justify-between px-4 py-4'}`}>
        {!collapsed && (
          <div className="flex items-center gap-2.5 min-w-0">
            <img src="/logo-mark.png" alt="" className="h-8 w-auto shrink-0" />
            <div className="min-w-0">
              <div className="font-display text-base text-ink leading-tight truncate">{NAMA_TOKO}</div>
              <div className="text-[11px] text-ink-3 mt-0.5 truncate">{SUBJUDUL}</div>
            </div>
          </div>
        )}
        <button
          onClick={onToggle}
          title={collapsed ? 'Buka sidebar' : 'Sembunyikan sidebar'}
          className={`flex items-center justify-center rounded-lg text-ink-3 hover:text-ink hover:bg-bg-3 transition-colors shrink-0 ${collapsed ? 'w-9 h-9' : 'w-8 h-8'}`}
        >
          {collapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
        </button>
      </div>

      {akses.length > 1 && (
        collapsed ? (
          <button
            onClick={() => pindahArea(areaAktif === 'bisnis' ? 'operasional' : 'bisnis')}
            title={`Pindah ke ${LABEL_AREA[areaAktif === 'bisnis' ? 'operasional' : 'bisnis']}`}
            className="mx-auto mt-3 flex h-9 w-11 items-center justify-center rounded-[10px] border border-border text-ink-3 hover:bg-bg-3 hover:text-ink"
          >
            {areaAktif === 'bisnis' ? <BarChart2 size={16} /> : <Boxes size={16} />}
          </button>
        ) : (
          <div className="mx-3 mt-3 grid grid-cols-2 gap-1 rounded-[10px] bg-bg-3 p-1" role="tablist" aria-label="Area kerja">
            {AREA.map(a => (
              <button
                key={a}
                role="tab"
                aria-selected={areaAktif === a}
                onClick={() => pindahArea(a)}
                className={`flex items-center justify-center gap-1.5 rounded-[8px] px-2 py-1.5 text-xs transition-colors ${
                  areaAktif === a ? 'bg-bg-2 font-medium text-ink shadow-sm' : 'text-ink-3 hover:text-ink'
                }`}
              >
                {a === 'bisnis' ? <BarChart2 size={13} /> : <Boxes size={13} />}
                {LABEL_AREA[a]}
              </button>
            ))}
          </div>
        )
      )}

      <nav className="flex-1 overflow-y-auto py-3 space-y-1">
        {navGroups.map(group => {
          const punyaAktif = group.items.some(
            i => i.to === location.pathname || (i.to !== '/' && location.pathname.startsWith(i.to)),
          )
          // Saat sidebar diciutkan semua item tampil (ikon saja) — dropdown tak relevan
          const terbuka = collapsed || (openGroups[group.label] ?? punyaAktif)
          return (
          <div key={group.label}>
            {!collapsed && (
              <button
                type="button"
                onClick={() => toggleGroup(group.label)}
                aria-expanded={terbuka}
                className="w-full flex items-center justify-between px-4 pb-1.5 pt-3.5 rounded-[8px] hover:bg-bg-3/40 transition-colors"
              >
                <span className={`text-xs font-medium ${
                  punyaAktif ? 'text-accent' : 'text-ink-3'
                }`}>{group.label}</span>
                <ChevronDown
                  size={14}
                  className={`text-ink-3 transition-transform ${terbuka ? '' : '-rotate-90'}`}
                />
              </button>
            )}
            {collapsed && <div className="mx-3 my-1.5 border-t border-border/60" />}
            <div className={`space-y-0.5 ${collapsed ? 'px-2' : 'px-3'} ${terbuka ? '' : 'hidden'}`}>
              {group.items.map(({ to, Icon, label }) => (
                <NavLink
                  key={to}
                  to={to}
                  end={to === '/'}
                  title={collapsed ? label : undefined}
                  onClick={() => onMobileClose?.()}
                  className={({ isActive }) =>
                    `group flex items-center rounded-[10px] text-[13.5px] transition-colors ${
                      collapsed ? 'justify-center w-11 h-11 mx-auto' : 'gap-3 px-3 py-2.5'
                    } ${isActive ? 'bg-accent/10 text-accent font-medium' : 'text-ink-2 hover:text-ink hover:bg-bg-3'}`
                  }
                >
                  {({ isActive }) => (
                    <>
                      <Icon size={18} strokeWidth={isActive ? 2.2 : 1.8} className="shrink-0" />
                      {!collapsed && <span className="truncate">{label}</span>}
                    </>
                  )}
                </NavLink>
              ))}
            </div>
          </div>
          )
        })}
      </nav>

      <div className="relative border-t border-border shrink-0" ref={profileRef}>
        {profileOpen && (
          <div className={`absolute bottom-full mb-1 bg-bg-2 border border-border rounded-[12px] shadow-lg z-50 overflow-hidden ${
            collapsed ? 'left-1 w-64' : 'left-2 right-2'
          }`}>
            <div className="px-4 py-3 border-b border-border bg-bg-3">
              <div className="flex items-center gap-2.5">
                <div className="w-7 h-7 rounded-full bg-accent/15 flex items-center justify-center shrink-0">
                  <User size={13} className="text-accent" />
                </div>
                <div className="min-w-0">
                  <div className="text-xs font-semibold text-ink truncate">{user?.username ?? '—'}</div>
                  {roleBadge && (
                    <div className={`text-[11px] font-medium ${roleBadge.cls}`}>{roleBadge.label}</div>
                  )}
                </div>
              </div>
            </div>

            <div className="px-4 py-3 border-b border-border">
              <div className="text-xs text-ink-3 font-medium mb-2">Mode tampilan</div>
              <div className="grid grid-cols-3 gap-1.5">
                {THEME_OPTIONS.map(({ value, Icon, label }) => (
                  <button key={value} onClick={() => setTheme(value)}
                    className={`flex flex-col items-center gap-1 px-2 py-2 rounded-[8px] text-[11px] transition-colors ${
                      theme === value
                        ? 'bg-accent/15 text-accent border border-accent/30 font-medium'
                        : 'text-ink-2 hover:bg-bg-3 border border-transparent'
                    }`}>
                    <Icon size={14} strokeWidth={theme === value ? 2.2 : 1.8} />
                    <span>{label}</span>
                  </button>
                ))}
              </div>
              {theme === 'auto' && (
                <p className="text-[11px] text-ink-3 mt-1.5 text-center">
                  Sekarang: {resolved === 'dark' ? 'mode gelap' : 'mode terang'}
                </p>
              )}
            </div>

            {hasRole(userRole, 'staff') && (
              <div className="px-4 py-3 border-b border-border space-y-2.5">
                <div className="text-xs text-ink-3 font-medium">Pengaturan data</div>

                <button
                  onClick={() => { const next = !showFakeOrderMenu; setShowFakeOrderMenu(next); if (!next) setIncludeFake(false) }}
                  className="w-full flex items-center justify-between gap-3"
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <div className={`shrink-0 w-7 h-7 rounded-[6px] flex items-center justify-center transition-colors ${showFakeOrderMenu ? 'bg-warning/15 text-warning' : 'bg-bg-3 text-ink-3'}`}>
                      <Ban size={13} />
                    </div>
                    <div className="text-left min-w-0">
                      <div className="text-xs text-ink font-medium truncate">Tampilkan menu Fake Order</div>
                      <div className="text-[11px] text-ink-3 truncate">{showFakeOrderMenu ? 'Menu aktif di sidebar' : 'Disembunyikan'}</div>
                    </div>
                  </div>
                  <div className={`shrink-0 w-8 rounded-full transition-colors relative ${showFakeOrderMenu ? 'bg-warning/70' : 'bg-border-2'}`} style={{ height: '18px' }}>
                    <div className={`absolute top-0.5 w-3.5 h-3.5 rounded-full bg-white shadow transition-[left] ${showFakeOrderMenu ? 'left-[18px]' : 'left-0.5'}`} />
                  </div>
                </button>

                {showFakeOrderMenu && (
                  <button onClick={() => setIncludeFake(!includeFake)} className="w-full flex items-center justify-between gap-3">
                    <div className="flex items-center gap-2.5 min-w-0">
                      <div className={`shrink-0 w-7 h-7 rounded-[6px] flex items-center justify-center transition-colors ${includeFake ? 'bg-warning/15 text-warning' : 'bg-bg-3 text-ink-3'}`}>
                        {includeFake ? <Eye size={13} /> : <EyeOff size={13} />}
                      </div>
                      <div className="text-left min-w-0">
                        <div className="text-xs text-ink font-medium truncate">Sertakan data fake order</div>
                        <div className="text-[11px] text-ink-3 truncate">{includeFake ? 'Data fake masuk laporan' : 'Data fake dikecualikan'}</div>
                      </div>
                    </div>
                    <div className={`shrink-0 w-8 rounded-full transition-colors relative ${includeFake ? 'bg-warning/70' : 'bg-border-2'}`} style={{ height: '18px' }}>
                      <div className={`absolute top-0.5 w-3.5 h-3.5 rounded-full bg-white shadow transition-[left] ${includeFake ? 'left-[18px]' : 'left-0.5'}`} />
                    </div>
                  </button>
                )}
              </div>
            )}

            <div className="px-3 py-2">
              <button onClick={handleLogout}
                className="w-full flex items-center gap-2.5 px-3 py-2 rounded-[8px] text-sm text-ink-2 hover:text-danger hover:bg-danger-bg transition-colors">
                <LogOut size={14} />
                <span className="text-xs">Logout</span>
              </button>
            </div>
          </div>
        )}

        <button
          onClick={() => setProfileOpen(v => !v)}
          className={`w-full flex items-center transition-colors hover:bg-bg-3 ${
            collapsed ? 'justify-center py-3 px-0' : 'gap-2.5 px-4 py-3'
          } ${profileOpen ? 'bg-bg-3' : ''}`}
          title={collapsed ? `${user?.username} (${user?.role})` : undefined}
        >
          <div className="shrink-0 w-7 h-7 rounded-full bg-accent/15 flex items-center justify-center">
            <User size={13} className="text-accent" />
          </div>
          {!collapsed && (
            <>
              <div className="flex-1 text-left min-w-0">
                <div className="text-xs font-medium text-ink truncate">{user?.username ?? 'Guest'}</div>
                <div className={`text-[11px] truncate ${roleBadge?.cls ?? 'text-ink-3'}`}>
                  {roleBadge?.label ?? ''}
                </div>
              </div>
              <ChevronUp size={14} className={`text-ink-3 transition-transform shrink-0 ${profileOpen ? 'rotate-180' : ''}`} />
            </>
          )}
        </button>
      </div>
      </aside>

      {/* Konfirmasi keluar. `confirm()` bawaan browser tampil sebagai kotak
          sistem yang tidak mengikuti tema, posisinya menempel di atas layar,
          dan tulisannya tidak bisa diatur, di aplikasi yang seluruhnya
          bertema sendiri itu terlihat seperti galat. */}
      {konfirmasiKeluar && (
        <Lapisan
          role="presentation"
          onClick={() => setKonfirmasiKeluar(false)}
          className="fixed inset-0 z-[70] flex items-center justify-center bg-black/50 p-4"
        >
          <div
            role="dialog"
            aria-modal="true"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-sm overflow-hidden rounded-[12px] border border-border bg-bg-2 shadow-xl"
          >
            <div className="flex items-start gap-3 px-5 pt-5">
              <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-danger-bg">
                <LogOut size={16} className="text-danger" />
              </div>
              <div className="min-w-0">
                <div className="text-sm font-medium text-ink">Keluar dari aplikasi?</div>
                <p className="mt-1 text-xs leading-relaxed text-ink-3">
                  Anda akan diarahkan ke halaman masuk. Data yang sudah
                  tersimpan tidak terpengaruh.
                </p>
              </div>
            </div>
            <div className="mt-5 flex justify-end gap-2 border-t border-border px-5 py-3">
              <button
                onClick={() => setKonfirmasiKeluar(false)}
                className="rounded-[8px] px-3 py-1.5 text-xs text-ink-2 transition-colors hover:bg-bg-3 hover:text-ink"
              >
                Batal
              </button>
              <button
                autoFocus
                onClick={keluarSekarang}
                className="rounded-[8px] bg-danger px-3 py-1.5 text-xs font-medium text-white transition-opacity hover:opacity-90"
              >
                Keluar
              </button>
            </div>
          </div>
        </Lapisan>
      )}
    </>
  )
}
