import type { PipelineStep } from '@/types'

type ValidationLevel = 'info' | 'warning' | 'danger'

interface ValidationNote {
  level: ValidationLevel
  title: string
  message: string
  metric?: string
}

export default function PipelineValidationNotes({
  steps,
}: {
  steps: PipelineStep[]
}) {
  const notes = buildValidationNotes(steps)

  if (notes.length === 0) return null

  return (
    <div className="rounded-[10px] border border-border bg-bg-2">
      <div className="border-b border-border px-5 py-3.5">
        <div className="text-sm font-medium text-ink">
          Audit Hasil Pipeline
        </div>
        <div className="mt-1 text-xs text-ink-3">
          Catatan penting dari hasil upload agar angka tidak salah ditafsirkan.
        </div>
      </div>

      <div className="space-y-3 p-5">
        {notes.map((note, index) => (
          <ValidationNoteCard
            key={`${note.title}-${index}`}
            note={note}
          />
        ))}
      </div>
    </div>
  )
}

function ValidationNoteCard({ note }: { note: ValidationNote }) {
  const className = getNoteClass(note.level)
  const icon = getNoteIcon(note.level)

  return (
    <div className={`rounded-[10px] border p-4 ${className}`}>
      <div className="flex items-start gap-3">
        <div className="mt-0.5 shrink-0 text-sm">{icon}</div>

        <div className="min-w-0 flex-1">
          <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
            <div className="text-sm font-medium">
              {note.title}
            </div>

            {note.metric && (
              <div className="text-xs font-medium opacity-80">
                {note.metric}
              </div>
            )}
          </div>

          <div className="mt-1 text-xs leading-relaxed opacity-85">
            {note.message}
          </div>
        </div>
      </div>
    </div>
  )
}

function buildValidationNotes(steps: PipelineStep[]): ValidationNote[] {
  const notes: ValidationNote[] = []

  const joinStep = findStep(steps, 'Join penjualan + income')
  const hppStep = findStep(steps, 'Lookup HPP')
  const profitStep = findStep(steps, 'Kalkulasi profit')
  const fakeStep = findStep(steps, 'Deteksi fake order')
  const reportStep = findStep(steps, 'Simpan laporan')
  const returnStep = findStep(steps, 'Simpan kerugian retur')

  const joinNumbers = parseFraction(joinStep?.detail)
  if (joinNumbers) {
    const { value, total, pct } = joinNumbers

    if (pct < 50) {
      notes.push({
        level: 'danger',
        title: 'Match income rendah',
        metric: `${formatPct(pct)} match`,
        message:
          `${formatNum(value)} dari ${formatNum(total)} baris berhasil match ke income. ` +
          'Kemungkinan masih banyak order yang belum settlement, baru turun di income bulan berikutnya, atau ada perbedaan order_id.',
      })
    } else if (pct < 70) {
      notes.push({
        level: 'warning',
        title: 'Match income belum optimal',
        metric: `${formatPct(pct)} match`,
        message:
          `${formatNum(value)} dari ${formatNum(total)} baris berhasil match ke income. ` +
          'Profit bulan ini kemungkinan belum final dan masih perlu reconcile income bulan berikutnya.',
      })
    }
  }

  const hppNumbers = parseFraction(hppStep?.detail)
  if (hppNumbers) {
    const { value, total, pct } = hppNumbers

    if (pct < 70) {
      notes.push({
        level: 'danger',
        title: 'Data HPP masih banyak yang belum lengkap',
        metric: `${formatPct(pct)} punya HPP`,
        message:
          `${formatNum(value)} dari ${formatNum(total)} baris punya HPP. ` +
          'Lengkapi master HPP agar profit SKU dan laba bisnis tidak bias.',
      })
    } else if (pct < 90) {
      notes.push({
        level: 'warning',
        title: 'Coverage HPP belum ideal',
        metric: `${formatPct(pct)} punya HPP`,
        message:
          `${formatNum(value)} dari ${formatNum(total)} baris punya HPP. ` +
          'Profit sudah bisa dihitung sebagian, tetapi masih ada transaksi yang belum akurat karena HPP belum tersedia.',
      })
    }
  }

  const profitNumbers = parseProfitPending(profitStep?.detail)
  if (profitNumbers) {
    const { profit, pending, total, pendingPct } = profitNumbers

    if (pendingPct > 50) {
      notes.push({
        level: 'danger',
        title: 'Profit belum final',
        metric: `${formatPct(pendingPct)} pending`,
        message:
          `${formatNum(pending)} dari ${formatNum(total)} baris masih pending. ` +
          'Laba bulan ini masih sangat mungkin berubah setelah income bulan berikutnya direconcile.',
      })
    } else if (pendingPct > 20) {
      notes.push({
        level: 'warning',
        title: 'Masih ada pending settlement',
        metric: `${formatPct(pendingPct)} pending`,
        message:
          `${formatNum(profit)} baris sudah profit dihitung, tetapi ${formatNum(pending)} baris masih pending. ` +
          'Lakukan reconcile ketika income bulan berikutnya tersedia.',
      })
    }
  }

  const months = parseMonthsFromReport(reportStep?.detail)
  if (months.length > 1) {
    notes.push({
      level: 'info',
      title: 'Data masuk ke beberapa bulan',
      metric: months.join(', '),
      message:
        'Pipeline menyimpan laporan ke lebih dari satu bulan. Ini normal jika ada order dari file upload yang paid/proceed di bulan berikutnya.',
    })
  }

  const fakeNumbers = parseFakeOrder(fakeStep?.detail)
  if (fakeNumbers && fakeNumbers.orders > 0) {
    notes.push({
      level: 'warning',
      title: 'Fake order terdeteksi',
      metric: `${formatNum(fakeNumbers.orders)} order`,
      message:
        `${formatNum(fakeNumbers.orders)} fake order terdeteksi. ` +
        'Fake order tidak dihitung sebagai omzet asli, tetapi biaya/fee marketplace dari fake order tetap perlu dipantau.',
    })
  }

  const returnNumbers = parseReturnLoss(returnStep?.detail)
  if (returnNumbers && returnNumbers.count > 0) {
    notes.push({
      level: 'warning',
      title: 'Retur mengurangi laba bisnis',
      metric: `${formatNum(returnNumbers.count)} retur · ${formatRp(returnNumbers.amount)}`,
      message:
        'Kerugian retur yang ditampilkan hanya retur yang cocok dengan order di database. Ini lebih aman agar retur dari order yang belum ada tidak membuat laporan bias.',
    })
  }

  return notes
}

function findStep(steps: PipelineStep[], name: string) {
  return steps.find(step => step.nama === name)
}

function parseFraction(text?: string) {
  if (!text) return null

  const match = text.match(/([\d.,]+)\s*\/\s*([\d.,]+)/)

  if (!match) return null

  const value = toNumber(match[1])
  const total = toNumber(match[2])

  if (!total) return null

  return {
    value,
    total,
    pct: (value / total) * 100,
  }
}

function parseProfitPending(text?: string) {
  if (!text) return null

  const match = text.match(/([\d.,]+)\s+baris\s+profit.*?([\d.,]+)\s+pending/i)

  if (!match) return null

  const profit = toNumber(match[1])
  const pending = toNumber(match[2])
  const total = profit + pending

  if (!total) return null

  return {
    profit,
    pending,
    total,
    pendingPct: (pending / total) * 100,
  }
}

function parseMonthsFromReport(text?: string) {
  if (!text) return []

  const match = text.match(/bulan:\s*(.+)$/i)

  if (!match) return []

  return match[1]
    .split(',')
    .map(item => item.trim())
    .filter(Boolean)
}

function parseFakeOrder(text?: string) {
  if (!text) return null

  const match = text.match(/([\d.,]+)\s*order\s*\/\s*([\d.,]+)\s*item/i)

  if (!match) return null

  return {
    orders: toNumber(match[1]),
    items: toNumber(match[2]),
  }
}

function parseReturnLoss(text?: string) {
  if (!text) return null

  const countMatch = text.match(/([\d.,]+)\s+retur/i)
  const amountMatch = text.match(/total\s+Rp\s*([\d.,]+)/i)

  if (!countMatch || !amountMatch) return null

  return {
    count: toNumber(countMatch[1]),
    amount: toNumber(amountMatch[1]),
  }
}

function toNumber(value: string) {
  const cleaned = value.replace(/[^\d-]/g, '')
  return Number(cleaned)
}

function formatNum(value: number) {
  return new Intl.NumberFormat('id-ID').format(Math.round(value))
}

function formatPct(value: number) {
  return `${value.toFixed(1)}%`
}

function formatRp(value: number) {
  return new Intl.NumberFormat('id-ID', {
    style: 'currency',
    currency: 'IDR',
    maximumFractionDigits: 0,
  }).format(value)
}

function getNoteClass(level: ValidationLevel) {
  if (level === 'danger') return 'border-danger/30 bg-danger-bg text-danger'
  if (level === 'warning') return 'border-warning/30 bg-warning-bg text-warning'
  return 'border-border bg-bg-3 text-ink-2'
}

function getNoteIcon(level: ValidationLevel) {
  if (level === 'danger') return '×'
  if (level === 'warning') return '!'
  return 'i'
}