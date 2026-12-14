import React from 'react'

type Props = {
  children: React.ReactNode
}

type State = {
  hasError: boolean
  error: Error | null
  errorInfo: React.ErrorInfo | null
}

export default class DebugErrorBoundary extends React.Component<Props, State> {
  constructor(props: Props) {
    super(props)

    this.state = {
      hasError: false,
      error: null,
      errorInfo: null,
    }
  }

  static getDerivedStateFromError(error: Error): Partial<State> {
    return {
      hasError: true,
      error,
    }
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo) {
    console.error('[DebugErrorBoundary] React render error:', error)
    console.error('[DebugErrorBoundary] Component stack:', errorInfo.componentStack)

    this.setState({
      error,
      errorInfo,
    })
  }

  render() {
    if (!this.state.hasError) {
      return this.props.children
    }

    return (
      <div style={{
        minHeight: '100vh',
        padding: 24,
        background: '#fff5f5',
        color: '#7f1d1d',
        fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
      }}>
        <h1 style={{ fontSize: 24, fontWeight: 700, marginBottom: 12 }}>
          React Error Terdeteksi
        </h1>

        <p style={{ marginBottom: 16 }}>
          Aplikasi gagal render. Detail error ada di bawah ini.
        </p>

        <div style={{
          background: '#ffffff',
          border: '1px solid #fecaca',
          borderRadius: 12,
          padding: 16,
          marginBottom: 16,
          whiteSpace: 'pre-wrap',
        }}>
          <strong>Error:</strong>
          {'\n'}
          {this.state.error?.name}: {this.state.error?.message}
        </div>

        <div style={{
          background: '#ffffff',
          border: '1px solid #fecaca',
          borderRadius: 12,
          padding: 16,
          whiteSpace: 'pre-wrap',
          overflowX: 'auto',
        }}>
          <strong>Component Stack:</strong>
          {'\n'}
          {this.state.errorInfo?.componentStack || 'Tidak ada component stack.'}
        </div>

        <button
          type="button"
          onClick={() => window.location.reload()}
          style={{
            marginTop: 16,
            padding: '10px 14px',
            borderRadius: 10,
            border: '1px solid #ef4444',
            background: '#ef4444',
            color: '#fff',
            cursor: 'pointer',
            fontWeight: 600,
          }}
        >
          Reload
        </button>
      </div>
    )
  }
}