import type { AuthUser } from '@/store/authStore'

/**
 * Area kerja — pasangan dari backend services/area_akses.py.
 * bisnis      = analitik, keuangan, harga, promosi, master data (HPP)
 * operasional = omnichannel: pesanan, stok, resi, retur, COD, fake order
 *
 * Role mengatur hak ubah; area mengatur bagian mana yang boleh dibuka.
 * Backend tetap menolak API area lain — menyembunyikan menu saja tidak cukup.
 */
export type Area = 'bisnis' | 'operasional'

export const AREA: Area[] = ['bisnis', 'operasional']

export const LABEL_AREA: Record<Area, string> = {
  bisnis: 'Bisnis',
  operasional: 'Omnichannel',
}

// Halaman Omnichannel. Halaman yang tidak tercantum di sini maupun di
// RUTE_UMUM dianggap Bisnis.
const RUTE_OPERASIONAL = [
  '/pesanan', '/penjualan', '/stok-gudang', '/sinkron-stok', '/cetak-resi', '/stok', '/restock',
  '/retur-bukti', '/cod-risk', '/fake-order', '/alias-sku',
]
// Pengaturan teknis — diatur oleh role, bukan area.
const RUTE_UMUM = ['/connections', '/users', '/login', '/kemampuan-api']

function cocok(path: string, rute: string[]) {
  return rute.some((r) => path === r || path.startsWith(r + '/'))
}

export function areaRute(path: string): Area | null {
  if (cocok(path, RUTE_UMUM)) return null
  if (cocok(path, RUTE_OPERASIONAL)) return 'operasional'
  return 'bisnis'
}

export function aksesUser(user: AuthUser | null | undefined): Area[] {
  if (!user) return []
  if (user.role === 'superadmin') return AREA
  const a = (user.akses ?? AREA).filter((x): x is Area => AREA.includes(x as Area))
  return a.length ? a : AREA
}

export function rumahUser(user: AuthUser | null | undefined): string {
  if (aksesUser(user).includes('bisnis')) return '/'
  return user && user.role !== 'viewer' ? '/pesanan' : '/stok?tab=sinkron'
}

export function rumahArea(area: Area, user: AuthUser | null | undefined): string {
  if (area === 'bisnis') return '/'
  return user && user.role !== 'viewer' ? '/pesanan' : '/stok?tab=sinkron'
}
