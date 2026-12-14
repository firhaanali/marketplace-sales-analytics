import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getProfitSummary } from '@/api'
import { getLast6Months } from '@/utils/formatters'

const MONTHS = getLast6Months()

export function useBulanAwal() {
  const [bulan, setBulanState] = useState<string>(MONTHS[0])
  const dipilihUser = useRef(false)

  const { data } = useQuery({
    queryKey: ['bulan-awal', MONTHS[0]],
    queryFn: () => getProfitSummary(MONTHS[0], undefined, false).then(r => r.data),
    staleTime: 5 * 60_000,
    retry: 1,
  })

  useEffect(() => {
    if (!data || dipilihUser.current) return
    if (data.total_order === 0 && data.total_pending === 0) setBulanState(MONTHS[1])
  }, [data])

  const setBulan = (m: string) => {
    dipilihUser.current = true
    setBulanState(m)
  }

  return [bulan, setBulan, bulan !== MONTHS[0] && !dipilihUser.current] as const
}
