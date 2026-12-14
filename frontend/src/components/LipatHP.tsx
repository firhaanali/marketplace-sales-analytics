import { useState, type ReactNode } from 'react'
import { ChevronDown } from 'lucide-react'

export default function LipatHP({ judul, children }: { judul: string; children: ReactNode }) {
  const [buka, setBuka] = useState(false)
  return (
    <div>
      <button
        onClick={() => setBuka((x) => !x)}
        aria-expanded={buka}
        className="flex w-full items-center justify-between rounded-[12px] border border-border bg-bg-2 px-4 py-2.5 text-left text-sm text-ink-2 md:hidden"
      >
        {judul}
        <ChevronDown size={16} className={`text-ink-3 transition-transform ${buka ? 'rotate-180' : ''}`} />
      </button>
      <div className={`${buka ? 'mt-3 block' : 'hidden'} md:mt-0 md:block`}>{children}</div>
    </div>
  )
}
