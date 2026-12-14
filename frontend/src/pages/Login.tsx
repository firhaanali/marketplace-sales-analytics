import { useState, FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { login } from '@/api'
import { useAuthStore } from '@/store/authStore'
import { NAMA_TOKO } from '@/config/merek'

export default function Login() {
  const navigate = useNavigate()
  const setAuth = useAuthStore(s => s.setAuth)

  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading]   = useState(false)
  const [error, setError]       = useState<string | null>(null)

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (!username.trim() || !password) return

    setLoading(true)
    setError(null)
    try {
      const res = await login(username.trim(), password)
      setAuth(res.data.access_token, res.data.user)
      navigate('/', { replace: true })
    } catch (err: unknown) {
      const axiosErr = err as { response?: { data?: { detail?: string } } }
      setError(axiosErr?.response?.data?.detail ?? 'Login gagal. Periksa username dan password.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-bg px-4">
      <div className="w-full max-w-sm">
        <div className="mb-8 text-center">
          <img src="/logo-mark.png" alt="" className="mx-auto h-14 w-auto mb-4" />
          <h1 className="font-display text-2xl text-ink">{NAMA_TOKO} Analytics</h1>
          <p className="mt-1 text-sm text-ink-3">Masuk ke dasbor bisnis Anda</p>
        </div>

        <form
          onSubmit={handleSubmit}
          className="rounded-2xl border border-border bg-bg-2 p-6 shadow-sm space-y-4"
        >
          <div>
            <label className="block text-[11px] font-medium text-ink-3 mb-1.5">
              Username
            </label>
            <input
              type="text"
              autoComplete="username"
              autoFocus
              value={username}
              onChange={e => setUsername(e.target.value)}
              placeholder="superadmin"
              className="w-full px-3.5 py-2.5 text-sm bg-bg-3 border border-border-2 rounded-xl text-ink
                         focus:outline-none focus:ring-2 focus:ring-accent/30 focus:border-accent transition-colors"
            />
          </div>

          <div>
            <label className="block text-[11px] font-medium text-ink-3 mb-1.5">
              Password
            </label>
            <input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={e => setPassword(e.target.value)}
              placeholder="••••••••"
              className="w-full px-3.5 py-2.5 text-sm bg-bg-3 border border-border-2 rounded-xl text-ink
                         focus:outline-none focus:ring-2 focus:ring-accent/30 focus:border-accent transition-colors"
            />
          </div>

          {error && (
            <div className="rounded-xl border border-danger/30 bg-danger-bg px-3.5 py-2.5 text-sm text-danger">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading || !username.trim() || !password}
            className="w-full py-2.5 rounded-xl bg-accent text-white text-sm font-medium
                       hover:bg-accent/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed
                       flex items-center justify-center gap-2"
          >
            {loading && (
              <span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
            )}
            {loading ? 'Masuk…' : 'Masuk'}
          </button>
        </form>

        <p className="mt-6 text-center text-xs text-ink-3">
          Lupa password? Hubungi superadmin untuk reset.
        </p>
      </div>
    </div>
  )
}
