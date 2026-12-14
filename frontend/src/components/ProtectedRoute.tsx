import { Navigate, useLocation } from 'react-router-dom'
import { useAuthStore } from '@/store/authStore'
import type { UserRole } from '@/store/authStore'
import type { ReactNode } from 'react'
import { aksesUser, areaRute, rumahUser } from '@/config/area'

interface Props {
  children: ReactNode
  roles?: UserRole[]
}

export default function ProtectedRoute({ children, roles }: Props) {
  const { isLoggedIn, user } = useAuthStore()
  const location = useLocation()

  if (!isLoggedIn()) {
    return <Navigate to="/login" state={{ from: location }} replace />
  }

  // Tujuan redirect = halaman yang PASTI boleh dibuka user ini (area + role);
  // selalu ke "/" bisa berputar bila user tidak punya area Bisnis.
  const rumah = rumahUser(user)

  if (roles && user && !roles.includes(user.role)) {
    return <Navigate to={rumah} replace />
  }

  const area = areaRute(location.pathname)
  if (area && !aksesUser(user).includes(area) && location.pathname !== rumah) {
    return <Navigate to={rumah} replace />
  }

  return <>{children}</>
}
