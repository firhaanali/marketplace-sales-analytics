import { ClipboardList, Megaphone, Tag, Ticket, Zap, type LucideIcon } from 'lucide-react'

const IKON: Record<string, LucideIcon> = {
  diskon: Tag,
  flash_sale: Zap,
  campaign: Megaphone,
  voucher: Ticket,
}

export default function IkonPromo({ tipe }: { tipe: string }) {
  const Icon = IKON[tipe] ?? ClipboardList
  return <Icon size={16} strokeWidth={1.5} className="shrink-0 mt-0.5 text-ink-3" />
}
