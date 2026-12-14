import { useSearchParams } from 'react-router-dom'
import { Package, PackageX, Warehouse, RefreshCw, Link2 } from 'lucide-react'
import { useAuthStore } from '@/store/authStore'
import { useTabAktifTerlihat } from '@/hooks/useTabAktifTerlihat'
import Inventory from './Inventory'
import Restock from './Restock'
import StokGudang from './StokGudang'
import SinkronStok from './SinkronStok'
import AliasSku from './AliasSku'

type Tab = 'stok' | 'restock' | 'gudang' | 'sinkron' | 'alias'

const TABS: { key: Tab; label: string; Icon: typeof Package; staff?: boolean }[] = [
  { key: 'stok',    label: 'Stok Saat Ini',       Icon: Package },
  { key: 'restock', label: 'Rekomendasi Restock', Icon: PackageX },
  { key: 'gudang',  label: 'Stok Gudang',         Icon: Warehouse },
  { key: 'sinkron', label: 'Sinkron Kanal',       Icon: RefreshCw },
  { key: 'alias',   label: 'Alias SKU',           Icon: Link2, staff: true },
]

export default function StokRestock() {
  const [params, setParams] = useSearchParams()
  const isStaff = useAuthStore((s) => s.isStaffOrAbove())
  const tabs = TABS.filter((t) => !t.staff || isStaff)
  const diminta = params.get('tab') as Tab | null
  const tab = tabs.some((t) => t.key === diminta) ? (diminta as Tab) : 'stok'
  const barRef = useTabAktifTerlihat(tab)
  const pilih = (k: Tab) => setParams(k === 'stok' ? {} : { tab: k }, { replace: true })

  return (
    <div className="w-full px-4 py-6 sm:px-6 lg:px-8 space-y-5">
      <div>
        <h1 className="font-display text-3xl text-ink">Stok</h1>
      </div>

      <div ref={barRef} className="tabbar relative border-b border-ink-3/10" role="tablist">
        {tabs.map(({ key, label, Icon }) => (
          <TabBtn key={key} active={tab === key} onClick={() => pilih(key)} Icon={Icon}>
            {label}
          </TabBtn>
        ))}
      </div>

      {tab === 'stok' && <Inventory embedded />}
      {tab === 'restock' && <Restock embedded />}
      {tab === 'gudang' && <StokGudang embedded />}
      {tab === 'sinkron' && <SinkronStok embedded />}
      {tab === 'alias' && <AliasSku embedded />}
    </div>
  )
}

function TabBtn({ active, onClick, Icon, children }: {
  active: boolean; onClick: () => void; Icon: typeof Package; children: React.ReactNode
}) {
  return (
    <button
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={`flex shrink-0 items-center gap-1.5 whitespace-nowrap px-4 py-2 text-sm font-medium -mb-px border-b-2 transition-colors ${
        active
          ? 'border-accent text-accent'
          : 'border-transparent text-ink-3 hover:text-ink-2'
      }`}
    >
      <Icon size={16} /> {children}
    </button>
  )
}
