import { useEffect } from 'react'
import { useLocation } from 'react-router-dom'

import { aksesUser, areaRute, type Area } from '@/config/area'
import { useAuthStore } from '@/store/authStore'
import { useSettingsStore } from '@/store/settingsStore'

export function useAreaAktif() {
  const user = useAuthStore((s) => s.user)
  const areaPilihan = useSettingsStore((s) => s.areaPilihan)
  const setAreaPilihan = useSettingsStore((s) => s.setAreaPilihan)
  const { pathname } = useLocation()

  const akses = aksesUser(user)
  const halaman = areaRute(pathname)
  const areaAktif: Area = halaman && akses.includes(halaman)
    ? halaman
    : akses.includes(areaPilihan) ? areaPilihan : (akses[0] ?? 'bisnis')

  useEffect(() => {
    if (areaAktif !== areaPilihan) setAreaPilihan(areaAktif)
  }, [areaAktif, areaPilihan, setAreaPilihan])

  return { akses, areaAktif, setAreaPilihan }
}
