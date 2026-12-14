export type Dana = 'cair' | 'menunggu'

export const JUDUL_DANA: Record<Dana, string> = {
  cair: 'Dari uang yang sudah cair ke rekening',
  menunggu: 'Termasuk pesanan yang dananya belum cair',
}

export default function TandaDana({ dana }: { dana: Dana }) {
  return (
    <span
      title={JUDUL_DANA[dana]}
      aria-label={JUDUL_DANA[dana]}
      className={`inline-block h-2 w-2 shrink-0 rounded-full ${
        dana === 'cair' ? 'bg-accent' : 'border-[1.5px] border-accent'
      }`}
    />
  )
}
