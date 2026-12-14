export default function Segmen<T extends string>({ nilai, pilihan, onPilih, label }: {
  nilai: T
  pilihan: { key: T; label: string }[]
  onPilih: (k: T) => void
  label: string
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex gap-1 rounded-lg bg-bg-3 p-1">
      {pilihan.map((p) => (
        <button
          key={p.key}
          type="button"
          aria-pressed={nilai === p.key}
          onClick={() => onPilih(p.key)}
          className={`rounded-md px-3 py-1.5 text-sm transition-colors ${
            nilai === p.key ? 'bg-bg-2 text-ink shadow-sm' : 'text-ink-3 hover:text-ink-2'
          }`}
        >
          {p.label}
        </button>
      ))}
    </div>
  )
}
