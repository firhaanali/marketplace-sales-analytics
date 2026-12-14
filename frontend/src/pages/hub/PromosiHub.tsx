import { lazy } from 'react'
import { Megaphone, Wand2, Zap, MessageSquare, Flag } from 'lucide-react'
import HubTabs, { type HubTab } from '@/components/HubTabs'

const TABS: HubTab[] = [
  { key: 'promo', izin: 'harga_promo', label: 'Promo & Campaign', Icon: Megaphone,     Page: lazy(() => import('@/pages/Promo')) },
  { key: 'builder', izin: 'harga_promo', label: 'Campaign Builder', Icon: Wand2,      Page: lazy(() => import('@/pages/CampaignBuilder')) },
  { key: 'marketplace', izin: 'marketplace', label: 'Promo marketplace', Icon: Zap, Page: lazy(() => import('@/pages/PromoMarketplace')), minRole: 'superadmin' },
  { key: 'campaign', izin: 'marketplace', label: 'Campaign TikTok', Icon: Flag, Page: lazy(() => import('@/pages/CampaignTikTok')), minRole: 'superadmin' },
  { key: 'broadcast', izin: 'harga_promo', label: 'Rencana Broadcast', Icon: MessageSquare, Page: lazy(() => import('@/pages/Broadcast')) },
]

export default function PromosiHub() {
  return (
    <HubTabs
      title="Promosi"
      tabs={TABS}
      alias={{
        flash: { tab: 'marketplace', params: { mp: 'shopee', jenis: 'flash' } },
        bundle: { tab: 'marketplace', params: { mp: 'shopee', jenis: 'bundle' } },
        voucher: { tab: 'marketplace', params: { mp: 'shopee', jenis: 'voucher' } },
      }}
    />
  )
}
