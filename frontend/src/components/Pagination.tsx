import { PAGE_SIZE_OPTIONS } from '@/hooks/usePagination'

type Props = {
  page: number
  totalPages: number
  pageSize: number
  totalItems: number
  startIdx: number
  endIdx: number
  onPageChange: (p: number) => void
  onPageSizeChange: (size: number) => void
  className?: string
}

export default function Pagination({
  page,
  totalPages,
  pageSize,
  totalItems,
  startIdx,
  endIdx,
  onPageChange,
  onPageSizeChange,
  className = '',
}: Props) {
  if (totalItems === 0) return null

  const pageNums = Array.from({ length: totalPages }, (_, i) => i + 1)
    .filter(p => p === 1 || p === totalPages || Math.abs(p - page) <= 1)
    .reduce<(number | '…')[]>((acc, p, idx, arr) => {
      if (idx > 0 && p - (arr[idx - 1] as number) > 1) acc.push('…')
      acc.push(p)
      return acc
    }, [])

  return (
    <div className={`flex flex-col gap-2 border-t border-border px-4 py-3 sm:flex-row sm:items-center sm:justify-between ${className}`}>
      <div className="flex flex-wrap items-center gap-3 text-xs text-ink-3">
        <span>
          Menampilkan{' '}
          <span className="font-medium text-ink">{startIdx}–{endIdx}</span>
          {' '}dari{' '}
          <span className="font-medium text-ink">{totalItems}</span>
          {' '}data
        </span>

        <span className="hidden sm:inline text-border">|</span>

        <label className="flex items-center gap-1.5">
          Tampilkan
          <select
            value={pageSize}
            onChange={e => onPageSizeChange(Number(e.target.value))}
            className="rounded-lg border border-border bg-bg-3 px-2 py-1 text-xs text-ink focus:outline-none focus:ring-2 focus:ring-accent/30"
          >
            {PAGE_SIZE_OPTIONS.map(n => (
              <option key={n} value={n}>{n}</option>
            ))}
          </select>
          per halaman
        </label>
      </div>

      {totalPages > 1 && (
        <div className="flex items-center gap-1">
          <NavBtn onClick={() => onPageChange(1)} disabled={page === 1} label="«" />
          <NavBtn onClick={() => onPageChange(page - 1)} disabled={page === 1} label="‹ Prev" />

          {pageNums.map((p, i) =>
            p === '…' ? (
              <span key={`dots-${i}`} className="px-1 text-xs text-ink-3">…</span>
            ) : (
              <button
                key={p}
                onClick={() => onPageChange(p as number)}
                className={`min-w-[28px] rounded-[8px] border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                  p === page
                    ? 'border-accent bg-accent text-white'
                    : 'border-border bg-bg-3 text-ink-2 hover:text-ink'
                }`}
              >
                {p}
              </button>
            )
          )}

          <NavBtn onClick={() => onPageChange(page + 1)} disabled={page === totalPages} label="Next ›" />
          <NavBtn onClick={() => onPageChange(totalPages)} disabled={page === totalPages} label="»" />
        </div>
      )}
    </div>
  )
}

function NavBtn({
  onClick,
  disabled,
  label,
}: {
  onClick: () => void
  disabled: boolean
  label: string
}) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      className="rounded-[8px] border border-border bg-bg-3 px-2.5 py-1.5 text-xs text-ink-2 hover:text-ink disabled:cursor-not-allowed disabled:opacity-40 transition-colors"
    >
      {label}
    </button>
  )
}
