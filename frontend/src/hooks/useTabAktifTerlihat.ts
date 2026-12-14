import { useEffect, useRef } from 'react'

export function useTabAktifTerlihat(aktif: string | undefined) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const bar = ref.current
    const btn = bar?.querySelector<HTMLElement>('[aria-selected="true"]')
    if (bar && btn) bar.scrollLeft = btn.offsetLeft - (bar.clientWidth - btn.offsetWidth) / 2
  }, [aktif])
  return ref
}
