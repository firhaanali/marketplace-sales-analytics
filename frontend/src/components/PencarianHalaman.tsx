import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Search } from 'lucide-react'
import { HALAMAN } from '@/config/halaman'
import { areaRute, aksesUser } from '@/config/area'
import { useAuthStore } from '@/store/authStore'
import type { UserRole } from '@/store/authStore'
import Lapisan from '@/components/ui/Lapisan'
import { bolehBuka } from '@/utils/izin'

const URUTAN: Record<UserRole, number> = { viewer: 0, staff: 1, superadmin: 2 }

export default function PencarianHalaman() {
  const [buka, setBuka] = useState(false)
  const [kata, setKata] = useState('')
  const [sorot, setSorot] = useState(0)
  const input = useRef<HTMLInputElement>(null)
  const navigate = useNavigate()
  const user = useAuthStore((s) => s.user)

  useEffect(() => {
    const tekan = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setBuka((b) => !b)
      } else if (e.key === 'Escape') setBuka(false)
    }
    window.addEventListener('keydown', tekan)
    return () => window.removeEventListener('keydown', tekan)
  }, [])

  useEffect(() => {
    if (buka) {
      setKata('')
      setSorot(0)
      setTimeout(() => input.current?.focus(), 0)
    }
  }, [buka])

  const boleh = useMemo(() => {
    if (!user) return []
    const area = aksesUser(user)
    return HALAMAN.filter((h) => {
      if (h.minRole && URUTAN[user.role] < URUTAN[h.minRole]) return false
      if (!bolehBuka(user, h.izin)) return false
      const a = areaRute(h.to.split('?')[0])
      return a === null || area.includes(a)
    })
  }, [user])

  const hasil = useMemo(() => {
    const q = kata.trim().toLowerCase()
    if (!q) return boleh.slice(0, 12)
    return boleh.filter((h) => `${h.label} ${h.grup} ${h.kata ?? ''}`.toLowerCase().includes(q)).slice(0, 12)
  }, [boleh, kata])

  const pergi = (to: string) => {
    setBuka(false)
    navigate(to)
  }

  return (
    <>
      <button
        type="button"
        onClick={() => setBuka(true)}
        className="flex items-center gap-2 rounded-lg border border-border px-2.5 py-1.5 text-sm text-ink-3 transition-colors hover:text-ink-2"
        aria-label="Cari halaman"
      >
        <Search size={16} />
        <span className="hidden sm:inline">Cari</span>
        <kbd className="hidden rounded border border-border px-1.5 text-xs text-ink-3 sm:inline">⌘K</kbd>
      </button>

      {buka && (
        <Lapisan
          className="fixed inset-0 z-50 flex items-start justify-center p-4 pt-[15vh]"
          onMouseDown={(e) => e.target === e.currentTarget && setBuka(false)}
          role="dialog"
          aria-modal="true"
          aria-label="Cari halaman"
        >
          <div className="w-full max-w-lg overflow-hidden rounded-xl border border-border bg-bg-2 shadow-2xl">
            <div className="flex items-center gap-2 border-b border-border px-4">
              <Search size={16} className="text-ink-3" />
              <input
                ref={input}
                value={kata}
                onChange={(e) => { setKata(e.target.value); setSorot(0) }}
                onKeyDown={(e) => {
                  if (e.key === 'ArrowDown') { e.preventDefault(); setSorot((s) => Math.min(s + 1, hasil.length - 1)) }
                  else if (e.key === 'ArrowUp') { e.preventDefault(); setSorot((s) => Math.max(s - 1, 0)) }
                  else if (e.key === 'Enter' && hasil[sorot]) pergi(hasil[sorot].to)
                }}
                placeholder="Cari"
                className="w-full bg-transparent py-3 text-base text-ink outline-none placeholder:text-ink-3"
              />
            </div>
            <ul className="max-h-80 overflow-y-auto p-2">
              {hasil.length === 0 && <li className="px-3 py-6 text-center text-sm text-ink-3">Tidak ada yang cocok</li>}
              {hasil.map((h, i) => (
                <li key={h.to}>
                  <button
                    type="button"
                    onMouseEnter={() => setSorot(i)}
                    onClick={() => pergi(h.to)}
                    className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm ${
                      i === sorot ? 'bg-bg-3 text-ink' : 'text-ink-2'
                    }`}
                  >
                    <span>{h.label}</span>
                    <span className="text-xs text-ink-3">{h.grup}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </Lapisan>
      )}
    </>
  )
}
