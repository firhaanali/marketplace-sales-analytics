import { Check as IkonCheck, X as IkonX } from 'lucide-react'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getPipelineRunDetail, getPipelineRuns } from '@/api'
import { fmtNum, bulanLabel } from '@/utils/formatters'
import type {
  PipelineRunHistory as PipelineRunHistoryType,
  PipelineRunStepHistory,
} from '@/types'

export default function PipelineRunHistory() {
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null)

  const runsQuery = useQuery({
    queryKey: ['pipeline-runs'],
    queryFn: () =>
      getPipelineRuns({
        limit: 10,
        marketplace: 'tiktok',
      }).then(res => res.data),
    refetchInterval: (q) => ((q.state.data?.items ?? []).some(r => r.status === 'running') ? 5000 : false),
  })

  const detailQuery = useQuery({
    queryKey: ['pipeline-run-detail', selectedRunId],
    queryFn: () => getPipelineRunDetail(selectedRunId as number).then(res => res.data),
    enabled: selectedRunId !== null,
  })

  const runs = runsQuery.data?.items ?? []
  const selectedRun = detailQuery.data

  return (
    <section className="rounded-[10px] border border-border bg-bg-2">
      <div className="border-b border-border px-5 py-3.5">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-sm font-medium text-ink">Riwayat Proses</h2>
            <p className="mt-1 hidden text-xs text-ink-3 sm:block">
              Histori upload, reconcile, dan nanti sync API agar perubahan data bisa diaudit.
            </p>
          </div>

          <button
            type="button"
            onClick={() => runsQuery.refetch()}
            className="rounded-[10px] border border-border bg-bg-3 px-3 py-2 text-xs font-medium text-ink-2 hover:text-ink"
          >
            {runsQuery.isFetching ? 'Memuat...' : 'Refresh'}
          </button>
        </div>
      </div>

      <div className="p-5">
        {runsQuery.isLoading && (
          <div className="rounded-[10px] border border-border bg-bg-3 p-4 text-sm text-ink-3">
            Memuat riwayat proses...
          </div>
        )}

        {runsQuery.isError && (
          <div className="rounded-[10px] border border-danger/30 bg-danger-bg p-4 text-sm text-danger">
            Gagal memuat riwayat proses.
          </div>
        )}

        {!runsQuery.isLoading && !runsQuery.isError && runs.length === 0 && (
          <div className="rounded-[10px] border border-border bg-bg-3 p-4 text-sm text-ink-3">
            Belum ada riwayat proses.
          </div>
        )}

        {runs.length > 0 && (
          <div className="space-y-3">
            {runs.map(run => (
              <RunCard
                key={run.id}
                run={run}
                active={selectedRunId === run.id}
                onSelect={() => setSelectedRunId(prev => (prev === run.id ? null : run.id))}
              />
            ))}
          </div>
        )}

        {selectedRunId !== null && (
          <div className="mt-4">
            {detailQuery.isLoading && (
              <div className="rounded-[10px] border border-border bg-bg-3 p-4 text-sm text-ink-3">
                Memuat detail proses...
              </div>
            )}

            {detailQuery.isError && (
              <div className="rounded-[10px] border border-danger/30 bg-danger-bg p-4 text-sm text-danger">
                Gagal memuat detail proses.
              </div>
            )}

            {selectedRun && (
              <RunDetail
                steps={selectedRun.steps ?? []}
                onClose={() => setSelectedRunId(null)}
              />
            )}
          </div>
        )}
      </div>
    </section>
  )
}

function RunCard({
  run,
  active,
  onSelect,
}: {
  run: PipelineRunHistoryType
  active: boolean
  onSelect: () => void
}) {
  const isReconcile = run.run_type === 'reconcile'

  const reconciled = Number(run.summary?.reconciled ?? 0)

  const affectedMonths = Array.isArray(run.summary?.bulan_terpengaruh)
    ? (run.summary.bulan_terpengaruh as string[])
    : []

  const jumlahRetur = Number(run.summary?.jumlah_retur ?? 0)

  const totalGmvAds = Number(
    run.total_gmv_ads ?? run.summary?.total_gmv_ads ?? 0,
  )

  const totalReturnLoss = Number(
    run.total_return_loss ?? run.summary?.total_return_loss ?? 0,
  )

  const duration = formatDuration(
    run.started_at ?? run.created_at,
    run.finished_at ?? run.updated_at,
  )

  return (
    <div
      className={`rounded-[10px] border p-4 transition-colors ${
        active
          ? 'border-accent/40 bg-accent/5'
          : 'border-border bg-bg-3'
      }`}
    >
      <div className="flex flex-col gap-3 xl:flex-row xl:items-start xl:justify-between">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <RunTypeBadge runType={run.run_type} />
            <StatusBadge status={run.status} />
            <SourceBadge source={run.source} />

            {run.periode && (
              <span className="rounded-[6px] bg-bg-2 px-2 py-0.5 text-[11px] text-ink-3">
                {safeBulanLabel(run.periode)}
              </span>
            )}
          </div>

          <div className="mt-2 truncate text-sm font-medium text-ink">
            {isReconcile
              ? `Reconcile ${run.income_filename ?? 'income'}`
              : `Upload ${run.periode ? safeBulanLabel(run.periode) : 'data'}`}
          </div>

          <div className="mt-1 text-xs text-ink-3">
            {formatDateTime(run.started_at ?? run.created_at)}
          </div>

          <div className="mt-2 grid grid-cols-1 gap-1 text-xs text-ink-3 md:grid-cols-2">
            {run.pesanan_filename && (
              <div className="truncate">
                Pesanan:{' '}
                <span className="text-ink-2">{run.pesanan_filename}</span>
              </div>
            )}

            {run.income_filename && (
              <div className="truncate">
                Income:{' '}
                <span className="text-ink-2">{run.income_filename}</span>
              </div>
            )}
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 xl:min-w-[660px]">
          {isReconcile ? (
            <>
              <MiniMetric label="Direconcile" value={fmtNum(reconciled)} />
              <MiniMetric
                label="Bulan update"
                value={affectedMonths.length ? affectedMonths.join(', ') : '—'}
              />
              <MiniMetric label="Retur" value={fmtNum(jumlahRetur)} />
              <MiniMetric label="Return Loss" value={fmtRp(totalReturnLoss)} />
              <MiniMetric label="Durasi" value={duration} />
              <MiniMetric label="Error" value={fmtNum(run.errors?.length ?? 0)} />
              <MiniMetric label="Status" value={statusLabel(run.status)} />
              <MiniMetric label="GMV Ads" value={fmtRp(totalGmvAds)} />
            </>
          ) : (
            <>
              <MiniMetric label="Transaksi" value={fmtNum(run.total_transaksi)} />
              <MiniMetric label="Profit" value={fmtNum(run.profit_terhitung)} />
              <MiniMetric label="Pending" value={fmtNum(run.pending_settlement)} />
              <MiniMetric label="Fake" value={fmtNum(run.jumlah_fake_order)} />
              <MiniMetric label="GMV Ads" value={fmtRp(totalGmvAds)} />
              <MiniMetric label="Return Loss" value={fmtRp(totalReturnLoss)} />
              <MiniMetric label="Retur" value={fmtNum(jumlahRetur)} />
              <MiniMetric label="Durasi" value={duration} />
            </>
          )}
        </div>
      </div>

      <div className="mt-3 flex justify-end">
        <button
          type="button"
          onClick={onSelect}
          className="rounded-[10px] border border-border bg-bg-2 px-3 py-2 text-xs font-medium text-ink-2 hover:text-ink"
        >
          {active ? 'Tutup detail' : 'Lihat detail'}
        </button>
      </div>
    </div>
  )
}

function RunDetail({
  steps,
  onClose,
}: {
  steps: PipelineRunStepHistory[]
  onClose: () => void
}) {
  return (
    <div className="rounded-[10px] border border-border bg-bg-3">
      <div className="flex items-center justify-between border-b border-border px-5 py-3.5">
        <div>
          <div className="text-sm font-medium text-ink">Detail Proses</div>
          <div className="mt-1 text-xs text-ink-3">
            Step teknis yang tersimpan dari pipeline.
          </div>
        </div>

        <button
          type="button"
          onClick={onClose}
          className="rounded-[10px] border border-border bg-bg-2 px-3 py-2 text-xs font-medium text-ink-2 hover:text-ink"
        >
          Tutup
        </button>
      </div>

      <div className="divide-y divide-border">
        {steps.length === 0 && (
          <div className="px-5 py-4 text-sm text-ink-3">
            Tidak ada step tersimpan.
          </div>
        )}

        {steps.map((step, index) => (
          <div
            key={`${step.nama}-${index}`}
            className="grid grid-cols-1 gap-2 px-5 py-4 md:grid-cols-[180px_1fr_80px] md:items-start"
          >
            <div className="flex items-center gap-2">
              <StepStatusIcon status={step.status} />
              <span className="text-sm font-medium text-ink">{step.nama}</span>
            </div>

            <div className="text-xs leading-relaxed text-ink-3">
              {step.detail || '—'}
            </div>

            <div className="text-xs text-ink-3 md:text-right">
              {step.progress != null ? `${step.progress}%` : '—'}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

function MiniMetric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-[10px] border border-border bg-bg-2 p-3">
      <div className="text-[11px] text-ink-3">
        {label}
      </div>
      <div className="mt-1 truncate text-sm font-medium text-ink">
        {value}
      </div>
    </div>
  )
}

function RunTypeBadge({ runType }: { runType: string }) {
  const label =
    runType === 'upload'
      ? 'Upload'
      : runType === 'reconcile'
        ? 'Reconcile'
        : runType === 'api_sync'
          ? 'API Sync'
          : runType

  return (
    <span className="rounded-[6px] bg-bg-2 px-2 py-0.5 text-[11px] font-medium text-ink-2">
      {label}
    </span>
  )
}

function StatusBadge({ status }: { status: string }) {
  const cls =
    status === 'success'
      ? 'bg-success-bg text-success'
      : status === 'error' || status === 'failed'
        ? 'bg-danger-bg text-danger'
        : status === 'running'
          ? 'bg-warning-bg text-warning'
          : 'bg-bg-2 text-ink-3'

  return (
    <span className={`rounded-[6px] px-2 py-0.5 text-[11px] font-medium ${cls}`}>
      {statusLabel(status)}
    </span>
  )
}

function SourceBadge({ source }: { source: string }) {
  const label =
    source === 'manual_upload'
      ? 'Manual'
      : source === 'tiktok_api'
        ? 'TikTok API'
        : source

  return (
    <span className="rounded-[6px] bg-bg-2 px-2 py-0.5 text-[11px] text-ink-3">
      {label}
    </span>
  )
}

function StepStatusIcon({ status }: { status: string }) {
  if (status === 'ok' || status === 'success') {
    return <IkonCheck size={14} strokeWidth={1.5} className="text-success" />
  }

  if (status === 'running') {
    return <span className="text-warning">●</span>
  }

  if (status === 'warning') {
    return <span className="text-warning">!</span>
  }

  if (status === 'error' || status === 'failed') {
    return <IkonX size={14} strokeWidth={1.5} className="text-danger" />
  }

  return <span className="text-ink-3">·</span>
}

function statusLabel(status: string) {
  if (status === 'success') return 'Berhasil'
  if (status === 'error') return 'Gagal'
  if (status === 'failed') return 'Gagal'
  if (status === 'running') return 'Berjalan'
  if (status === 'terputus') return 'Terputus (deploy)'
  if (status === 'queued') return 'Antrean'
  return status
}

function safeBulanLabel(value: string) {
  try {
    return bulanLabel(value)
  } catch {
    return value
  }
}

function formatDateTime(value?: string | null) {
  if (!value) return '—'

  try {
    return new Intl.DateTimeFormat('id-ID', {
      dateStyle: 'medium',
      timeStyle: 'short',
    }).format(new Date(value))
  } catch {
    return value
  }
}

function formatDuration(start?: string | null, finish?: string | null) {
  if (!start || !finish) return '—'

  const startMs = new Date(start).getTime()
  const finishMs = new Date(finish).getTime()

  if (Number.isNaN(startMs) || Number.isNaN(finishMs)) return '—'

  const totalSeconds = Math.max(0, Math.round((finishMs - startMs) / 1000))

  if (totalSeconds < 60) {
    return `${totalSeconds} detik`
  }

  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60

  if (seconds === 0) {
    return `${minutes} menit`
  }

  return `${minutes} menit ${seconds} detik`
}

function fmtRp(value?: number | null) {
  return new Intl.NumberFormat('id-ID', {
    style: 'currency',
    currency: 'IDR',
    maximumFractionDigits: 0,
  }).format(Number(value ?? 0))
}