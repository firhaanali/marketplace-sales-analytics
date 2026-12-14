import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import App from './App'
import DebugErrorBoundary from '@/components/DebugErrorBoundary'
import { ToastProvider } from '@/components/ui'
import './index.css'
import { pasangTabelKartu } from '@/utils/tabelKartu'

pasangTabelKartu()

window.addEventListener('error', event => {
  console.error('[window.error]', event.error || event.message)
})

window.addEventListener('unhandledrejection', event => {
  console.error('[unhandledrejection]', event.reason)
})

if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch((e) => console.warn('[sw]', e))
  })
  navigator.serviceWorker.addEventListener('message', (e) => {
    if (e.data?.tipe !== 'mode' || !e.ports[0]) return
    const standalone = window.matchMedia('(display-mode: standalone)').matches
      || (navigator as Navigator & { standalone?: boolean }).standalone === true
    e.ports[0].postMessage({ standalone })
  })
}

const queryClient = new QueryClient()

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <DebugErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <ToastProvider>
            <App />
          </ToastProvider>
        </BrowserRouter>
      </QueryClientProvider>
    </DebugErrorBoundary>
  </React.StrictMode>,
)