import { lazy } from 'react'
import { Plug, BookOpen } from 'lucide-react'
import HubTabs, { type HubTab } from '@/components/HubTabs'

const TABS: HubTab[] = [
  { key: 'koneksi',   label: 'Koneksi',       Icon: Plug,     Page: lazy(() => import('@/pages/Connections')), minRole: 'superadmin' },
  { key: 'kemampuan', label: 'Kemampuan API', Icon: BookOpen, Page: lazy(() => import('@/pages/KemampuanApi')) },
]

export default function KoneksiHub() {
  return <HubTabs title="Koneksi API" tabs={TABS} />
}
