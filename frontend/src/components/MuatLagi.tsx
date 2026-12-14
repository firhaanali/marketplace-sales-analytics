export default function MuatLagi({ sisa, onClick }: { sisa: number; onClick: () => void }) {
  if (sisa <= 0) return null
  return (
    <button onClick={onClick} className="w-full rounded-xl border border-border bg-bg-2 py-3 text-sm text-ink-2">
      Muat lagi ({sisa} tersisa)
    </button>
  )
}
