import { create } from 'zustand'
import { persist } from 'zustand/middleware'

export type UserRole = 'superadmin' | 'staff' | 'viewer'

export interface AuthUser {
  id: number
  username: string
  email: string | null
  role: UserRole
  akses?: string[]
  is_active: boolean
  last_login: string | null
  created_at: string
  izin?: Record<string, string>
}

interface AuthState {
  token: string | null
  user: AuthUser | null
  setAuth: (token: string, user: AuthUser) => void
  clearAuth: () => void
  isLoggedIn: () => boolean
  isSuperAdmin: () => boolean
  isStaffOrAbove: () => boolean
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      token: null,
      user: null,

      setAuth: (token, user) => {
        try { sessionStorage.removeItem('tokocontoh_login_alert_seen') } catch {}
        set({ token, user })
      },
      clearAuth: () => set({ token: null, user: null }),

      isLoggedIn: () => !!get().token && !!get().user,
      isSuperAdmin: () => get().user?.role === 'superadmin',
      isStaffOrAbove: () => ['superadmin', 'staff'].includes(get().user?.role ?? ''),
    }),
    { name: 'auth' },
  ),
)

if (typeof window !== 'undefined') {
  window.addEventListener('storage', (e) => {
    if (e.key === 'auth') {
      useAuthStore.persist.rehydrate()
    }
  })
}
