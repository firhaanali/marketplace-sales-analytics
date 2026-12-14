import { create } from 'zustand'
import { persist } from 'zustand/middleware'

export type Theme = 'light' | 'dark' | 'auto'

interface SettingsState {
  theme: Theme
  showFakeOrderMenu: boolean
  includeFake: boolean
  areaPilihan: 'bisnis' | 'operasional'
  setAreaPilihan: (a: 'bisnis' | 'operasional') => void
  setTheme: (t: Theme) => void
  setShowFakeOrderMenu: (v: boolean) => void
  setIncludeFake: (v: boolean) => void
}

export const useSettingsStore = create<SettingsState>()(
  persist(
    (set) => ({
      theme: 'auto',
      showFakeOrderMenu: false,
      includeFake: false,
      areaPilihan: 'bisnis',
      setAreaPilihan: (areaPilihan) => set({ areaPilihan }),
      setTheme: (theme) => set({ theme }),
      setShowFakeOrderMenu: (showFakeOrderMenu) => set({ showFakeOrderMenu }),
      setIncludeFake: (includeFake) => set({ includeFake }),
    }),
    { name: 'app-settings' },
  ),
)

export function prefersDark(): boolean {
  if (typeof window === 'undefined' || !window.matchMedia) return false
  return window.matchMedia('(prefers-color-scheme: dark)').matches
}

export function resolveTheme(theme: Theme): 'light' | 'dark' {
  if (theme === 'auto') return prefersDark() ? 'dark' : 'light'
  return theme
}
