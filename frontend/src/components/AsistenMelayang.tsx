import { useState } from 'react'
import { useLocation } from 'react-router-dom'
import { MessageCircle, X } from 'lucide-react'
import AsistenChat from '@/components/AsistenChat'
import { useAuthStore } from '@/store/authStore'

export default function AsistenMelayang() {
  const { user } = useAuthStore()
  const { pathname } = useLocation()
  const [buka, setBuka] = useState(false)
  if (!user || !['superadmin', 'staff'].includes(user.role) || pathname === '/asisten') return null

  return (
    <>
      <div className={`fixed right-4 z-50 flex h-[min(32rem,calc(100vh-10rem))] w-[min(24rem,calc(100vw-2rem))] flex-col gap-3 rounded-2xl border border-ink/10 bg-bg-2 p-4 shadow-lg bottom-[calc(8rem+env(safe-area-inset-bottom))] md:bottom-20 ${buka ? '' : 'hidden'}`}>
        <div className="flex items-center justify-between">
          <span className="text-sm font-medium text-ink">Asisten</span>
          <button onClick={() => setBuka(false)} aria-label="Tutup" className="text-ink-3 hover:text-ink"><X size={18} /></button>
        </div>
        <div className="min-h-0 flex-1"><AsistenChat panel /></div>
      </div>
      <button onClick={() => setBuka(b => !b)} aria-label={buka ? 'Tutup asisten' : 'Buka asisten'}
        className="fixed right-4 z-50 flex h-12 w-12 items-center justify-center rounded-full bg-accent text-white shadow-lg bottom-[calc(5rem+env(safe-area-inset-bottom))] md:bottom-4">
        {buka ? <X size={22} /> : <MessageCircle size={22} />}
      </button>
    </>
  )
}
