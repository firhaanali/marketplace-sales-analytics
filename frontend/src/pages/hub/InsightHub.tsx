import { lazy } from 'react'
import { BarChart2, Target, Wrench } from 'lucide-react'
import HubTabs, { type HubTab } from '@/components/HubTabs'
import SubTampilan from '@/components/SubTampilan'

const Peluang = lazy(() => import('@/pages/PeluangPenjualan'))
const PerMarketplace = lazy(() => import('@/pages/Rekomendasi'))
const HasilAksi = lazy(() => import('@/pages/HasilAksi'))
const Agenda = lazy(() => import('@/pages/AgendaHarian'))

function PeluangGabung() {
  return <SubTampilan pilihan={[
    { key: 'peluang', label: 'Peluang', Page: Peluang },
    { key: 'agenda', label: 'Agenda', Page: Agenda },
    { key: 'marketplace', label: 'Per marketplace', Page: PerMarketplace },
    { key: 'hasil', label: 'Hasil aksi', Page: HasilAksi },
  ]} />
}

const TABS: HubTab[] = [
  { key: 'analisis', izin: 'laba', label: 'Analisis Bisnis',   Icon: BarChart2, Page: lazy(() => import('@/pages/AnalisisBisnis')) },
  { key: 'peluang', izin: 'insight', label: 'Peluang Penjualan', Icon: Target,    Page: PeluangGabung },
  { key: 'optimasi', izin: 'insight', label: 'Optimasi Listing',  Icon: Wrench,    Page: lazy(() => import('@/pages/OptimasiListing')) },
]

export default function InsightHub() {
  return <HubTabs title="Insight" tabs={TABS}
    alias={{ marketplace: { tab: 'peluang', params: { lihat: 'marketplace' } } }} />
}
