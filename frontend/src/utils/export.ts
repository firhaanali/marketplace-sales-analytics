import { NAMA_TOKO } from '@/config/merek'
export interface ExportColumn<T> {
  key: keyof T
  label: string
  fmt?: (val: T[keyof T], row: T) => string | number
}

export async function exportToXlsx<T extends object>(
  rows: T[],
  columns: ExportColumn<T>[],
  filename: string,
  sheetName = 'Data',
): Promise<void> {
  // xlsx ±400 KB — dimuat saat export pertama, bukan di bundle awal.
  const XLSX = await import('xlsx')
  const header = columns.map(c => c.label)

  const data = rows.map(row =>
    columns.map(c => {
      const raw = row[c.key]
      return c.fmt ? c.fmt(raw, row) : (raw ?? '')
    }),
  )

  const wsData = [header, ...data]

  const ws = XLSX.utils.aoa_to_sheet(wsData)

  const colWidths = columns.map((c, i) => {
    const maxLen = Math.max(
      c.label.length,
      ...data.map(r => String(r[i] ?? '').length),
    )
    return { wch: Math.min(maxLen + 2, 40) }
  })
  ws['!cols'] = colWidths

  const wb = XLSX.utils.book_new()
  XLSX.utils.book_append_sheet(wb, ws, sheetName)

  wb.Props = {
    Title: filename,
    Author: `${NAMA_TOKO} Sales ETL`,
    CreatedDate: new Date(),
  }

  XLSX.writeFile(wb, `${filename}.xlsx`)
}

export function fmtExcelRp(val: unknown): number {
  const n = Number(val)
  return isNaN(n) ? 0 : Math.round(n)
}

export function fmtExcelPct(val: unknown): string {
  const n = Number(val)
  return isNaN(n) ? '0%' : `${n.toFixed(1)}%`
}

export function makeFilename(prefix: string, bulan?: string): string {
  const suffix = bulan && bulan !== 'all' ? bulan : 'semua-periode'
  const ts = new Date().toISOString().slice(0, 10)
  return `${prefix}-${suffix}-export-${ts}`
}
