import { create } from 'zustand'
import { PipelineStep } from '@/types'
import { DEFAULT_MARKETPLACE } from '@/config/marketplace'

type Status = 'idle' | 'uploading' | 'running' | 'done' | 'error'

interface PipelineState {
  pesananFile:     File | null
  incomeFile:      File | null
  pesananFilepath: string | null
  incomeFilepath:  string | null
  marketplace:     string
  periode:         string
  status:          Status
  steps:           PipelineStep[]
  summary:         Record<string, unknown> | null
  errors:          string[]

  setPesananFile:     (f: File | null) => void
  setIncomeFile:      (f: File | null) => void
  setPesananFilepath: (p: string | null) => void
  setIncomeFilepath:  (p: string | null) => void
  setMarketplace:     (m: string) => void
  setPeriode:         (p: string) => void
  setStatus:          (s: Status) => void
  setSteps:           (s: PipelineStep[]) => void
  setSummary:         (s: Record<string, unknown> | null) => void
  setErrors:          (e: string[]) => void
  reset:              () => void
}

export const usePipelineStore = create<PipelineState>((set) => ({
  pesananFile: null, incomeFile: null,
  pesananFilepath: null, incomeFilepath: null,
  marketplace: DEFAULT_MARKETPLACE, periode: '',
  status: 'idle', steps: [], summary: null, errors: [],

  setPesananFile:     (f) => set({ pesananFile: f }),
  setIncomeFile:      (f) => set({ incomeFile: f }),
  setPesananFilepath: (p) => set({ pesananFilepath: p }),
  setIncomeFilepath:  (p) => set({ incomeFilepath: p }),
  setMarketplace:     (m) => set({ marketplace: m }),
  setPeriode:         (p) => set({ periode: p }),
  setStatus:          (s) => set({ status: s }),
  setSteps:           (s) => set({ steps: s }),
  setSummary:         (s) => set({ summary: s }),
  setErrors:          (e) => set({ errors: e }),
  reset: () => set({
    pesananFile: null, incomeFile: null,
    pesananFilepath: null, incomeFilepath: null,
    status: 'idle', steps: [], summary: null, errors: [],
  }),
}))