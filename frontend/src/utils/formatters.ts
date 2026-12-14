export const fmtRp = (val: number | null | undefined): string => {
  if (val == null || isNaN(val)) return '—'
  return new Intl.NumberFormat('id-ID', {
    style: 'currency', currency: 'IDR',
    minimumFractionDigits: 0, maximumFractionDigits: 0,
  }).format(val)
}

export const fmtNum = (val: number | null | undefined): string => {
  if (val == null || isNaN(val)) return '—'
  return new Intl.NumberFormat('id-ID').format(val)
}

export const fmtPct = (val: number | null | undefined): string => {
  if (val == null || isNaN(val)) return '—'
  return `${Number(val).toFixed(1)}%`
}

export const fmtDate = (val: string | null | undefined): string => {
  if (!val) return '—'
  return new Date(val).toLocaleDateString('id-ID', {
    day: '2-digit', month: 'short', year: 'numeric',
  })
}

export const bulanLabel = (str: string | null | undefined): string => {
  if (!str) return '—'
  const [y, m] = str.split('-')
  const months = ['Jan','Feb','Mar','Apr','Mei','Jun','Jul','Agu','Sep','Okt','Nov','Des']
  return `${months[parseInt(m) - 1]} ${y}`
}

export const getLast6Months = (): string[] =>
  Array.from({ length: 6 }, (_, i) => {
    const d = new Date()
    d.setDate(1)
    d.setMonth(d.getMonth() - i)
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
  })