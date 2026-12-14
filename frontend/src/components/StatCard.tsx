import TandaDana, { type Dana } from '@/components/TandaDana'

interface Props {
  label: string
  value: string
  sub?: string
  accent?: string
  delta?: number | null
  inverseColor?: boolean
  dana?: Dana
}

export default function StatCard({ label, value, sub, accent, delta, inverseColor, dana }: Props) {
  return (
    <div
      className="h-full bg-bg-2 border border-border rounded-[10px] px-3 py-3 sm:px-5 sm:py-5"
      style={accent ? { borderTop: `2px solid ${accent}` } : undefined}
    >
      <div className="mb-1.5 flex flex-col items-start gap-1 sm:mb-2.5 sm:flex-row sm:items-center sm:justify-between sm:gap-2">
        <div className="flex min-w-0 items-center gap-1.5 text-xs font-medium text-ink-3">
          {dana && <TandaDana dana={dana} />}
          <span className="truncate">{label}</span>
        </div>
        {delta != null && <DeltaBadge value={delta} inverseColor={inverseColor} />}
      </div>

      <div className="text-lg sm:text-2xl font-medium text-ink leading-tight break-words tabular-nums">
        {value}
      </div>

      {sub && (
        <div className="mt-1.5 hidden break-words text-xs leading-relaxed text-ink-3 sm:block">
          {sub}
        </div>
      )}
    </div>
  )
}

function DeltaBadge({ value, inverseColor }: { value: number; inverseColor?: boolean }) {
  const isUp = value > 0
  const isDown = value < 0
  const isFlat = value === 0

  const isGood = inverseColor ? isDown : isUp
  const isBad  = inverseColor ? isUp   : isDown

  const cls = isFlat ? 'text-ink-3' : isGood ? 'text-success' : isBad ? 'text-danger' : 'text-ink-3'
  const sign = isUp ? '+' : ''
  const pct = value.toLocaleString('id-ID', { minimumFractionDigits: 1, maximumFractionDigits: 1 })

  return (
    <span className="shrink-0 text-[11px] text-ink-3 tabular-nums whitespace-nowrap">
      <span className={`font-medium ${cls}`}>{sign}{pct}%</span> vs bln lalu
    </span>
  )
}
