interface SkeletonProps {
  className?: string
}

export function Skeleton({ className = '' }: SkeletonProps) {
  return <div className={`animate-pulse bg-bg-3 rounded-md ${className}`} />
}

export function SkeletonCard() {
  return (
    <div className="bg-bg-2 border border-border rounded-[10px] p-5 animate-pulse">
      <div className="h-4 bg-bg-3 rounded w-3/4 mb-3" />
      <div className="h-8 bg-bg-3 rounded w-1/2" />
    </div>
  )
}

export function SkeletonRow() {
  return (
    <tr>
      <td className="px-4 py-3">
        <div className="h-4 bg-bg-3 rounded w-32" />
      </td>
      <td className="px-4 py-3 text-right"><div className="h-3 bg-bg-3 rounded w-12 mx-auto" /></td>
      <td className="px-4 py-3 text-right"><div className="h-3 bg-bg-3 rounded w-20 mx-auto" /></td>
      <td className="px-4 py-3 text-right"><div className="h-3 bg-bg-3 rounded w-20 mx-auto" /></td>
      <td className="px-4 py-3 text-right"><div className="h-3 bg-bg-3 rounded w-20 mx-auto" /></td>
      <td className="px-4 py-3 text-right"><div className="h-3 bg-bg-3 rounded w-20 mx-auto" /></td>
      <td className="px-4 py-3 text-right"><div className="h-3 bg-bg-3 rounded w-16 mx-auto" /></td>
      <td className="px-4 py-3 text-right"><div className="h-3 bg-bg-3 rounded w-12 mx-auto" /></td>
    </tr>
  )
}

export function SkeletonHalaman({ panel = true }: { panel?: boolean }) {
  return (
    <div className="w-full px-4 py-4 sm:px-6 sm:py-6 lg:px-8 space-y-4 sm:space-y-6" aria-busy="true">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="space-y-2">
          <Skeleton className="h-8 w-56" />
          <Skeleton className="h-4 w-40" />
        </div>
        <div className="flex gap-2">
          <Skeleton className="h-9 w-32" />
          <Skeleton className="h-9 w-24" />
        </div>
      </div>
      <div className="grid grid-cols-2 xl:grid-cols-4 gap-2.5 sm:gap-3.5">
        {Array.from({ length: 4 }).map((_, i) => <SkeletonCard key={i} />)}
      </div>
      {panel && <Skeleton className="h-44 rounded-[10px]" />}
      <div className="bg-bg-2 border border-border rounded-[10px] p-4 space-y-3">
        {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-5 w-full" />)}
      </div>
    </div>
  )
}
