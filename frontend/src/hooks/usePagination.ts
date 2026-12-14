import { useState, useMemo, useEffect } from 'react'

export const PAGE_SIZE_OPTIONS = [15, 25, 50, 100, 200] as const
// HP: halaman 15 baris — daftar 25–50 kartu membuat halaman 6.000px+.
export const DEFAULT_PAGE_SIZE =
  typeof window !== 'undefined' && window.matchMedia('(max-width: 767px)').matches ? 15 : 50

export function usePagination<T>(items: T[], defaultPageSize = DEFAULT_PAGE_SIZE) {
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(defaultPageSize)

  useEffect(() => { setPage(1) }, [items.length, pageSize])

  const totalPages = Math.max(1, Math.ceil(items.length / pageSize))

  const paged = useMemo(
    () => items.slice((page - 1) * pageSize, page * pageSize),
    [items, page, pageSize],
  )

  const startIdx = items.length === 0 ? 0 : (page - 1) * pageSize + 1
  const endIdx   = Math.min(page * pageSize, items.length)

  function goTo(p: number) {
    setPage(Math.max(1, Math.min(totalPages, p)))
  }

  function changePageSize(size: number) {
    setPageSize(size)
    setPage(1)
  }

  return {
    paged,
    page,
    pageSize,
    totalPages,
    totalItems: items.length,
    startIdx,
    endIdx,
    goTo,
    changePageSize,
  }
}
