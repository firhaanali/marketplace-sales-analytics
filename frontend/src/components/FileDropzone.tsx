import { CheckCircle2 as IkonCheckCircle2 } from 'lucide-react'
import { useRef, useState, DragEvent, ChangeEvent } from 'react'

interface Props {
  label: string
  hint: string
  accept: string
  file: File | null
  onFile: (f: File) => void
  disabled?: boolean
}

export default function FileDropzone({ label, hint, accept, file, onFile, disabled }: Props) {
  const ref = useRef<HTMLInputElement>(null)
  const [drag, setDrag] = useState(false)

  const handle = (f: File | undefined) => { if (f) onFile(f) }

  return (
    <div
      onClick={() => !disabled && ref.current?.click()}
      onDragOver={(e: DragEvent) => { e.preventDefault(); !disabled && setDrag(true) }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e: DragEvent) => {
        e.preventDefault(); setDrag(false)
        if (!disabled) handle(e.dataTransfer.files[0])
      }}
      className={`
        border-[1.5px] border-dashed rounded-[10px] p-7 text-center
        transition-colors duration-200
        ${disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}
        ${drag        ? 'border-accent bg-accent/5' :
          file        ? 'border-success bg-success-bg' :
          'border-border-2 bg-bg-3 hover:border-accent/60'}
      `}
    >
      <input
        ref={ref} type="file" accept={accept}
        className="hidden"
        onChange={(e: ChangeEvent<HTMLInputElement>) => handle(e.target.files?.[0])}
      />
      {file ? (
        <>
          <IkonCheckCircle2 size={20} strokeWidth={1.5} className="mx-auto mb-2 text-success" />
          <div className="text-sm font-medium text-success">{file.name}</div>
          <div className="text-[11px] text-ink-3 mt-1">
            {(file.size / 1024).toFixed(0)} KB · klik untuk ganti
          </div>
        </>
      ) : (
        <>
          <div className="text-xl mb-2 text-ink-3">↑</div>
          <div className="text-sm font-medium text-ink">{label}</div>
          <div className="text-[11px] text-ink-3 mt-1">{hint}</div>
        </>
      )}
    </div>
  )
}