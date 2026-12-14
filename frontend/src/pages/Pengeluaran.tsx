import { Pencil as IkonPencil, AlertTriangle as IkonAlertTriangle, Trash2 as IkonTrash2 } from 'lucide-react'
import { useState, useMemo } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { usePagination } from '@/hooks/usePagination'
import Pagination from '@/components/Pagination'
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, } from 'recharts'
import {
  getRecurringExpenses,
  createRecurringExpense,
  updateRecurringExpense,
  toggleRecurringExpense,
  deleteRecurringExpense,
  generateExpensesForMonth,
  getExpenseLogs,
  createExpenseLog,
  updateExpenseLog,
  deleteExpenseLog,
} from '@/api'
import { Button, Input, Card, CardHeader, CardBody, useToast } from '@/components/ui'
import { fmtRp, bulanLabel, getLast6Months } from '@/utils/formatters'
import { exportToXlsx, fmtExcelRp, makeFilename } from '@/utils/export'
import type { RecurringExpenseRow, ExpenseLogRow } from '@/types'
import Lapisan from '@/components/ui/Lapisan'

const MONTHS = getLast6Months()
const KATEGORI = ['gaji', 'operasional', 'kerugian_fraud', 'lainnya'] as const

type Msg = { ok: boolean; text: string }
type KategoriType = typeof KATEGORI[number]

type RecurringForm = {
  nama: string
  kategori: KategoriType
  nominal: number
  tanggal_potong: number | null
  catatan: string
  aktif: boolean
  dasar: 'bulanan' | 'per_paket'
  harga_pak: number | null
  isi_pak: number | null
  rusak_pct: number
  qty_min: number | null
  qty_max: number | null
}

type LogForm = {
  bulan: string
  nama: string
  kategori: KategoriType
  nominal: number
  tanggal: string
  catatan: string
}

const KAT_LABEL = {
  gaji: 'Gaji',
  operasional: 'Operasional',
  kerugian_fraud: 'Kerugian Fraud',
  lainnya: 'Lainnya',
}

const KAT_COLOR = {
  gaji: 'bg-accent/10 text-accent',
  operasional: 'bg-success-bg text-success',
  kerugian_fraud: 'bg-danger-bg text-danger',
  lainnya: 'bg-bg-3 text-ink-3',
}

const KAT_BAR_COLOR = {
  gaji: 'rgb(var(--accent))',
  operasional: 'rgb(var(--success))',
  kerugian_fraud: 'rgb(var(--danger))',
  lainnya: 'rgb(var(--ink-3))',
}

function createEmptyRecurringForm(): RecurringForm {
  return { nama: '', kategori: 'operasional', nominal: 0, tanggal_potong: null, catatan: '', aktif: true,
    dasar: 'bulanan', harga_pak: null, isi_pak: null, rusak_pct: 5, qty_min: null, qty_max: null }
}

function createEmptyLogForm(bulan: string): LogForm {
  return { bulan, nama: '', kategori: 'operasional', nominal: 0, tanggal: '', catatan: '' }
}

function getBulanFromTanggal(tanggal?: string | null) {
  if (!tanggal) return null
  return tanggal.slice(0, 7)
}

function safeBulanLabel(value: string) {
  try { return bulanLabel(value) } catch { return value }
}

function FeedbackMsg({ msg }: { msg: Msg }) {
  return (
    <div className={`text-xs px-3 py-2 rounded-lg ${msg.ok ? 'bg-success-bg text-success' : 'bg-danger-bg text-danger'}`}>
      {msg.text}
    </div>
  )
}

function KatBadge({ kat }: { kat: string }) {
  const cls = KAT_COLOR[kat as keyof typeof KAT_COLOR] ?? 'bg-bg-3 text-ink-3'
  return (
    <span className={`text-[11px] font-medium px-2 py-0.5 rounded-[6px] ${cls}`}>
      {KAT_LABEL[kat as keyof typeof KAT_LABEL] ?? kat}
    </span>
  )
}

function AllPeriodsView({ logs, onSelectBulan }: {
  logs: ExpenseLogRow[]
  onSelectBulan: (b: string) => void
}) {
  const total = useMemo(() => logs.reduce((s, l) => s + l.nominal, 0), [logs])

  const byKat = useMemo(() => {
    const m: Record<string, number> = {}
    for (const l of logs) m[l.kategori] = (m[l.kategori] ?? 0) + l.nominal
    return m
  }, [logs])

  const byMonth = useMemo(() => {
    const m: Record<string, { total: number; byKat: Record<string, number>; count: number }> = {}
    for (const l of logs) {
      if (!m[l.bulan]) m[l.bulan] = { total: 0, byKat: {}, count: 0 }
      m[l.bulan].total += l.nominal
      m[l.bulan].byKat[l.kategori] = (m[l.bulan].byKat[l.kategori] ?? 0) + l.nominal
      m[l.bulan].count++
    }
    return Object.entries(m).sort((a, b) => b[0].localeCompare(a[0]))
  }, [logs])

  const months = byMonth.length
  const avgPerMonth = months > 0 ? total / months : 0

  const chartData = [...byMonth].reverse().map(([bulan, d]) => ({
    bulan: safeBulanLabel(bulan),
    bulanKey: bulan,
    total: d.total,
    gaji: d.byKat['gaji'] ?? 0,
    operasional: d.byKat['operasional'] ?? 0,
    lainnya: d.byKat['lainnya'] ?? 0,
  }))

  if (logs.length === 0) {
    return (
      <div className="flex min-h-[200px] items-center justify-center rounded-[10px] border border-dashed border-border text-sm text-ink-3">
        Belum ada data pengeluaran
      </div>
    )
  }

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div className="bg-bg-2 border border-border rounded-[10px] p-4">
          <div className="text-[11px] text-ink-3 mb-1">Total semua periode</div>
          <div className="text-xl font-medium text-danger">{fmtRp(total)}</div>
          <div className="text-[11px] text-ink-3 mt-0.5">{logs.length} item · {months} bulan</div>
        </div>
        <div className="bg-bg-2 border border-border rounded-[10px] p-4">
          <div className="text-[11px] text-ink-3 mb-1">Rata-rata / bulan</div>
          <div className="text-xl font-medium text-ink">{fmtRp(avgPerMonth)}</div>
          <div className="text-[11px] text-ink-3 mt-0.5">dari {months} bulan tercatat</div>
        </div>
        {Object.entries(byKat).map(([kat, amt]) => (
          <div key={kat} className="bg-bg-2 border border-border rounded-[10px] p-4">
            <div className="text-[11px] text-ink-3 mb-1">
              {KAT_LABEL[kat as keyof typeof KAT_LABEL] ?? kat}
            </div>
            <div className="text-xl font-medium text-ink">{fmtRp(amt)}</div>
            <div className="text-[11px] text-ink-3 mt-0.5">
              {((amt / total) * 100).toFixed(1)}% dari total
            </div>
          </div>
        ))}
      </div>

      <div className="bg-bg-2 border border-border rounded-[10px] p-4">
        <div className="text-xs font-medium text-ink-3 mb-3">Porsi per kategori</div>
        <div className="space-y-2">
          {Object.entries(byKat).sort((a, b) => b[1] - a[1]).map(([kat, amt]) => (
            <div key={kat}>
              <div className="flex justify-between text-xs mb-1">
                <span className="font-medium text-ink">{KAT_LABEL[kat as keyof typeof KAT_LABEL] ?? kat}</span>
                <span className="text-ink-3 tabular-nums">{fmtRp(amt)} · {((amt / total) * 100).toFixed(1)}%</span>
              </div>
              <div className="h-2 bg-bg-3 rounded-full overflow-hidden">
                <div
                  className="h-full rounded-full transition-colors"
                  style={{
                    width: `${(amt / total) * 100}%`,
                    backgroundColor: KAT_BAR_COLOR[kat as keyof typeof KAT_BAR_COLOR] ?? 'rgb(var(--ink-3))',
                  }}
                />
              </div>
            </div>
          ))}
        </div>
      </div>

      {chartData.length > 1 && (
        <div className="bg-bg-2 border border-border rounded-[10px] p-4">
          <div className="text-xs font-medium text-ink-3 mb-4">
            Tren Pengeluaran per Bulan
          </div>
          <ResponsiveContainer width="100%" height={200}>
            <BarChart data={chartData} barCategoryGap="30%">
              <XAxis
                dataKey="bulan"
                tick={{ fontSize: 10, fill: 'rgb(var(--ink-3))' }}
                tickLine={false}
                axisLine={false}
              />
              <YAxis
                tick={{ fontSize: 10, fill: 'rgb(var(--ink-3))' }}
                tickLine={false}
                axisLine={false}
                tickFormatter={v => v >= 1_000_000 ? `${(v / 1_000_000).toFixed(1)}jt` : `${(v / 1_000).toFixed(0)}rb`}
                width={52}
              />
              <Tooltip
                formatter={(v: number, name: string) => [
                  fmtRp(v),
                  KAT_LABEL[name as keyof typeof KAT_LABEL] ?? name,
                ]}
                contentStyle={{
                  background: 'rgb(var(--bg-2))',
                  border: '1px solid rgb(var(--border))',
                  borderRadius: 8,
                  fontSize: 12,
                }}
              />
              <Bar dataKey="gaji" stackId="a" fill={KAT_BAR_COLOR.gaji} radius={[0, 0, 0, 0]} />
              <Bar dataKey="operasional" stackId="a" fill={KAT_BAR_COLOR.operasional} radius={[0, 0, 0, 0]} />
              <Bar dataKey="lainnya" stackId="a" fill={KAT_BAR_COLOR.lainnya} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}

      <Card>
        <CardHeader>
          <div className="flex items-center justify-between w-full gap-3">
            <span className="text-sm font-medium text-ink">
              Rincian per Bulan
              <span className="ml-1.5 text-ink-3 font-normal">({months} bulan)</span>
            </span>
            <button
              onClick={() =>
                exportToXlsx(
                  logs,
                  [
                    { key: 'bulan',    label: 'Bulan' },
                    { key: 'tanggal',  label: 'Tanggal',          fmt: v => v ?? '-' },
                    { key: 'nama',     label: 'Nama / Keterangan' },
                    { key: 'kategori', label: 'Kategori' },
                    { key: 'nominal',  label: 'Nominal (Rp)',     fmt: fmtExcelRp },
                    { key: 'sumber',   label: 'Sumber' },
                    { key: 'catatan',  label: 'Catatan',          fmt: v => v ?? '' },
                  ],
                  makeFilename('pengeluaran-semua'),
                  'Pengeluaran Semua Periode',
                )
              }
              className="shrink-0 flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-lg border border-border bg-bg-3 text-ink-2 hover:text-ink hover:border-border-2 transition-colors"
            >
              <span>↓</span> Export Semua
            </button>
          </div>
        </CardHeader>
        <div className="overflow-x-auto">
          <table className="kartu-hp w-full text-sm border-collapse">
            <thead className="sticky top-0 bg-bg-2 z-10">
              <tr>
                {['Bulan', 'Gaji', 'Operasional', 'Lainnya', 'Total', 'Item', ''].map((h, i) => (
                  <th
                    key={i}
                    className={`px-4 py-2.5 text-[11px] font-medium text-ink-3 border-b border-border ${
                      i === 0 ? 'text-left' : i === 6 ? 'w-20' : 'text-right'
                    }`}
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {byMonth.map(([b, d], i) => (
                <tr key={b} className={`border-b border-border group ${i % 2 ? 'bg-bg/50' : ''}`}>
                  <td className="px-4 py-3 font-medium text-ink">{safeBulanLabel(b)}</td>
                  <td className="px-4 py-3 text-right tabular-nums text-ink-2">{d.byKat['gaji'] ? fmtRp(d.byKat['gaji']) : '—'}</td>
                  <td className="px-4 py-3 text-right tabular-nums text-ink-2">{d.byKat['operasional'] ? fmtRp(d.byKat['operasional']) : '—'}</td>
                  <td className="px-4 py-3 text-right tabular-nums text-ink-2">{d.byKat['lainnya'] ? fmtRp(d.byKat['lainnya']) : '—'}</td>
                  <td className="px-4 py-3 text-right tabular-nums font-medium text-danger">{fmtRp(d.total)}</td>
                  <td className="px-4 py-3 text-right text-ink-3">{d.count}</td>
                  <td className="px-4 py-3 text-center">
                    <button
                      onClick={() => onSelectBulan(b)}
                      className="text-[11px] px-2.5 py-1 rounded-lg border border-border text-ink-3 hover:text-accent hover:border-accent/40 transition-colors opacity-0 group-hover:opacity-100"
                    >
                      Lihat detail
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="border-t-2 border-border bg-bg-2">
                <td className="px-4 py-3 font-medium text-ink">Grand Total</td>
                {KATEGORI.map(kat => (
                  <td key={kat} className="px-4 py-3 text-right tabular-nums font-medium text-ink">
                    {byKat[kat] ? fmtRp(byKat[kat]) : '—'}
                  </td>
                ))}
                <td className="px-4 py-3 text-right tabular-nums font-medium text-danger">{fmtRp(total)}</td>
                <td className="px-4 py-3 text-right text-ink-3">{logs.length}</td>
                <td />
              </tr>
            </tfoot>
          </table>
        </div>
      </Card>
    </div>
  )
}

export default function Pengeluaran() {
  const qc = useQueryClient()
  const toast = useToast()

  const [tab, setTab] = useState<'rutin' | 'log'>('log')
  const [bulan, setBulan] = useState<string>(MONTHS[0] ?? '')

  const isAllPeriods = bulan === 'all'

  const monthOptions = useMemo(() => {
    return Array.from(new Set([bulan === 'all' ? '' : bulan, ...MONTHS])).filter(Boolean)
  }, [bulan])

  const { data: recurring = [], isLoading: rLoading } = useQuery({
    queryKey: ['recurring-expenses'],
    queryFn: () => getRecurringExpenses().then(r => r.data),
  })

  const { data: logs = [], isLoading: lLoading } = useQuery({
    queryKey: ['expense-logs', bulan],
    queryFn: () => getExpenseLogs(isAllPeriods ? undefined : bulan || undefined).then(r => r.data),
  })

  const [rForm, setRForm] = useState<RecurringForm>(() => createEmptyRecurringForm())
  const [rEdit, setREdit] = useState<number | null>(null)
  const [rSaving, setRSaving] = useState(false)
  const [rMsg, setRMsg] = useState<Msg | null>(null)
  const [rErrors, setRErrors] = useState<Record<string, string>>({})

  const [lForm, setLForm] = useState<LogForm>(() => createEmptyLogForm(bulan === 'all' ? (MONTHS[0] ?? '') : bulan))
  const [lEdit, setLEdit] = useState<number | null>(null)
  const [lSaving, setLSaving] = useState(false)
  const [lMsg, setLMsg] = useState<Msg | null>(null)
  const [lErrors, setLErrors] = useState<Record<string, string>>({})

  const [generating, setGenerating] = useState(false)
  const [genMsg, setGenMsg] = useState<Msg | null>(null)

  const [delConfirm, setDelConfirm] = useState<{ type: 'r' | 'l'; id: number; nama: string } | null>(null)
  const [deleting, setDeleting] = useState(false)

  const totalLogs = useMemo(() => logs.reduce((s, l) => s + l.nominal, 0), [logs])
  const byKat = useMemo(() => {
    const m: Record<string, number> = {}
    for (const l of logs) m[l.kategori] = (m[l.kategori] ?? 0) + l.nominal
    return m
  }, [logs])

  const logPagination = usePagination(logs)

  const bulanTujuanLog = getBulanFromTanggal(lForm.tanggal) ?? lForm.bulan ?? bulan
  const isTanggalBedaDenganFilter = Boolean(lForm.tanggal && bulanTujuanLog && bulanTujuanLog !== bulan)

  const handleChangeBulan = (next: string) => {
    setBulan(next)
    if (next !== 'all') {
      setLForm(f => ({ ...f, bulan: next }))
    }
    setGenMsg(null)
  }

  const saveRecurring = async () => {
    const errs: Record<string, string> = {}
    if (!rForm.nama.trim()) errs.nama = 'Nama wajib diisi'
    if (rForm.dasar === 'bulanan' && (!rForm.nominal || rForm.nominal <= 0)) errs.nominal = 'Nominal harus lebih dari 0'
    if (rForm.dasar === 'per_paket' && (!rForm.harga_pak || !rForm.isi_pak)) errs.nominal = 'Harga pak dan isi pak wajib diisi'
    if (rForm.tanggal_potong !== null && (rForm.tanggal_potong < 1 || rForm.tanggal_potong > 31))
      errs.tanggal_potong = 'Tanggal potong harus antara 1–31'
    if (Object.keys(errs).length) { setRErrors(errs); return }
    setRErrors({})
    setRSaving(true)
    setRMsg(null)
    try {
      if (rEdit !== null) {
        await updateRecurringExpense(rEdit, rForm)
        setRMsg({ ok: true, text: 'Pengeluaran rutin diperbarui' })
        toast.success(`"${rForm.nama}" berhasil diperbarui`)
      } else {
        await createRecurringExpense(rForm)
        setRMsg({ ok: true, text: 'Pengeluaran rutin ditambahkan' })
        toast.success(`"${rForm.nama}" berhasil ditambahkan`)
      }
      setRForm(createEmptyRecurringForm())
      setREdit(null)
      qc.invalidateQueries({ queryKey: ['recurring-expenses'] })
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Gagal menyimpan'
      setRMsg({ ok: false, text: msg })
      toast.error(msg)
    } finally {
      setRSaving(false)
    }
  }

  const editRecurring = (r: RecurringExpenseRow) => {
    setREdit(r.id)
    setRForm({ nama: r.nama, kategori: r.kategori as KategoriType, nominal: r.nominal, tanggal_potong: r.tanggal_potong, catatan: r.catatan ?? '', aktif: r.aktif,
      dasar: r.dasar ?? 'bulanan', harga_pak: r.harga_pak ?? null, isi_pak: r.isi_pak ?? null, rusak_pct: r.rusak_pct ?? 0, qty_min: r.qty_min ?? null, qty_max: r.qty_max ?? null })
    setRMsg(null)
  }

  const handleToggleR = async (id: number) => {
    try {
      await toggleRecurringExpense(id)
      qc.invalidateQueries({ queryKey: ['recurring-expenses'] })
    } catch {
      toast.error('Gagal mengubah status pengeluaran rutin')
    }
  }

  const handleGenerate = async () => {
    const targetBulan = isAllPeriods ? (MONTHS[0] ?? '') : bulan
    if (!targetBulan) return
    setGenerating(true)
    setGenMsg(null)
    try {
      const res = await generateExpensesForMonth(targetBulan)
      const d = res.data as { generated: number; skipped: number }
      setGenMsg({ ok: true, text: `${d.generated} pengeluaran dibuat${d.skipped ? `, ${d.skipped} sudah ada` : ''}` })
      qc.invalidateQueries({ queryKey: ['expense-logs'] })
    } catch (e: unknown) {
      setGenMsg({ ok: false, text: e instanceof Error ? e.message : 'Gagal' })
    } finally {
      setGenerating(false)
    }
  }

  const saveLog = async () => {
    const bulanFinal = getBulanFromTanggal(lForm.tanggal) ?? lForm.bulan ?? (isAllPeriods ? MONTHS[0] : bulan)
    const errs: Record<string, string> = {}
    if (!lForm.nama.trim()) errs.nama = 'Nama wajib diisi'
    if (!lForm.nominal || lForm.nominal <= 0) errs.nominal = 'Nominal harus lebih dari 0'
    if (!bulanFinal) errs.bulan = 'Bulan tidak valid'
    if (Object.keys(errs).length) { setLErrors(errs); return }
    setLErrors({})
    setLSaving(true)
    setLMsg(null)
    try {
      const body = { ...lForm, bulan: bulanFinal!, tanggal: lForm.tanggal || null }
      if (lEdit !== null) {
        await updateExpenseLog(lEdit, body)
        toast.success('Pengeluaran diperbarui')
      } else {
        await createExpenseLog(body)
        toast.success('Pengeluaran dicatat')
      }
      if (!isAllPeriods && bulanFinal !== bulan) setBulan(bulanFinal!)
      setLForm(createEmptyLogForm(bulanFinal!))
      setLEdit(null)
      setLMsg(null)
      qc.invalidateQueries({ queryKey: ['expense-logs'] })
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Gagal menyimpan'
      setLMsg({ ok: false, text: msg })
      toast.error(msg)
    } finally {
      setLSaving(false)
    }
  }

  const editLog = (l: ExpenseLogRow) => {
    setLEdit(l.id)
    setLForm({ bulan: l.bulan, nama: l.nama, kategori: l.kategori as KategoriType, nominal: l.nominal, tanggal: l.tanggal ?? '', catatan: l.catatan ?? '' })
    setLMsg(null)
    if (isAllPeriods) setBulan(l.bulan)
  }

  const handleDelete = async () => {
    if (!delConfirm) return
    setDeleting(true)
    try {
      if (delConfirm.type === 'r') {
        await deleteRecurringExpense(delConfirm.id)
        qc.invalidateQueries({ queryKey: ['recurring-expenses'] })
      } else {
        await deleteExpenseLog(delConfirm.id)
        qc.invalidateQueries({ queryKey: ['expense-logs'] })
      }
      toast.success(`"${delConfirm.nama}" berhasil dihapus`)
      setDelConfirm(null)
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : 'Gagal menghapus')
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="w-full px-4 py-6 sm:px-6 lg:px-8 space-y-5">
      <div className="fade-up">
        <h1 className="font-display text-3xl text-ink">Pengeluaran</h1>
      </div>

      <div className="flex flex-wrap gap-1 border-b border-border fade-up-1">
        {([['log', 'Pencatatan Bulanan'], ['rutin', 'Pengeluaran Rutin']] as const).map(([key, label]) => (
          <button
            key={key}
            onClick={() => setTab(key)}
            className={`px-4 py-2.5 text-sm transition-colors -mb-px border-b-2 ${
              tab === key ? 'text-accent border-accent font-medium' : 'text-ink-2 border-transparent hover:text-ink'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'log' && (
        <div className="space-y-4 fade-up">
          <div className="flex flex-wrap items-center gap-3">
            <select
              value={bulan}
              onChange={e => handleChangeBulan(e.target.value)}
              className="px-3 py-2 text-sm bg-bg-2 border border-border-2 text-ink rounded-[10px] cursor-pointer"
            >
              <option value="all">Semua periode</option>
              {monthOptions.map(m => (
                <option key={m} value={m}>{bulanLabel(m)}</option>
              ))}
            </select>

            {!isAllPeriods && (
              <>
                <Button variant="outline" loading={generating} onClick={handleGenerate}>
                  Generate dari rutin
                </Button>
                {genMsg && (
                  <span className={`text-xs ${genMsg.ok ? 'text-success' : 'text-danger'}`}>
                    {genMsg.text}
                  </span>
                )}
              </>
            )}

            {isAllPeriods && (
              <span className="text-xs text-ink-3 px-3 py-2 bg-bg-2 border border-border rounded-[10px]">
                Pilih bulan tertentu untuk menambah atau mengedit pengeluaran
              </span>
            )}
          </div>

          {isAllPeriods && (
            lLoading ? (
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                {Array.from({ length: 4 }).map((_, i) => (
                  <div key={i} className="h-24 bg-bg-2 border border-border rounded-[10px] animate-pulse" />
                ))}
              </div>
            ) : (
              <AllPeriodsView
                logs={logs}
                onSelectBulan={b => handleChangeBulan(b)}
              />
            )
          )}

          {!isAllPeriods && (
            <>
              {logs.length > 0 && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  <div className="bg-bg-2 border border-border rounded-[10px] p-3.5">
                    <div className="text-[11px] text-ink-3 mb-1">Total pengeluaran</div>
                    <div className="text-lg font-medium text-danger">{fmtRp(totalLogs)}</div>
                    <div className="text-[11px] text-ink-3 mt-0.5">{logs.length} item</div>
                  </div>
                  {Object.entries(byKat).map(([kat, total]) => (
                    <div key={kat} className="bg-bg-2 border border-border rounded-[10px] p-3.5">
                      <div className="text-[11px] text-ink-3 mb-1">
                        {KAT_LABEL[kat as keyof typeof KAT_LABEL] ?? kat}
                      </div>
                      <div className="text-lg font-medium text-ink">{fmtRp(total)}</div>
                      <div className="text-[11px] text-ink-3 mt-0.5">
                        {logs.filter(l => l.kategori === kat).length} item
                      </div>
                    </div>
                  ))}
                </div>
              )}

              <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
                <Card>
                  <CardHeader>
                    <span className="text-sm font-medium text-ink">
                      {lEdit !== null ? 'Edit Pengeluaran' : 'Tambah Pengeluaran'}
                    </span>
                  </CardHeader>
                  <CardBody className="space-y-3.5">
                    <div>
                      <Input
                        label="Nama / keterangan *"
                        placeholder="Plastik bungkus, Kertas resi…"
                        value={lForm.nama}
                        onChange={e => { setLForm(f => ({ ...f, nama: e.target.value })); setLErrors(p => ({ ...p, nama: '' })) }}
                        className={lErrors.nama ? 'border-danger ring-1 ring-danger' : ''}
                      />
                      {lErrors.nama && <p className="text-xs text-danger mt-1">{lErrors.nama}</p>}
                    </div>

                    <div>
                      <label className="text-[11px] font-medium text-ink-3 block mb-1.5">Kategori</label>
                      <select
                        value={lForm.kategori}
                        onChange={e => setLForm(f => ({ ...f, kategori: e.target.value as KategoriType }))}
                        className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[10px]"
                      >
                        {KATEGORI.map(k => <option key={k} value={k}>{KAT_LABEL[k]}</option>)}
                      </select>
                    </div>

                    <div>
                      <Input
                        label="Nominal (Rp) *"
                        type="number"
                        placeholder="150000"
                        value={lForm.nominal || ''}
                        onChange={e => { setLForm(f => ({ ...f, nominal: parseFloat(e.target.value) || 0 })); setLErrors(p => ({ ...p, nominal: '' })) }}
                        className={lErrors.nominal ? 'border-danger ring-1 ring-danger' : ''}
                      />
                      {lErrors.nominal && <p className="text-xs text-danger mt-1">{lErrors.nominal}</p>}
                    </div>

                    <div>
                      <Input
                        label="Tanggal"
                        type="date"
                        value={lForm.tanggal}
                        onChange={e => {
                          const tanggal = e.target.value
                          setLForm(f => ({ ...f, tanggal, bulan: getBulanFromTanggal(tanggal) ?? f.bulan }))
                        }}
                      />
                      <div className="mt-1.5 rounded-lg border border-border bg-bg-3 px-3 py-2 text-xs text-ink-3 leading-relaxed">
                        {lForm.tanggal ? (
                          <>
                            Masuk ke bulan <span className="font-medium text-ink-2">{safeBulanLabel(bulanTujuanLog)}</span>.
                            {isTanggalBedaDenganFilter && (
                              <> Tampilan akan pindah ke bulan tersebut setelah disimpan.</>
                            )}
                          </>
                        ) : (
                          <>Kosong → masuk ke bulan filter: <span className="font-medium text-ink-2">{safeBulanLabel(bulan)}</span>.</>
                        )}
                      </div>
                    </div>

                    <Input
                      label="Catatan"
                      placeholder="opsional"
                      value={lForm.catatan}
                      onChange={e => setLForm(f => ({ ...f, catatan: e.target.value }))}
                    />

                    <div className="flex gap-2">
                      <Button size="lg" loading={lSaving} onClick={saveLog} className="flex-1">
                        {lEdit !== null ? 'Perbarui' : 'Simpan'}
                      </Button>
                      {lEdit !== null && (
                        <button
                          onClick={() => { setLEdit(null); setLForm(createEmptyLogForm(bulan)); setLMsg(null) }}
                          className="px-4 py-2 text-sm border border-border rounded-[10px] text-ink-2 hover:bg-bg-3 transition-colors"
                        >
                          Batal
                        </button>
                      )}
                    </div>
                    {lMsg && <FeedbackMsg msg={lMsg} />}
                  </CardBody>
                </Card>

                <div className="xl:col-span-2">
                  <Card>
                    <CardHeader>
                      <div className="flex items-center justify-between w-full gap-3">
                        <span className="text-sm font-medium text-ink">
                          Log Pengeluaran, {bulanLabel(bulan)}
                          <span className="ml-1.5 text-ink-3 font-normal">({logs.length} item)</span>
                        </span>
                        <button
                          onClick={() =>
                            exportToXlsx(
                              logs,
                              [
                                { key: 'bulan', label: 'Bulan' },
                                { key: 'tanggal', label: 'Tanggal', fmt: v => v ?? '-' },
                                { key: 'nama', label: 'Nama / Keterangan' },
                                { key: 'kategori', label: 'Kategori' },
                                { key: 'nominal', label: 'Nominal (Rp)', fmt: fmtExcelRp },
                                { key: 'sumber', label: 'Sumber' },
                                { key: 'catatan', label: 'Catatan', fmt: v => v ?? '' },
                              ],
                              makeFilename('pengeluaran', bulan),
                              `Pengeluaran ${bulanLabel(bulan)}`,
                            )
                          }
                          disabled={logs.length === 0}
                          className="shrink-0 flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-lg border border-border bg-bg-3 text-ink-2 hover:text-ink hover:border-border-2 transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
                        >
                          <span>↓</span> Export Excel
                        </button>
                      </div>
                    </CardHeader>

                    <div className="overflow-x-auto">
                      <table className="kartu-hp w-full min-w-[560px] text-sm border-collapse">
                        <thead>
                          <tr>
                            {['Nama', 'Kategori', 'Nominal', 'Tgl', 'Sumber', ''].map((h, i) => (
                              <th
                                key={i}
                                className={`px-4 py-2.5 text-[11px] font-medium text-ink-3 border-b border-border ${
                                  i === 2 ? 'text-right' : i === 5 ? 'w-16' : 'text-left'
                                }`}
                              >
                                {h}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {lLoading ? (
                            Array.from({ length: 4 }).map((_, i) => (
                              <tr key={i} className="border-b border-border">
                                {Array.from({ length: 6 }).map((__, j) => (
                                  <td key={j} className="px-4 py-3"><div className="h-3 bg-bg-3 rounded animate-pulse w-3/4" /></td>
                                ))}
                              </tr>
                            ))
                          ) : logs.length === 0 ? (
                            <tr>
                              <td colSpan={6} className="py-10 text-center text-sm text-ink-3">
                                Belum ada pengeluaran, tambah manual atau klik "Generate dari rutin"
                              </td>
                            </tr>
                          ) : (
                            logPagination.paged.map((l, i) => (
                              <tr key={l.id} className={`border-b border-border group ${i % 2 ? 'bg-bg/50' : ''}`}>
                                <td className="px-4 py-3 font-medium text-ink">{l.nama}</td>
                                <td className="px-4 py-3"><KatBadge kat={l.kategori} /></td>
                                <td className="px-4 py-3 text-right font-medium text-danger tabular-nums">{fmtRp(l.nominal)}</td>
                                <td className="px-4 py-3 text-ink-3 whitespace-nowrap">{l.tanggal ? l.tanggal.slice(5) : '—'}</td>
                                <td className="px-4 py-3">
                                  <span className={`text-[11px] px-1.5 py-0.5 rounded ${l.sumber === 'recurring' ? 'bg-accent/10 text-accent' : 'bg-bg-3 text-ink-3'}`}>
                                    {l.sumber === 'recurring' ? 'Rutin' : 'Manual'}
                                  </span>
                                </td>
                                <td className="px-3 py-3">
                                  <div className="flex gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                                    <button onClick={() => editLog(l)} className="p-1 text-ink-3 hover:text-accent rounded" title="Edit"><IkonPencil size={14} strokeWidth={1.5} /></button>
                                    <button onClick={() => setDelConfirm({ type: 'l', id: l.id, nama: l.nama })} className="p-1 text-ink-3 hover:text-danger rounded" title="Hapus"><IkonTrash2 size={14} strokeWidth={1.5} /></button>
                                  </div>
                                </td>
                              </tr>
                            ))
                          )}
                        </tbody>
                        {logs.length > 0 && (
                          <tfoot>
                            <tr className="border-t-2 border-border bg-bg-2">
                              <td colSpan={2} className="px-4 py-3 text-sm font-medium text-ink">Total</td>
                              <td className="px-4 py-3 text-right font-medium text-danger tabular-nums">{fmtRp(totalLogs)}</td>
                              <td colSpan={3} />
                            </tr>
                          </tfoot>
                        )}
                      </table>
                    </div>
                    <Pagination
                      page={logPagination.page}
                      totalPages={logPagination.totalPages}
                      pageSize={logPagination.pageSize}
                      totalItems={logPagination.totalItems}
                      startIdx={logPagination.startIdx}
                      endIdx={logPagination.endIdx}
                      onPageChange={logPagination.goTo}
                      onPageSizeChange={logPagination.changePageSize}
                    />
                  </Card>
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {tab === 'rutin' && (
        <div className="space-y-4 fade-up">
          <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
            <Card>
              <CardHeader>
                <span className="text-sm font-medium text-ink">
                  {rEdit !== null ? 'Edit Pengeluaran Rutin' : 'Tambah Pengeluaran Rutin'}
                </span>
              </CardHeader>
              <CardBody className="space-y-3.5">
                <div className="p-3 bg-accent/5 border border-accent/20 rounded-lg text-xs text-ink-2 leading-relaxed">
                  Pengeluaran rutin adalah template, setiap bulan perlu di-generate ke tab "Pencatatan Bulanan" menggunakan tombol <strong>"Generate dari rutin"</strong>.
                </div>

                <div>
                  <Input
                    label="Nama *"
                    placeholder="Gaji Andi, Gaji Siti…"
                    value={rForm.nama}
                    onChange={e => { setRForm(f => ({ ...f, nama: e.target.value })); setRErrors(p => ({ ...p, nama: '' })) }}
                    className={rErrors.nama ? 'border-danger ring-1 ring-danger' : ''}
                  />
                  {rErrors.nama && <p className="text-xs text-danger mt-1">{rErrors.nama}</p>}
                </div>

                <div>
                  <label className="text-[11px] font-medium text-ink-3 block mb-1.5">Kategori</label>
                  <select
                    value={rForm.kategori}
                    onChange={e => setRForm(f => ({ ...f, kategori: e.target.value as KategoriType }))}
                    className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[10px]"
                  >
                    {KATEGORI.map(k => <option key={k} value={k}>{KAT_LABEL[k]}</option>)}
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-medium text-ink-2 mb-1.5">Dasar biaya</label>
                  <select value={rForm.dasar} onChange={e => setRForm(f => ({ ...f, dasar: e.target.value as RecurringForm['dasar'] }))}
                    className="w-full px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-base text-ink">
                    <option value="bulanan">Tetap per bulan</option>
                    <option value="per_paket">Per paket terkirim (kemasan)</option>
                  </select>
                </div>

                {rForm.dasar === 'per_paket' ? (<>
                <div className="grid grid-cols-2 gap-3">
                  <Input label="Harga satu pak (Rp) *" type="number" placeholder="54000" value={rForm.harga_pak ?? ''}
                    onChange={e => setRForm(f => ({ ...f, harga_pak: parseFloat(e.target.value) || null }))} />
                  <Input label="Isi per pak (pcs) *" type="number" placeholder="100" value={rForm.isi_pak ?? ''}
                    onChange={e => setRForm(f => ({ ...f, isi_pak: parseInt(e.target.value) || null }))} />
                  <Input label="Untuk paket berisi minimal (barang)" type="number" placeholder="1" value={rForm.qty_min ?? ''}
                    onChange={e => setRForm(f => ({ ...f, qty_min: e.target.value ? parseInt(e.target.value) : null }))} />
                  <Input label="Maksimal (kosong = tanpa batas)" type="number" placeholder="1" value={rForm.qty_max ?? ''}
                    onChange={e => setRForm(f => ({ ...f, qty_max: e.target.value ? parseInt(e.target.value) : null }))} />
                </div>
                <Input label="Cadangan rusak atau salah packing (%)" type="number" placeholder="5" value={rForm.rusak_pct}
                  onChange={e => setRForm(f => ({ ...f, rusak_pct: parseFloat(e.target.value) || 0 }))} />
                {rForm.harga_pak && rForm.isi_pak ? (
                  <p className="text-xs text-ink-3">Rp{Math.round(rForm.harga_pak / rForm.isi_pak).toLocaleString('id-ID')} per kantong, dihitung otomatis dari paket yang dikirim tiap bulan.</p>
                ) : null}
                {rErrors.nominal && <p className="text-xs text-danger">{rErrors.nominal}</p>}
                </>) : (<>
                <div>
                  <Input
                    label="Nominal per bulan (Rp) *"
                    type="number"
                    placeholder="2000000"
                    value={rForm.nominal || ''}
                    onChange={e => { setRForm(f => ({ ...f, nominal: parseFloat(e.target.value) || 0 })); setRErrors(p => ({ ...p, nominal: '' })) }}
                    className={rErrors.nominal ? 'border-danger ring-1 ring-danger' : ''}
                  />
                  {rErrors.nominal && <p className="text-xs text-danger mt-1">{rErrors.nominal}</p>}
                </div>

                <div>
                  <Input
                    label="Tanggal potong (1–31, kosong = manual)"
                    type="number"
                    placeholder="25"
                    min={1}
                    max={31}
                    value={rForm.tanggal_potong ?? ''}
                    onChange={e => { setRForm(f => ({ ...f, tanggal_potong: e.target.value ? parseInt(e.target.value) : null })); setRErrors(p => ({ ...p, tanggal_potong: '' })) }}
                    className={rErrors.tanggal_potong ? 'border-danger ring-1 ring-danger' : ''}
                  />
                  {rErrors.tanggal_potong && <p className="text-xs text-danger mt-1">{rErrors.tanggal_potong}</p>}
                </div>
                </>)}

                <Input
                  label="Catatan"
                  placeholder="opsional"
                  value={rForm.catatan}
                  onChange={e => setRForm(f => ({ ...f, catatan: e.target.value }))}
                />

                <div className="flex gap-2">
                  <Button size="lg" loading={rSaving} onClick={saveRecurring} className="flex-1">
                    {rEdit !== null ? 'Perbarui' : 'Simpan'}
                  </Button>
                  {rEdit !== null && (
                    <button
                      onClick={() => { setREdit(null); setRForm(createEmptyRecurringForm()); setRMsg(null) }}
                      className="px-4 py-2 text-sm border border-border rounded-[10px] text-ink-2 hover:bg-bg-3 transition-colors"
                    >
                      Batal
                    </button>
                  )}
                </div>
                {rMsg && <FeedbackMsg msg={rMsg} />}
              </CardBody>
            </Card>

            <div className="xl:col-span-2">
              <Card>
                <CardHeader>
                  <span className="text-sm font-medium text-ink">
                    Daftar Pengeluaran Rutin
                    <span className="ml-1.5 text-ink-3 font-normal">
                      ({recurring.length} item · total tetap {fmtRp(recurring.filter(r => r.aktif && r.dasar !== 'per_paket').reduce((s, r) => s + r.nominal, 0))}/bln)
                    </span>
                  </span>
                </CardHeader>
                <div className="overflow-x-auto">
                  <table className="kartu-hp w-full min-w-[560px] text-sm border-collapse">
                    <thead>
                      <tr>
                        {['Nama', 'Kategori', 'Nominal/bulan', 'Tgl potong', 'Status', ''].map((h, i) => (
                          <th key={i} className={`px-4 py-2.5 text-[11px] font-medium text-ink-3 border-b border-border ${i === 2 ? 'text-right' : i === 5 ? 'w-16' : 'text-left'}`}>
                            {h}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {rLoading ? (
                        Array.from({ length: 3 }).map((_, i) => (
                          <tr key={i} className="border-b border-border">
                            {Array.from({ length: 6 }).map((__, j) => (
                              <td key={j} className="px-4 py-3"><div className="h-3 bg-bg-3 rounded animate-pulse w-3/4" /></td>
                            ))}
                          </tr>
                        ))
                      ) : recurring.length === 0 ? (
                        <tr><td colSpan={6} className="py-10 text-center text-sm text-ink-3">Belum ada pengeluaran rutin</td></tr>
                      ) : (
                        recurring.map((r, i) => (
                          <tr key={r.id} className={`border-b border-border group ${i % 2 ? 'bg-bg/50' : ''} ${!r.aktif ? 'opacity-50' : ''}`}>
                            <td className="px-4 py-3 font-medium text-ink">{r.nama}</td>
                            <td className="px-4 py-3"><KatBadge kat={r.kategori} /></td>
                            <td className="px-4 py-3 text-right font-medium text-ink tabular-nums">{r.dasar === 'per_paket' ? `${fmtRp(r.nominal)}/paket` : fmtRp(r.nominal)}</td>
                            <td className="px-4 py-3 text-ink-3 text-center">{r.dasar === 'per_paket' ? `${r.qty_min ?? 1}${r.qty_max ? `-${r.qty_max}` : '+'} barang, rusak ${r.rusak_pct ?? 0}%` : r.tanggal_potong ? `Tgl ${r.tanggal_potong}` : '-'}</td>
                            <td className="px-4 py-3">
                              <button
                                onClick={() => handleToggleR(r.id)}
                                className={`text-[11px] font-medium px-2.5 py-1 rounded-[6px] transition-colors ${r.aktif ? 'bg-success-bg text-success hover:bg-danger-bg hover:text-danger' : 'bg-danger-bg text-danger hover:bg-success-bg hover:text-success'}`}
                              >
                                {r.aktif ? 'Aktif' : 'Nonaktif'}
                              </button>
                            </td>
                            <td className="px-3 py-3">
                              <div className="flex gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                                <button onClick={() => editRecurring(r)} className="p-1 text-ink-3 hover:text-accent rounded" title="Edit"><IkonPencil size={14} strokeWidth={1.5} /></button>
                                <button onClick={() => setDelConfirm({ type: 'r', id: r.id, nama: r.nama })} className="p-1 text-ink-3 hover:text-danger rounded"><IkonTrash2 size={14} strokeWidth={1.5} /></button>
                              </div>
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </Card>
            </div>
          </div>
        </div>
      )}

      {delConfirm && (
        <Lapisan className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40 backdrop-blur-sm">
          <div className="bg-bg w-full max-w-sm rounded-2xl shadow-2xl border border-border p-6 space-y-4">
            <div className="flex items-start gap-3">
              <IkonAlertTriangle size={20} strokeWidth={1.5} className="mt-0.5 shrink-0 text-warning" />
              <div>
                <p className="font-medium text-ink">Hapus pengeluaran?</p>
                <p className="text-sm text-ink-2 mt-1"><strong>{delConfirm.nama}</strong> akan dihapus permanen.</p>
              </div>
            </div>
            <div className="flex gap-2">
              <button onClick={() => setDelConfirm(null)} disabled={deleting} className="flex-1 px-4 py-2.5 text-sm rounded-xl border border-border text-ink-2 hover:bg-bg-3 transition-colors disabled:opacity-50">
                Batal
              </button>
              <button onClick={handleDelete} disabled={deleting} className="flex-1 px-4 py-2.5 text-sm rounded-xl bg-danger text-white font-medium hover:bg-danger/90 transition-colors disabled:opacity-60 flex items-center justify-center gap-2">
                {deleting && <span className="w-4 h-4 border-2 border-white/40 border-t-white rounded-full animate-spin" />}
                {deleting ? 'Menghapus…' : 'Ya, Hapus'}
              </button>
            </div>
          </div>
        </Lapisan>
      )}
    </div>
  )
}
