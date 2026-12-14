import { useEffect, useState } from 'react'

const MQ = '(max-width: 767px)'

function useHP() {
  const [hp, setHp] = useState(() => typeof window !== 'undefined' && window.matchMedia(MQ).matches)
  useEffect(() => {
    const m = window.matchMedia(MQ)
    const f = () => setHp(m.matches)
    m.addEventListener('change', f)
    return () => m.removeEventListener('change', f)
  }, [])
  return hp
}

export function useBatasHP<T>(items: T[], awal = 15, reset?: unknown) {
  const hp = useHP()
  const [n, setN] = useState(awal)
  useEffect(() => { setN(awal) }, [reset, awal])
  return {
    tampil: hp ? items.slice(0, n) : items,
    sisa: hp ? Math.max(0, items.length - n) : 0,
    lagi: () => setN((x) => x + awal),
  }
}
