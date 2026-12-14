import type { AuthUser } from '@/store/authStore'

/** Feature groups of backend services/izin.py (GRUP). */
export type KodeIzin =
  | 'pesanan' | 'stok' | 'keuangan' | 'laba' | 'harga_promo' | 'iklan'
  | 'insight' | 'affiliate' | 'master' | 'sistem' | 'marketplace'

/**
 * Hides menus a user's switches closed. The backend enforces the switches; this only spares the user pages that
 * would answer 403. A list means the page mixes groups and stays while any of them is open.
 */
export function bolehBuka(user: Pick<AuthUser, 'role' | 'izin'> | null | undefined, izin?: KodeIzin | KodeIzin[]) {
  if (!izin || !user || user.role === 'superadmin') return true
  return (Array.isArray(izin) ? izin : [izin]).some((k) => user.izin?.[k] !== 'tidak')
}
