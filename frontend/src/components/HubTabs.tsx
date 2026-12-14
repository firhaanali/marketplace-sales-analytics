import { Suspense, useEffect, type ComponentType, type LazyExoticComponent } from 'react'
import { useTabAktifTerlihat } from '@/hooks/useTabAktifTerlihat'
import { useSearchParams } from 'react-router-dom'
import type { LucideIcon } from 'lucide-react'
import { useAuthStore } from '@/store/authStore'
import type { UserRole } from '@/store/authStore'
import { bolehBuka, type KodeIzin } from '@/utils/izin'

export type HubTab = {
  key: string
  label: string
  Icon: LucideIcon
  Page: LazyExoticComponent<ComponentType> | ComponentType
  minRole?: UserRole
  izin?: KodeIzin   // tab hidden when the user's switches close this feature group
  hidden?: boolean
}

const URUTAN: Record<UserRole, number> = { viewer: 0, staff: 1, superadmin: 2 }

export default function HubTabs({ title, tabs, alias }: {
  title: string; tabs: HubTab[]
  alias?: Record<string, { tab: string; params?: Record<string, string> }>
}) {
  const [params, setParams] = useSearchParams()
  const user = useAuthStore((s) => s.user)
  const role = user?.role
  const tampil = tabs.filter(
    (t) => !t.hidden && (!t.minRole || (role && URUTAN[role] >= URUTAN[t.minRole])) && bolehBuka(user, t.izin),
  )
  const diminta = params.get('tab')
  const lama = diminta ? alias?.[diminta] : undefined
  useEffect(() => {
    if (lama) setParams({ tab: lama.tab, ...(lama.params ?? {}) }, { replace: true })
  }, [lama, setParams])
  const aktif = tampil.find((t) => t.key === (lama?.tab ?? diminta)) ?? tampil[0]
  const barRef = useTabAktifTerlihat(aktif?.key)

  if (!aktif) return <p className="px-4 py-16 text-center text-sm text-ink-3">Akun ini tidak diizinkan membuka halaman ini. Hubungi superadmin.</p>
  const pilih = (k: string) => setParams(k === tampil[0].key ? {} : { tab: k }, { replace: true })
  const Page = aktif.Page

  return (
    <div className="w-full space-y-5 px-4 py-6 sm:px-6 lg:px-8">
      <div>
        <h1 className="font-display text-3xl text-ink">{title}</h1>
      </div>

      <div ref={barRef} className="tabbar relative border-b border-ink-3/10" role="tablist">
        {tampil.map(({ key, label, Icon }) => (
          <button
            key={key}
            role="tab"
            aria-selected={aktif.key === key}
            onClick={() => pilih(key)}
            className={`-mb-px flex shrink-0 items-center gap-1.5 whitespace-nowrap border-b-2 px-4 py-2 text-sm font-medium transition-colors ${
              aktif.key === key
                ? 'border-accent text-accent'
                : 'border-transparent text-ink-3 hover:text-ink-2'
            }`}
          >
            <Icon size={16} /> {label}
          </button>
        ))}
      </div>

      <div className="embed" key={aktif.key}>
        <Suspense fallback={<div className="p-6 text-sm text-ink-3">Memuat…</div>}>
          <Page />
        </Suspense>
      </div>
    </div>
  )
}
