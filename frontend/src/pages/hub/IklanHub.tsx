import { lazy } from 'react'
import { Target, CalendarDays } from 'lucide-react'
import HubTabs, { type HubTab } from '@/components/HubTabs'

const TABS: HubTab[] = [
  { key: 'iklan',    label: 'Iklan',          Icon: Target,       Page: lazy(() => import('@/pages/Iklan')), minRole: 'superadmin' },
  { key: 'kalender', label: 'Kalender Iklan', Icon: CalendarDays, Page: lazy(() => import('@/pages/KalenderIklan')) },
]

export default function IklanHub() {
  return <HubTabs title="Iklan" tabs={TABS} />
}
