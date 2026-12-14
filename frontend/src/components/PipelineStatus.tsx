import type React from 'react'
import { Check as IkonCheck } from 'lucide-react'
import { PipelineStep } from '@/types'
import { Spinner } from './ui'

interface Props {
  steps: PipelineStep[]
  status: string
  errors: string[]
}

export default function PipelineStatus({ steps, status, errors }: Props) {
  if (!steps?.length && status === 'idle') return null

  return (
    <div className="bg-bg-2 border border-border rounded-[10px] p-6">
      <div className="text-[11px] font-medium text-ink-3 mb-4">
        Status Pipeline
      </div>

      {status === 'running' && !steps.length && (
        <div className="flex items-center gap-3 text-ink-2">
          <Spinner size="sm" />
          <span className="text-sm">Memproses...</span>
        </div>
      )}

      <div className="space-y-3">
        {steps.map((step, i) => (
          <div key={i} className="flex items-start gap-3">
            <StepIcon status={step.status} />
            <div>
              <div className="text-sm font-medium text-ink">{step.nama}</div>
              {step.detail && <div className="text-xs text-ink-2 mt-0.5">{step.detail}</div>}
            </div>
          </div>
        ))}
      </div>

      {errors?.length > 0 && (
        <div className="mt-4 p-3 bg-danger-bg border border-danger/30 rounded-lg text-xs text-danger space-y-1">
          {errors.map((e, i) => <div key={i}>{e}</div>)}
        </div>
      )}
    </div>
  )
}

function StepIcon({ status }: { status: string }) {
  const map: Record<string, string> = {
    ok:      'bg-success-bg text-success',
    warning: 'bg-warning-bg text-warning',
    error:   'bg-danger-bg text-danger',
  }
  const label: Record<string, React.ReactNode> = { ok: <IkonCheck size={12} strokeWidth={2} />, warning: '!', error: '×' }
  return (
    <div className={`w-5 h-5 rounded-full flex-shrink-0 flex items-center justify-center text-[11px] font-medium mt-0.5 ${map[status] ?? 'bg-bg-3 text-ink-3'}`}>
      {label[status] ?? '·'}
    </div>
  )
}