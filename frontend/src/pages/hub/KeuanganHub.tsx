import { lazy } from 'react'
import { FileText, Wallet, Receipt } from 'lucide-react'
import HubTabs, { type HubTab } from '@/components/HubTabs'

const TABS: HubTab[] = [
  { key: 'laporan',     label: 'Laporan Keuangan', Icon: FileText, Page: lazy(() => import('@/pages/LaporanKeuangan')) },
  { key: 'aruskas',     label: 'Arus Kas',         Icon: Wallet,   Page: lazy(() => import('@/pages/ArusKas')) },
  { key: 'pengeluaran', label: 'Pengeluaran',      Icon: Receipt,  Page: lazy(() => import('@/pages/Pengeluaran')) },
]

export default function KeuanganHub() {
  return <HubTabs title="Keuangan" tabs={TABS} />
}
