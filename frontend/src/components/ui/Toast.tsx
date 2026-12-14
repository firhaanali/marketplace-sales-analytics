import React, { createContext, useContext, useState, useCallback, useMemo } from 'react'
import { AlertTriangle, CheckCircle2, Info, X, XCircle, type LucideIcon } from 'lucide-react'

type ToastVariant = 'success' | 'error' | 'warning' | 'info'

interface ToastItem {
  id: number
  variant: ToastVariant
  message: string
}

interface ToastCtx {
  success: (msg: string) => void
  error:   (msg: string) => void
  warning: (msg: string) => void
  info:    (msg: string) => void
}

const Ctx = createContext<ToastCtx | null>(null)
let _nextId = 1

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([])

  const dismiss = useCallback((id: number) => {
    setItems(p => p.filter(t => t.id !== id))
  }, [])

  const push = useCallback((message: string, variant: ToastVariant) => {
    const id = _nextId++
    setItems(p => [...p.slice(-4), { id, variant, message }])
    setTimeout(() => dismiss(id), 4000)
  }, [dismiss])

  // stable across toasts, so consumers don't re-render and effects depending on `toast` don't restart
  const value = useMemo<ToastCtx>(() => ({
    success: (msg) => push(msg, 'success'),
    error:   (msg) => push(msg, 'error'),
    warning: (msg) => push(msg, 'warning'),
    info:    (msg) => push(msg, 'info'),
  }), [push])

  return (
    <Ctx.Provider value={value}>
      {children}
      <ToastList items={items} onDismiss={dismiss} />
    </Ctx.Provider>
  )
}

export function useToast(): ToastCtx {
  const ctx = useContext(Ctx)
  if (!ctx) throw new Error('useToast harus dipakai di dalam ToastProvider')
  return ctx
}

const VARIANTS: Record<ToastVariant, { cls: string; Icon: LucideIcon }> = {
  success: { cls: 'bg-success-bg border-success/30 text-success', Icon: CheckCircle2 },
  error:   { cls: 'bg-danger-bg  border-danger/30  text-danger',  Icon: XCircle },
  warning: { cls: 'bg-warning-bg border-warning/30 text-warning', Icon: AlertTriangle },
  info:    { cls: 'bg-info-bg    border-info/30    text-info',    Icon: Info },
}

function ToastList({
  items,
  onDismiss,
}: {
  items: ToastItem[]
  onDismiss: (id: number) => void
}) {
  if (items.length === 0) return null

  return (
    // HP: di atas menu bawah (BottomNav, 4rem + safe-area) supaya tidak menutupi tombolnya.
    <div className="fixed bottom-[calc(4.75rem+env(safe-area-inset-bottom))] right-3 z-[200] flex flex-col gap-2 items-end pointer-events-none md:bottom-5 md:right-5">
      {items.map(t => {
        const v = VARIANTS[t.variant]
        return (
          <div
            key={t.id}
            className={`pointer-events-auto flex items-center gap-2.5 pl-3.5 pr-3 py-2.5 rounded-xl border shadow-lg text-sm font-medium max-w-xs fade-up ${v.cls}`}
          >
            <v.Icon size={16} strokeWidth={1.5} className="shrink-0" />
            <span className="leading-snug flex-1">{t.message}</span>
            <button
              onClick={() => onDismiss(t.id)}
              className="ml-1 opacity-50 hover:opacity-100 transition-opacity text-xs shrink-0"
              aria-label="Tutup"
            >
              <X size={14} strokeWidth={1.5} />
            </button>
          </div>
        )
      })}
    </div>
  )
}
