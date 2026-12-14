import { Lightbulb as IkonLightbulb, AlertTriangle as IkonAlertTriangle } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import LipatHP from '@/components/LipatHP'
import { Link } from 'react-router-dom'
import FileDropzone from '@/components/FileDropzone'
import PipelineStatus from '@/components/PipelineStatus'
import PipelineValidationNotes from '@/components/PipelineValidationNotes'
import PipelineRunHistory from '@/components/PipelineRunHistory'
import { Button } from '@/components/ui'
import { usePipelineStore } from '@/store/pipelineStore'
import {
  uploadPesanan,
  uploadIncome,
  runPipelineAsync,
  runReconcile,
  recalculateProfit,
} from '@/api'
import { bulanLabel, getLast6Months } from '@/utils/formatters'
import { MARKETPLACES } from '@/config/marketplace'
import type { NewSkuItem } from '@/types'
import { useAuthStore } from '@/store/authStore'
import type { PipelineStep } from '@/types'

const MONTHS = getLast6Months()

const MARKETPLACE_HINTS: Record<string, { pesanan: string; income: string }> = {
  tiktok: {
    pesanan: '.xlsx atau .csv dari TikTok Seller Center',
    income:  '.xlsx dari TikTok Seller Center (tab Income)',
  },
  shopee: {
    pesanan: '.xlsx dari Shopee Seller Center (My Orders → Export)',
    income:  '.xlsx dari Shopee Seller Center (Finance → My Income)',
  },
}

type PipelineJobDonePayload = {
  job_id: string
  status: 'success' | 'error'
  result?: {
    success: boolean
    steps: PipelineStep[]
    errors: string[]
    summary: Record<string, unknown>
  } | null
  summary?: Record<string, unknown>
  errors?: string[]
}

export default function Upload() {
  const store = usePipelineStore()
  const queryClient = useQueryClient()
  const { token } = useAuthStore()

  const [uploading, setUploading] = useState({
    pesanan: false,
    income: false,
    reconcile: false,
  })

  const [showPipelineDetail, setShowPipelineDetail] = useState(false)

  const [reconcileFile, setReconcileFile] = useState<File | null>(null)
  const [reconcileFilepath, setReconcileFilepath] = useState<string | null>(null)
  const [reconcileUploadError, setReconcileUploadError] = useState<string | null>(null)
  const [reconcileStatus, setReconcileStatus] = useState<'idle' | 'running' | 'done' | 'error'>('idle')
  const [reconcileSteps, setReconcileSteps] = useState<PipelineStep[]>([])
  const [reconcileErrors, setReconcileErrors] = useState<string[]>([])
  const [reconcileSummary, setReconcileSummary] = useState<Record<string, unknown> | null>(null)

  const handlePesanan = async (file: File) => {
    store.setPesananFile(file)
    store.setPesananFilepath(null)

    setUploading(prev => ({ ...prev, pesanan: true }))

    try {
      const res = await uploadPesanan(file, store.marketplace)
      store.setPesananFilepath(res.data.filepath)
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Upload gagal'
      store.setErrors([`Upload pesanan gagal: ${msg}`])
    } finally {
      setUploading(prev => ({ ...prev, pesanan: false }))
    }
  }

  const handleIncome = async (file: File) => {
    store.setIncomeFile(file)
    store.setIncomeFilepath(null)

    setUploading(prev => ({ ...prev, income: true }))

    try {
      const res = await uploadIncome(file, store.marketplace)
      store.setIncomeFilepath(res.data.filepath)
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Upload gagal'
      store.setErrors([`Upload income gagal: ${msg}`])
    } finally {
      setUploading(prev => ({ ...prev, income: false }))
    }
  }

  const handleRun = async () => {
    if (!store.pesananFilepath || !store.incomeFilepath || !store.periode) return

    store.setStatus('running')
    store.setSteps([])
    store.setErrors([])
    store.setSummary(null)

    setShowPipelineDetail(true)

    let source: EventSource | null = null
    let finished = false

    const stepsBuffer: PipelineStep[] = []

    try {
      const res = await runPipelineAsync(
        store.pesananFilepath,
        store.incomeFilepath,
        store.marketplace,
        store.periode,
      )

      const jobId = res.data.job_id as string
      // History polls only while a run is in progress — show the new run (and start that polling) now.
      queryClient.invalidateQueries({ queryKey: ['pipeline-runs'] })
      const streamUrl = res.data.stream_url as string | undefined

      if (!jobId) {
        throw new Error('Job ID tidak ditemukan dari response backend')
      }

      const baseSseUrl = streamUrl
        ? `/api${streamUrl}`
        : `/api/pipeline/jobs/${jobId}/stream`
      const sseUrl = token ? `${baseSseUrl}?token=${encodeURIComponent(token)}` : baseSseUrl

      source = new EventSource(sseUrl)

      source.addEventListener('step', event => {
        const step = JSON.parse((event as MessageEvent).data) as PipelineStep

        upsertStep(stepsBuffer, step)
        store.setSteps([...stepsBuffer])
      })

      source.addEventListener('status', event => {
        const data = JSON.parse((event as MessageEvent).data) as {
          status: 'queued' | 'running' | 'success' | 'error'
          errors?: string[]
        }

        if (data.status === 'error') {
          store.setErrors(data.errors ?? ['Pipeline gagal'])
          store.setStatus('error')
        }
      })

      source.addEventListener('done', event => {
        finished = true

        const data = JSON.parse((event as MessageEvent).data) as PipelineJobDonePayload

        const finalStepsRaw = data.result?.steps?.length
          ? data.result.steps
          : stepsBuffer

        const finalSteps = compactSteps(finalStepsRaw)
        const errors = data.result?.errors ?? data.errors ?? []
        const summary = data.result?.summary ?? data.summary ?? null

        store.setSteps(finalSteps)
        store.setErrors(errors)
        store.setSummary(summary)
        store.setStatus(data.status === 'success' ? 'done' : 'error')

        setShowPipelineDetail(false)

        source?.close()
      })

      source.onerror = () => {
        if (finished) return

        store.setErrors([
          'Koneksi progress SSE terputus. Cek status job di backend atau jalankan ulang jika data belum masuk.',
        ])
        store.setStatus('error')
        setShowPipelineDetail(true)
        source?.close()
      }
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Error'

      store.setErrors([`Pipeline error: ${msg}`])
      store.setStatus('error')
      setShowPipelineDetail(true)

      if (source) {
        source.close()
      }
    }
  }

  const handleReconcileUpload = async (file: File) => {
    setReconcileFile(file)
    setReconcileFilepath(null)
    setReconcileUploadError(null)

    setUploading(prev => ({ ...prev, reconcile: true }))

    try {
      const res = await uploadIncome(file, store.marketplace)
      setReconcileFilepath(res.data.filepath)
    } catch (e: unknown) {
      const axiosDetail = (e as { response?: { data?: unknown } })?.response?.data
      let msg: string
      if (Array.isArray(axiosDetail)) {
        msg = axiosDetail.join('; ')
      } else if (typeof axiosDetail === 'string') {
        msg = axiosDetail
      } else if (typeof axiosDetail === 'object' && axiosDetail !== null && 'detail' in axiosDetail) {
        const detail = (axiosDetail as { detail: unknown }).detail
        msg = Array.isArray(detail) ? detail.join('; ') : String(detail)
      } else {
        msg = e instanceof Error ? e.message : 'Upload gagal'
      }
      setReconcileUploadError(msg)
    } finally {
      setUploading(prev => ({ ...prev, reconcile: false }))
    }
  }

  const [recalcStatus, setRecalcStatus] = useState<'idle' | 'running' | 'done' | 'error'>('idle')
  const [recalcSteps, setRecalcSteps] = useState<PipelineStep[]>([])
  const [recalcErrors, setRecalcErrors] = useState<string[]>([])
  const [recalcSummary, setRecalcSummary] = useState<Record<string, unknown> | null>(null)
  const [recalcBulan, setRecalcBulan] = useState('')
  const [recalcMarketplace, setRecalcMarketplace] = useState('')

  const handleRecalculate = async () => {
    setRecalcStatus('running')
    setRecalcSteps([])
    setRecalcErrors([])
    setRecalcSummary(null)

    try {
      const res = await recalculateProfit(
        recalcBulan || undefined,
        recalcMarketplace || undefined,
      )
      setRecalcSteps(compactSteps(res.data.steps ?? []))
      setRecalcErrors(res.data.errors ?? [])
      setRecalcSummary(res.data.summary as Record<string, unknown>)
      setRecalcStatus(res.data.success ? 'done' : 'error')
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Error'
      setRecalcErrors([`Recalculate error: ${msg}`])
      setRecalcStatus('error')
    }
  }

  const handleReconcile = async () => {
    if (!reconcileFilepath) return

    setReconcileStatus('running')
    setReconcileSteps([])
    setReconcileErrors([])
    setReconcileSummary(null)

    try {
      const res = await runReconcile(reconcileFilepath, store.marketplace)

      setReconcileSteps(compactSteps(res.data.steps ?? []))
      setReconcileErrors(res.data.errors ?? [])
      setReconcileSummary(res.data.summary as Record<string, unknown>)
      setReconcileStatus(res.data.success ? 'done' : 'error')
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Error'

      setReconcileErrors([`Reconcile error: ${msg}`])
      setReconcileStatus('error')
    }
  }

  const canRun = Boolean(
    store.pesananFilepath &&
      store.incomeFilepath &&
      store.periode &&
      store.status !== 'running',
  )

  const canReconcile = Boolean(
    reconcileFilepath &&
      reconcileStatus !== 'running',
  )

  const latestStepWithMeta = [...store.steps]
    .reverse()
    .find(step => step.meta?.elapsed_seconds !== undefined || step.meta?.eta_seconds !== undefined)

  const elapsedSeconds = latestStepWithMeta?.meta?.elapsed_seconds
  const etaSeconds = latestStepWithMeta?.meta?.eta_seconds

  const pipelineProgress = (() => {
    if (store.status === 'done') return 100

    const maxProgressFromSteps = store.steps.reduce((max, step) => {
      const value = Number(step.progress ?? 0)
      return value > max ? value : max
    }, 0)

    if (maxProgressFromSteps > 0) return maxProgressFromSteps

    if (store.status === 'running') {
      return Math.min(95, Math.max(3, store.steps.length * 10))
    }

    return 0
  })()

  return (
    <div className="w-full max-w-none px-4 py-6 sm:px-6 lg:px-8 space-y-4">
      <div className="fade-up mb-6">
        <h1 className="font-display text-3xl text-ink">Upload Data</h1>
      </div>

      <Section number="1" title="Pengaturan" className="fade-up-1">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
          <div>
            <label className="text-[11px] font-medium text-ink-3 block mb-1.5">
              Marketplace
            </label>
            <select
              value={store.marketplace}
              onChange={e => store.setMarketplace(e.target.value)}
              className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[10px]"
            >
              {MARKETPLACES.map(m => (
                <option key={m.value} value={m.value}>{m.label}</option>
              ))}
            </select>
          </div>

          <div>
            <label className="text-[11px] font-medium text-ink-3 block mb-1.5">
              Periode
            </label>
            <select
              value={store.periode}
              onChange={e => store.setPeriode(e.target.value)}
              className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[10px]"
            >
              <option value="">— pilih bulan —</option>
              {MONTHS.map(month => (
                <option key={month} value={month}>
                  {bulanLabel(month)}
                </option>
              ))}
            </select>
          </div>
        </div>
      </Section>

      <Section number="2" title="Upload File" className="fade-up-2">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
          <div className="space-y-1.5">
            <label className="text-[11px] font-medium text-ink-3 block">
              File Pesanan
            </label>

            <FileDropzone
              label="Drag atau klik upload"
              hint={MARKETPLACE_HINTS[store.marketplace]?.pesanan ?? '.xlsx atau .csv'}
              accept=".xlsx,.xls,.csv"
              file={store.pesananFile}
              onFile={handlePesanan}
              disabled={uploading.pesanan}
            />

            <StatusDot loading={uploading.pesanan} ready={Boolean(store.pesananFilepath)} />
          </div>

          <div className="space-y-1.5">
            <label className="text-[11px] font-medium text-ink-3 block">
              File Income
            </label>

            <FileDropzone
              label="Drag atau klik upload"
              hint={MARKETPLACE_HINTS[store.marketplace]?.income ?? '.xlsx'}
              accept=".xlsx,.xls"
              file={store.incomeFile}
              onFile={handleIncome}
              disabled={uploading.income}
            />

            <StatusDot loading={uploading.income} ready={Boolean(store.incomeFilepath)} />
          </div>
        </div>
      </Section>

      <Section number="3" title="Jalankan Pipeline" className="fade-up-3">
        <Button
          size="lg"
          loading={store.status === 'running'}
          disabled={!canRun}
          onClick={handleRun}
        >
          {store.status === 'done' ? 'Selesai, jalankan lagi?' : 'Proses pipeline'}
        </Button>

        {!store.periode && (
          <p className="text-xs text-ink-3 text-center mt-2">
            Pilih periode dulu sebelum proses
          </p>
        )}
      </Section>

      {(store.steps.length > 0 || store.status === 'running') && (
        <div className="fade-up space-y-3">
          <ProgressBar
            progress={pipelineProgress}
            status={store.status}
            elapsedSeconds={elapsedSeconds}
            etaSeconds={etaSeconds}
          />

          {store.status === 'done' && (
            <div className="rounded-[10px] border border-success/30 bg-success-bg p-4">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <div className="text-sm font-medium text-success">
                    Pipeline berhasil
                  </div>
                  <div className="mt-1 text-xs text-ink-3">
                    Data berhasil diproses. Detail teknis disembunyikan agar tampilan tidak terlalu ramai.
                  </div>
                </div>

                <button
                  type="button"
                  onClick={() => setShowPipelineDetail(value => !value)}
                  className="rounded-[10px] border border-success/30 bg-bg-2 px-3 py-2 text-xs font-medium text-success hover:bg-success-bg"
                >
                  {showPipelineDetail ? 'Sembunyikan detail proses' : 'Lihat detail proses'}
                </button>
              </div>
            </div>
          )}

          {(store.status === 'running' || store.status === 'error' || showPipelineDetail) && (
            <PipelineStatus
              steps={store.steps}
              status={store.status}
              errors={store.errors}
            />
          )}

          <PipelineValidationNotes steps={store.steps} />
        </div>
      )}

      {store.summary && store.status === 'done' && (
        <div className="p-5 bg-success-bg border border-success/30 rounded-[10px] fade-up space-y-3">
          <div className="font-medium text-success">Ringkasan Pipeline</div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5 gap-3">
            {([
              ['Total transaksi', 'total_transaksi'],
              ['Profit dihitung', 'profit_terhitung'],
              ['Pending settlement', 'pending_settlement'],
              ['Fake order', 'jumlah_fake_order'],
              ['Fake item', 'jumlah_fake_item'],
            ] as [string, string][]).map(([label, key]) => (
              <div key={key} className="rounded-[10px] border border-success/20 bg-bg-2 p-3">
                <div className="text-[11px] text-ink-3 mb-0.5">{label}</div>
                <div className="font-medium text-ink">
                  {String(store.summary?.[key] ?? '—')}
                </div>
              </div>
            ))}
          </div>

          {(() => {
            const newSkuCount = Number(store.summary?.new_sku_count ?? 0)
            const newSkus = (store.summary?.new_skus ?? []) as NewSkuItem[]
            if (newSkuCount <= 0) return null
            return (
              <div className="rounded-[10px] border border-warning/30 bg-warning-bg/50 p-3.5">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex-1 min-w-0">
                    <div className="text-sm font-medium text-warning mb-1">
                      {newSkuCount} SKU baru terdeteksi tanpa HPP
                    </div>
                    <div className="text-xs text-ink-2 mb-2">
                      SKU berikut sudah ada penjualan tapi belum punya HPP, profit calculation tidak akurat sampai HPP di-input.
                    </div>
                    <details className="text-xs">
                      <summary className="cursor-pointer text-warning hover:underline font-medium">
                        Lihat daftar ({newSkus.length} SKU)
                      </summary>
                      <div className="mt-2 max-h-48 overflow-y-auto bg-bg-2 rounded-[6px] border border-border">
                        <table className="w-full text-xs">
                          <thead className="sticky top-0 bg-bg-3">
                            <tr>
                              <th className="px-2 py-1.5 text-left font-medium text-ink-3 text-[11px]">SKU</th>
                              <th className="px-2 py-1.5 text-left font-medium text-ink-3 text-[11px]">Produk</th>
                              <th className="px-2 py-1.5 text-right font-medium text-ink-3 text-[11px]">Qty</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-border">
                            {newSkus.map((s) => (
                              <tr key={s.seller_sku} className="hover:bg-bg-3/50">
                                <td className="px-2 py-1.5 font-mono text-ink">{s.seller_sku}</td>
                                <td className="px-2 py-1.5 text-ink-2 truncate max-w-[300px]">{s.product_name ?? '—'}</td>
                                <td className="px-2 py-1.5 text-right text-ink-2">{s.total_qty}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </details>
                  </div>
                  <Link
                    to="/master?tab=hpp"
                    className="shrink-0 px-3 py-1.5 bg-warning text-white text-xs font-medium rounded-[6px] hover:opacity-90 transition-opacity self-start"
                  >
                    Tambah HPP →
                  </Link>
                </div>
              </div>
            )
          })()}
        </div>
      )}

      <div className="border-t border-border pt-4 fade-up">
        <div className="mb-3">
          <h2 className="text-base font-medium text-ink">Reconcile Settlement</h2>
          <p className="text-xs text-ink-3 mt-1 leading-relaxed max-w-3xl">
            Untuk order akhir bulan yang income-nya baru muncul di file bulan berikutnya —
            upload file income bulan baru di sini. Sistem akan otomatis mencocokkan dengan
            order yang masih <span className="font-medium text-warning">belum_turun</span> di
            database dan memperbarui laporan profit bulan yang terpengaruh.
          </p>
        </div>

        <Section number="4" title="Upload Income untuk Reconcile">
          <div className="space-y-4">
            <div className="flex gap-2.5 p-3.5 bg-accent/5 border border-accent/20 rounded-[10px]">
              <IkonLightbulb size={16} strokeWidth={1.5} className="shrink-0 mt-0.5 text-accent" />
              <div className="text-xs text-ink-2 leading-relaxed space-y-1">
                <p>
                  <strong>Kapan pakai ini?</strong> Setelah upload pipeline bulan baru, ada order bulan lama yang
                  baru settle. Contoh: upload income Februari → sistem update order Januari yang pending.
                </p>
                <p>
                  <strong>Tidak perlu</strong> upload ulang file pesanan. Cukup file income bulan terbaru.
                </p>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5 items-start">
              <div className="space-y-1.5">
                <label className="text-[11px] font-medium text-ink-3 block">
                  File Income bulan terbaru
                </label>

                <FileDropzone
                  label="Drag atau klik upload"
                  hint={MARKETPLACE_HINTS[store.marketplace]?.income ?? '.xlsx'}
                  accept=".xlsx,.xls"
                  file={reconcileFile}
                  onFile={handleReconcileUpload}
                  disabled={uploading.reconcile}
                />

                <StatusDot loading={uploading.reconcile} ready={Boolean(reconcileFilepath)} />

                {reconcileUploadError && (
                  <div className="mt-2 rounded-[10px] border border-danger/30 bg-danger-bg px-3 py-2.5">
                    <p className="text-xs font-medium text-danger mb-0.5">Upload gagal</p>
                    <p className="text-xs text-ink-2 leading-relaxed">{reconcileUploadError}</p>
                  </div>
                )}
              </div>

              <div className="flex flex-col gap-3 pt-5">
                <Button
                  size="lg"
                  loading={reconcileStatus === 'running'}
                  disabled={!canReconcile}
                  onClick={handleReconcile}
                >
                  {reconcileStatus === 'done'
                    ? 'Selesai, jalankan lagi?'
                    : 'Reconcile settlement'}
                </Button>

                {!reconcileFilepath && (
                  <p className="text-xs text-ink-3 text-center">
                    Upload file income dulu
                  </p>
                )}
              </div>
            </div>

            {(reconcileSteps.length > 0 || reconcileStatus === 'running') && (
              <PipelineStatus
                steps={reconcileSteps}
                status={reconcileStatus}
                errors={reconcileErrors}
              />
            )}

            {reconcileSummary && reconcileStatus === 'done' && (
              <div
                className={`p-4 rounded-[10px] border ${
                  Number(reconcileSummary.reconciled) > 0
                    ? 'bg-success-bg border-success/30'
                    : 'bg-bg-3 border-border'
                }`}
              >
                <div
                  className={`font-medium mb-2 text-sm ${
                    Number(reconcileSummary.reconciled) > 0
                      ? 'text-success'
                      : 'text-ink-2'
                  }`}
                >
                  {Number(reconcileSummary.reconciled) > 0
                    ? 'Reconcile berhasil'
                    : 'Tidak ada order baru yang di-reconcile'}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <div className="text-[11px] text-ink-3 mb-0.5">
                      Order di-reconcile
                    </div>
                    <div className="font-medium text-ink">
                      {String(reconcileSummary.reconciled ?? '—')}
                    </div>
                  </div>

                  {Array.isArray(reconcileSummary.bulan_terpengaruh) &&
                    reconcileSummary.bulan_terpengaruh.length > 0 && (
                      <div>
                        <div className="text-[11px] text-ink-3 mb-0.5">
                          Laporan diperbarui
                        </div>
                        <div className="font-medium text-ink text-sm">
                          {(reconcileSummary.bulan_terpengaruh as string[]).join(', ')}
                        </div>
                      </div>
                    )}
                </div>
              </div>
            )}
          </div>
        </Section>
      </div>

      <div className="border-t border-border pt-4 fade-up">
        <div className="mb-3">
          <h2 className="text-base font-medium text-ink">Recalculate Profit</h2>
          <p className="text-xs text-ink-3 mt-1 leading-relaxed max-w-3xl">
            Hitung ulang laporan profit dari data <code className="font-mono text-[11px] bg-bg-3 px-1 py-0.5 rounded">clean_sales</code> yang
            sudah ada di database, tanpa perlu upload ulang file. Gunakan ini setelah fix rumus kalkulasi
            atau setelah update data HPP.
          </p>
        </div>

        <Section number="5" title="Recalculate Laporan Profit">
          <div className="space-y-4">
            <div className="flex gap-2.5 p-3.5 bg-warning-bg border border-warning/30 rounded-[10px]">
              <IkonAlertTriangle size={16} strokeWidth={1.5} className="shrink-0 mt-0.5 text-warning" />
              <div className="text-xs text-ink-2 leading-relaxed">
                <p>
                  <strong>Gunakan jika:</strong> ada perubahan rumus kalkulasi, update HPP,
                  atau laporan profit tidak sesuai dengan data penjualan yang sudah diupload sebelumnya.
                  Proses ini akan menimpa isi <code className="font-mono text-[11px]">sales_profit_fact</code> untuk
                  bulan yang dipilih.
                </p>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5 items-end">
              <div>
                <label className="text-[11px] font-medium text-ink-3 block mb-1.5">
                  Filter Bulan <span className="normal-case font-normal">(opsional)</span>
                </label>
                <select
                  value={recalcBulan}
                  onChange={e => setRecalcBulan(e.target.value)}
                  className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[10px]"
                  disabled={recalcStatus === 'running'}
                >
                  <option value="">— Semua bulan —</option>
                  {MONTHS.map(m => (
                    <option key={m} value={m}>{bulanLabel(m)}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="text-[11px] font-medium text-ink-3 block mb-1.5">
                  Filter Marketplace <span className="normal-case font-normal">(opsional)</span>
                </label>
                <select
                  value={recalcMarketplace}
                  onChange={e => setRecalcMarketplace(e.target.value)}
                  className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[10px]"
                  disabled={recalcStatus === 'running'}
                >
                  <option value="">— Semua marketplace —</option>
                  {MARKETPLACES.map(m => (
                    <option key={m.value} value={m.value}>{m.label}</option>
                  ))}
                </select>
              </div>

              <Button
                size="lg"
                variant="outline"
                loading={recalcStatus === 'running'}
                disabled={recalcStatus === 'running'}
                onClick={handleRecalculate}
              >
                {recalcStatus === 'done'
                  ? 'Selesai, jalankan lagi?'
                  : '⟳ Recalculate Profit'}
              </Button>
            </div>

            {(recalcSteps.length > 0 || recalcStatus === 'running') && (
              <PipelineStatus
                steps={recalcSteps}
                status={recalcStatus}
                errors={recalcErrors}
              />
            )}

            {recalcSummary && recalcStatus === 'done' && (
              <div className={`p-4 rounded-[10px] border ${
                Number(recalcSummary.bulan_updated) > 0
                  ? 'bg-success-bg border-success/30'
                  : 'bg-bg-3 border-border'
              }`}>
                <div className={`font-medium mb-2 text-sm ${
                  Number(recalcSummary.bulan_updated) > 0 ? 'text-success' : 'text-ink-2'
                }`}>
                  {Number(recalcSummary.bulan_updated) > 0
                    ? `${recalcSummary.bulan_updated} periode profit berhasil diperbarui`
                    : 'Tidak ada data yang diperbarui'}
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                  <div>
                    <div className="text-[11px] text-ink-3 mb-0.5">Kombinasi diproses</div>
                    <div className="font-medium text-ink">{String(recalcSummary.pairs_processed ?? '—')}</div>
                  </div>
                  <div>
                    <div className="text-[11px] text-ink-3 mb-0.5">Periode diperbarui</div>
                    <div className="font-medium text-ink">{String(recalcSummary.bulan_updated ?? '—')}</div>
                  </div>
                  {Number(recalcSummary.errors) > 0 && (
                    <div>
                      <div className="text-[11px] text-ink-3 mb-0.5">Error</div>
                      <div className="font-medium text-danger">{String(recalcSummary.errors)}</div>
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </Section>
      </div>

      <LipatHP judul="Riwayat proses"><PipelineRunHistory /></LipatHP>
    </div>
  )
}

function Section({
  number,
  title,
  children,
  className,
}: {
  number: string
  title: string
  children: ReactNode
  className?: string
}) {
  return (
    <div className={`bg-bg-2 border border-border rounded-[10px] overflow-hidden ${className ?? ''}`}>
      <div className="px-5 py-3.5 border-b border-border flex items-center gap-2.5">
        <span className="w-6 h-6 rounded-full bg-bg-3 border border-border-2 flex items-center justify-center text-[11px] font-medium text-accent">
          {number}
        </span>
        <span className="text-sm font-medium text-ink">{title}</span>
      </div>

      <div className="p-5">{children}</div>
    </div>
  )
}

function StatusDot({
  loading,
  ready,
}: {
  loading: boolean
  ready: boolean
}) {
  if (loading) {
    return (
      <p className="text-[11px] text-warning flex items-center gap-1">
        ● Mengupload...
      </p>
    )
  }

  if (ready) {
    return (
      <p className="text-[11px] text-success flex items-center gap-1">
        ● Siap diproses
      </p>
    )
  }

  return null
}

function ProgressBar({
  progress,
  status,
  elapsedSeconds,
  etaSeconds,
}: {
  progress: number
  status: string
  elapsedSeconds?: number
  etaSeconds?: number | null
}) {
  const safeProgress = Math.max(0, Math.min(100, Math.round(progress)))

  return (
    <div className="rounded-[10px] border border-border bg-bg-2 p-4">
      <div className="mb-2 flex items-center justify-between">
        <div className="text-sm font-medium text-ink">
          Progress Pipeline
        </div>
        <div className="text-sm font-medium text-accent">
          {safeProgress}%
        </div>
      </div>

      <div className="h-2.5 overflow-hidden rounded-full bg-bg-3">
        <div
          className={`h-full rounded-full transition-colors duration-500 ${
            status === 'error'
              ? 'bg-danger'
              : status === 'done'
                ? 'bg-success'
                : 'bg-accent'
          }`}
          style={{ width: `${safeProgress}%` }}
        />
      </div>

      <div className="mt-2 flex flex-col gap-1 text-xs text-ink-3 sm:flex-row sm:items-center sm:justify-between">
        <span>
          {status === 'running'
            ? 'Pipeline sedang berjalan. Jangan tutup atau refresh halaman ini.'
            : status === 'done'
              ? 'Pipeline selesai.'
              : status === 'error'
                ? 'Pipeline gagal.'
                : 'Menunggu proses.'}
        </span>

        {status === 'running' && (
          <span className="shrink-0">
            Berjalan {formatDuration(elapsedSeconds)} · Estimasi sisa {formatDuration(etaSeconds)}
          </span>
        )}
      </div>
    </div>
  )
}

function upsertStep(buffer: PipelineStep[], step: PipelineStep) {
  const existingIndex = buffer.findIndex(item => item.nama === step.nama)

  if (existingIndex >= 0) {
    buffer[existingIndex] = {
      ...buffer[existingIndex],
      ...step,
    }
  } else {
    buffer.push(step)
  }
}

function compactSteps(steps: PipelineStep[]) {
  const map = new Map<string, PipelineStep>()

  for (const step of steps) {
    map.set(step.nama, step)
  }

  return Array.from(map.values())
}

function formatDuration(seconds?: number | null) {
  if (seconds == null || Number.isNaN(seconds)) return '—'

  const total = Math.max(0, Math.round(seconds))
  const minutes = Math.floor(total / 60)
  const remainingSeconds = total % 60

  return `${String(minutes).padStart(2, '0')}:${String(remainingSeconds).padStart(2, '0')}`
}