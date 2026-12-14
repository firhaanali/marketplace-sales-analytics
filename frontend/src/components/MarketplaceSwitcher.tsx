import { MARKETPLACES } from '@/config/marketplace'

interface Props {
  value: string          // '' = semua marketplace
  onChange: (value: string) => void
  className?: string
}

export default function MarketplaceSwitcher({ value, onChange, className = '' }: Props) {
  return (
    <select
      value={value}
      onChange={e => onChange(e.target.value)}
      className={`bg-bg-2 border border-border-2 text-ink text-sm rounded-[10px] px-3.5 py-2 cursor-pointer ${className}`}
    >
      <option value="">Semua</option>
      {MARKETPLACES.map(m => (
        <option key={m.value} value={m.value}>
          {m.label}
        </option>
      ))}
    </select>
  )
}
