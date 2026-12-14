import { useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getMe } from '@/api'
import { useAuthStore } from '@/store/authStore'

/**
 * The stored user is the one from login, so role, area and permission switches the superadmin changes later
 * would only reach the menus at the next login. Re-read when the app opens and when the tab regains focus.
 */
export function useSegarkanAkun(aktif: boolean) {
  const { data } = useQuery({
    queryKey: ['me'], queryFn: getMe, enabled: aktif, staleTime: 5 * 60_000, refetchOnWindowFocus: true,
  })
  useEffect(() => {
    if (!data) return
    const { user } = useAuthStore.getState()
    // setState, not setAuth: setAuth also resets the once-per-login alert
    if (user && user.id === data.id && JSON.stringify(user) !== JSON.stringify(data)) useAuthStore.setState({ user: data })
  }, [data])
}
