import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

export default function TeksJawaban({ teks }: { teks: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      // Keluaran model tidak dipercaya: tanpa gambar (memuat URL luar bisa membocorkan data), tanpa tautan aktif.
      allowedElements={['p', 'strong', 'em', 'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'code', 'hr', 'a', 'br', 'table', 'thead', 'tbody', 'tr', 'th', 'td']}
      unwrapDisallowed
      urlTransform={() => ''}
      components={{
        p: ({ children }) => <p className="my-1.5 first:mt-0 last:mb-0">{children}</p>,
        strong: ({ children }) => <strong className="font-medium text-ink">{children}</strong>,
        ul: ({ children }) => <ul className="my-1.5 list-disc space-y-1 pl-5">{children}</ul>,
        ol: ({ children }) => <ol className="my-1.5 list-decimal space-y-1 pl-5">{children}</ol>,
        h1: ({ children }) => <p className="my-1.5 font-medium text-ink">{children}</p>,
        h2: ({ children }) => <p className="my-1.5 font-medium text-ink">{children}</p>,
        h3: ({ children }) => <p className="my-1.5 font-medium text-ink">{children}</p>,
        code: ({ children }) => <code className="rounded bg-bg-2 px-1 py-0.5 text-xs">{children}</code>,
        hr: () => null,
        a: ({ children }) => <span>{children}</span>,
        table: ({ children }) => <div className="my-2 overflow-x-auto"><table className="w-full border-collapse text-xs tabular-nums">{children}</table></div>,
        th: ({ children }) => <th className="border-b border-ink/10 px-2 py-1.5 text-left font-medium text-ink-2">{children}</th>,
        td: ({ children }) => <td className="border-b border-ink/5 px-2 py-1.5">{children}</td>,
      }}
    >
      {teks}
    </ReactMarkdown>
  )
}
