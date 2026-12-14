import { useEffect, useRef } from 'react'
import { useLocation } from 'react-router-dom'

import { api } from '@/api'

export function useCatatKunjungan(masuk: boolean) {
  const { pathname } = useLocation()
  const terakhir = useRef<string | null>(null)

  useEffect(() => {
    if (!masuk || pathname.startsWith('/login') || terakhir.current === pathname) return
    terakhir.current = pathname
    api.post('/auth/kunjungan', { path: pathname }).catch(() => {})
  }, [masuk, pathname])
}
