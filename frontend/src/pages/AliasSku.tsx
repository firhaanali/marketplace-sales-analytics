import SKUAliasPanel from '@/components/SKUAliasPanel'

export default function AliasSkuPage({ embedded = false }: { embedded?: boolean }) {
  return (
    <div className={embedded ? 'w-full space-y-5' : 'w-full space-y-5 px-4 py-6 sm:px-6 lg:px-8'}>
      <div className={embedded ? 'hidden' : undefined}>
        <h1 className="text-xl font-semibold text-ink">Alias SKU</h1>
        <p className="hidden sm:block mt-1 max-w-3xl text-sm text-ink-3">Satukan SKU yang ditulis berbeda antar marketplace.</p>
      </div>
      <SKUAliasPanel />
    </div>
  )
}
