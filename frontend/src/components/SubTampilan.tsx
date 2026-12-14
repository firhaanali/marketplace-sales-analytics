import { Suspense, type ComponentType, type LazyExoticComponent } from 'react'
import { useSearchParams } from 'react-router-dom'

type Pilihan = { key: string; label: string; Page: LazyExoticComponent<ComponentType> | ComponentType }

export default function SubTampilan({ pilihan }: { pilihan: Pilihan[] }) {
  const [params, setParams] = useSearchParams()
  const aktif = pilihan.find(p => p.key === params.get('lihat')) ?? pilihan[0]
  const pilih = (k: string) => {
    const next = new URLSearchParams(params)
    if (k === pilihan[0].key) next.delete('lihat')
    else next.set('lihat', k)
    setParams(next, { replace: true })
  }
  const Page = aktif.Page
  return (
    <div className="space-y-5">
      <div className="inline-flex max-w-full overflow-x-auto rounded-lg border border-border bg-bg-2 p-1">
        {pilihan.map(p => (
          <button key={p.key} onClick={() => pilih(p.key)}
            className={`whitespace-nowrap rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
              aktif.key === p.key ? 'bg-accent text-white' : 'text-ink-3 hover:text-ink-2'}`}>
            {p.label}
          </button>
        ))}
      </div>
      <div className="embed" key={aktif.key}>
        <Suspense fallback={<div className="p-6 text-sm text-ink-3">Memuat…</div>}>
          <Page />
        </Suspense>
      </div>
    </div>
  )
}
