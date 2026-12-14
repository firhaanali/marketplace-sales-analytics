import { lazy } from 'react'
import { ClipboardList, TrendingUp, ShieldAlert, ImageIcon, Ban, ScanLine } from 'lucide-react'
import HubTabs, { type HubTab } from '@/components/HubTabs'
import { useSettingsStore } from '@/store/settingsStore'

const Pesanan = lazy(() => import('@/pages/Pesanan'))
const Penjualan = lazy(() => import('@/pages/PenjualanHarian'))
const CodRisk = lazy(() => import('@/pages/CodRisk'))
const ReturBukti = lazy(() => import('@/pages/ReturBukti'))
const FakeOrder = lazy(() => import('@/pages/FakeOrder'))
const ScanResi = lazy(() => import('@/pages/ScanResi'))

export default function PesananHub() {
  const { showFakeOrderMenu } = useSettingsStore()
  const tabs: HubTab[] = [
    { key: 'pesanan',   label: 'Pesanan & Resi', Icon: ClipboardList, Page: Pesanan, minRole: 'staff' },
    { key: 'scan',      label: 'Scan Resi',      Icon: ScanLine,      Page: ScanResi, minRole: 'staff' },
    { key: 'penjualan', label: 'Penjualan',      Icon: TrendingUp,    Page: Penjualan },
    { key: 'retur',     label: 'Bukti Retur',    Icon: ImageIcon,     Page: ReturBukti },
    { key: 'cod',       label: 'Risiko COD',     Icon: ShieldAlert,   Page: CodRisk },
    { key: 'fake',      label: 'Fake Order',     Icon: Ban,           Page: FakeOrder, minRole: 'staff', hidden: !showFakeOrderMenu },
  ]
  return <HubTabs title="Pesanan" tabs={tabs} />
}
