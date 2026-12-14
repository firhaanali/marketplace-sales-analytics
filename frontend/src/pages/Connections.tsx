import { Store as IkonStore } from 'lucide-react'
import { RefreshCw as IkonRefreshCw } from 'lucide-react'
import { Check as IkonCheck, X as IkonX, AlertTriangle as IkonAlertTriangle, Circle as IkonCircle, CheckCircle2 as IkonCheckCircle2, XCircle as IkonXCircle, ShoppingBag as IkonShoppingBag, ShoppingCart as IkonShoppingCart } from 'lucide-react'
import { useState, useEffect } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import api from '@/api'
import { useAuthStore } from '@/store/authStore'
import { detailGalat } from '@/utils/galat'

interface TikTokConnection {
  shop_id: string
  shop_name: string
  connected_at: string | null
  updated_at: string | null
  token_expires: string | null
  token_expired: boolean
  refresh_expires?: string | null
  refresh_expired: boolean
  can_refresh: boolean
}

interface TikTokStatus {
  marketplace: string
  configured: boolean
  connected: boolean
  connections: TikTokConnection[]
  auth_url: string | null
}

interface SyncState {
  status: 'idle' | 'running' | 'success' | 'error'
  orders_fetched?: number
  records_saved?: number
  error?: string
  started_at?: string
  finished_at?: string
  steps?: Array<{ nama: string; status: string; detail: string }>
}

interface SyncHistoryItem {
  id: number
  shop_id: string
  sync_type: string
  status: string
  periode: string
  started_at: string | null
  finished_at: string | null
  records_fetched: number
  records_saved: number
  error_message: string | null
}

const getTikTokStatus = (): Promise<{ data: TikTokStatus }> =>
  api.get('/api/tiktok/oauth/status')

const getShopeeStatus = (): Promise<{ data: TikTokStatus }> =>
  api.get('/api/shopee/oauth/status')

const getLazadaStatus = (): Promise<{ data: TikTokStatus }> =>
  api.get('/api/lazada/oauth/status')

const refreshToken = (marketplace: string, shop_id: string) =>
  api.post(`/api/${marketplace}/oauth/refresh?shop_id=${shop_id}`)

const disconnectShop = (marketplace: string, shop_id: string) =>
  api.delete(`/api/${marketplace}/oauth/disconnect?shop_id=${shop_id}`)

const startSync = (marketplace: string, shop_id: string, periode: string) =>
  api.post(`/api/${marketplace}/sync/start`, { shop_id, periode })

const getSyncStatus = (marketplace: string, shop_id: string, periode: string): Promise<{ data: SyncState }> =>
  api.get(`/api/${marketplace}/sync/status?shop_id=${shop_id}&periode=${periode}`)

const getSyncHistory = (marketplace: string, shop_id: string): Promise<{ data: { history: SyncHistoryItem[] } }> =>
  api.get(`/api/${marketplace}/sync/history?shop_id=${shop_id}&limit=5`)

function fmtDate(iso: string | null) {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('id-ID', {
    day: 'numeric', month: 'short', year: 'numeric',
    hour: '2-digit', minute: '2-digit',
  })
}

// Same window as the server's reminder (token_refresh.SAMBUNG_ULANG_HARI).
function izinMepet(iso: string) {
  return new Date(iso).getTime() - Date.now() < 5 * 86400_000
}

function currentPeriode(): string {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`
}

function StatusBadge({ expired, canRefresh }: { expired: boolean; canRefresh: boolean }) {
  if (!expired) {
    return (
      <span className="inline-flex items-center gap-1 text-[11px] font-medium px-2 py-0.5 rounded-[6px] bg-success-bg text-success">
        <span className="w-1.5 h-1.5 rounded-full bg-success inline-block" />
        Aktif
      </span>
    )
  }
  if (canRefresh) {
    return (
      <span className="inline-flex items-center gap-1 text-[11px] font-medium px-2 py-0.5 rounded-[6px] bg-warning-bg text-warning">
        <span className="w-1.5 h-1.5 rounded-full bg-warning inline-block" />
        Token expired, bisa diperbarui
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-1 text-[11px] font-medium px-2 py-0.5 rounded-[6px] bg-danger-bg text-danger">
      <span className="w-1.5 h-1.5 rounded-full bg-danger inline-block" />
      Perlu koneksi ulang
    </span>
  )
}

function SyncPanel({ conn, marketplace }: { conn: TikTokConnection; marketplace: string }) {
  const qc = useQueryClient()
  const [periode, setPeriode] = useState(currentPeriode())
  const [syncState, setSyncState] = useState<SyncState | null>(null)
  const [polling, setPolling] = useState(false)

  const { data: histData } = useQuery({
    queryKey: ['sync-history', marketplace, conn.shop_id],
    queryFn: () => getSyncHistory(marketplace, conn.shop_id).then(r => r.data),
    refetchInterval: polling ? 4000 : false,
  })

  useEffect(() => {
    if (!polling) return
    let cancelled = false

    const poll = async () => {
      while (!cancelled) {
        await new Promise(r => setTimeout(r, 3000))
        try {
          const res = await getSyncStatus(marketplace, conn.shop_id, periode)
          const state = res.data
          setSyncState(state)
          if (state.status !== 'running') {
            setPolling(false)
            qc.invalidateQueries({ queryKey: ['sync-history', marketplace, conn.shop_id] })
            break
          }
        } catch {
          break
        }
      }
    }
    poll()
    return () => { cancelled = true }
  }, [polling, marketplace, conn.shop_id, periode, qc])

  const syncMut = useMutation({
    mutationFn: () => startSync(marketplace, conn.shop_id, periode),
    onSuccess: () => {
      setSyncState({ status: 'running' })
      setPolling(true)
    },
    onError: (err: unknown) => {
      setSyncState({
        status: 'error',
        error: detailGalat(err, 'Sync gagal dimulai'),
      })
    },
  })

  const isRunning = syncState?.status === 'running' || syncMut.isPending

  return (
    <div className="rounded-[10px] border border-border bg-bg-3 px-4 py-3.5 space-y-3 mt-3">
      <div className="text-[11px] font-medium text-ink-3">
        Sinkronisasi Data API
      </div>

      <div className="flex items-center gap-2.5 flex-wrap">
        <select
          value={periode}
          onChange={e => setPeriode(e.target.value)}
          disabled={isRunning}
          className="text-xs px-2.5 py-1.5 rounded-lg border border-border bg-bg-2 text-ink focus:outline-none focus:ring-1 focus:ring-accent disabled:opacity-40"
        >
          {Array.from({ length: 12 }, (_, i) => {
            const d = new Date()
            d.setDate(1)
            d.setMonth(d.getMonth() - i)
            const val = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
            const label = d.toLocaleString('id-ID', { month: 'long', year: 'numeric' })
            return <option key={val} value={val}>{label}</option>
          })}
        </select>

        <button
          onClick={() => syncMut.mutate()}
          disabled={isRunning || conn.token_expired}
          className="flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg bg-ink text-bg font-medium hover:opacity-90 transition-opacity disabled:opacity-40"
        >
          {isRunning ? (
            <>
              <span className="animate-spin inline-block w-3 h-3 border border-bg/50 border-t-bg rounded-full" />
              Sedang sync...
            </>
          ) : (
            <>
              <IkonRefreshCw size={14} strokeWidth={1.5} />
              Sync sekarang
            </>
          )}
        </button>
      </div>

      {syncState && syncState.status !== 'idle' && (
        <div className={`rounded-[8px] px-3 py-2.5 text-xs border space-y-1.5 ${
          syncState.status === 'running'
            ? 'bg-bg-2 border-border text-ink-2'
            : syncState.status === 'success'
            ? 'bg-success-bg border-success/30 text-success'
            : 'bg-danger-bg border-danger/30 text-danger'
        }`}>
          {syncState.status === 'running' && (
            <div className="font-medium">Sync sedang berjalan...</div>
          )}
          {syncState.status === 'success' && (
            <div className="font-medium">
              Sync selesai, {syncState.records_saved ?? 0} transaksi disimpan
              {syncState.orders_fetched != null && ` dari ${syncState.orders_fetched} order`}
            </div>
          )}
          {syncState.status === 'error' && (
            <div className="font-medium break-all">Sync gagal: {syncState.error}</div>
          )}

          {syncState.steps && syncState.steps.length > 0 && (
            <div className="space-y-0.5 mt-1 pt-1.5 border-t border-current/20">
              {syncState.steps.slice(-5).map((s, i) => (
                <div key={i} className="flex items-start gap-1.5 opacity-80">
                  <span className="shrink-0">
                    {s.status === 'ok' ? <IkonCheck size={14} strokeWidth={1.5} /> : s.status === 'error' ? <IkonX size={14} strokeWidth={1.5} /> : s.status === 'warning' ? <IkonAlertTriangle size={14} strokeWidth={1.5} /> : '·'}
                  </span>
                  <span className="break-all">
                    <span className="font-medium">{s.nama}</span>
                    {s.detail && <span className="opacity-70">, {s.detail}</span>}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {histData?.history && histData.history.length > 0 && (
        <div>
          <div className="text-[11px] text-ink-3 mb-1.5">Riwayat sync</div>
          <div className="space-y-1">
            {histData.history.map(h => (
              <div key={h.id} className="flex items-center gap-2 text-[11px] text-ink-3">
                <span className={
                  h.status === 'success' ? 'text-success' :
                  h.status === 'error' ? 'text-danger' :
                  'text-warning'
                }>
                  {h.status === 'success' ? <IkonCheck size={14} strokeWidth={1.5} /> : h.status === 'error' ? <IkonX size={14} strokeWidth={1.5} /> : <IkonCircle size={14} strokeWidth={1.5} />}
                </span>
                <span className="text-ink-2">{h.periode}</span>
                <span>—</span>
                <span>{h.records_saved ?? 0} disimpan</span>
                <span className="ml-auto">{fmtDate(h.finished_at)}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

function ConnectionList({
  marketplace,
  statusData,
  onConnect,
  onRefresh,
  onDisconnect,
  refreshPending,
  disconnectPending,
}: {
  marketplace: string
  statusData: TikTokStatus
  onConnect: () => void
  onRefresh: (shop_id: string) => void
  onDisconnect: (shop_id: string) => void
  refreshPending: boolean
  disconnectPending: boolean
}) {
  const marketplaceName = marketplace === 'tiktok' ? 'TikTok Shop' : marketplace === 'lazada' ? 'Lazada' : 'Shopee'

  if (!statusData.configured) {
    const envVars = marketplace === 'tiktok'
      ? ['TIKTOK_APP_KEY', 'TIKTOK_APP_SECRET']
      : marketplace === 'lazada'
        ? ['LAZADA_APP_KEY', 'LAZADA_APP_SECRET']
        : ['SHOPEE_PARTNER_ID', 'SHOPEE_PARTNER_KEY']
    return (
      <div className="rounded-[10px] bg-warning-bg border border-warning/30 px-4 py-3 text-sm text-warning">
        <strong>{envVars[0]}</strong> dan <strong>{envVars[1]}</strong> belum
        diisi di file <code className="bg-warning/10 px-1 rounded">.env</code> backend.
        Isi terlebih dahulu sebelum menghubungkan.
      </div>
    )
  }

  if (!statusData.connected) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-ink-2">Login sekali; token diperbarui otomatis.</p>
        <button
          onClick={onConnect}
          className="flex items-center gap-2 px-4 py-2.5 rounded-[10px] bg-ink text-bg text-sm font-medium hover:opacity-90 transition-opacity"
        >
          <span>↗</span>
          <span>Hubungkan {marketplaceName}</span>
        </button>
      </div>
    )
  }

  return (
    <div className="space-y-3">
      {statusData.connections.map(conn => (
        <div
          key={conn.shop_id}
          className="rounded-[10px] border border-border bg-bg-3 px-4 py-3.5 space-y-2.5"
        >
          <div className="flex items-start justify-between gap-3">
            <div>
              <div className="text-sm font-medium text-ink">
                {conn.shop_name || conn.shop_id}
              </div>
              <div className="text-[11px] text-ink-3 mt-0.5">
                Shop ID: {conn.shop_id}
              </div>
            </div>
            <StatusBadge expired={conn.token_expired} canRefresh={conn.can_refresh} />
          </div>

          <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px] text-ink-3">
            <span>Dihubungkan</span>
            <span className="text-ink-2">{fmtDate(conn.connected_at)}</span>
            <span>Token berlaku hingga</span>
            <span className={conn.token_expired ? 'text-danger' : 'text-ink-2'}>
              {fmtDate(conn.token_expires)}
            </span>
            {conn.refresh_expires && (
              <>
                <span>Hubungkan ulang sebelum</span>
                <span className={izinMepet(conn.refresh_expires) ? 'text-warning font-medium' : 'text-ink-2'}>
                  {fmtDate(conn.refresh_expires)}
                </span>
              </>
            )}
          </div>

          <div className="flex items-center gap-2 pt-1">
            {conn.can_refresh && (
              <button
                onClick={() => onRefresh(conn.shop_id)}
                disabled={refreshPending}
                className="text-xs px-3 py-1.5 rounded-lg border border-border bg-bg-2 text-ink-2 hover:text-ink hover:border-border-2 transition-colors disabled:opacity-40"
              >
                {refreshPending ? 'Memperbarui...' : 'Perbarui Token'}
              </button>
            )}
            {conn.token_expired && !conn.can_refresh && (
              <button
                onClick={onConnect}
                className="text-xs px-3 py-1.5 rounded-lg border border-accent/40 bg-accent/10 text-accent hover:bg-accent/20 transition-colors"
              >
                Hubungkan Ulang
              </button>
            )}
            <button
              onClick={() => {
                if (confirm(`Nonaktifkan koneksi ke ${conn.shop_name || conn.shop_id}?`)) {
                  onDisconnect(conn.shop_id)
                }
              }}
              disabled={disconnectPending}
              className="text-xs px-3 py-1.5 rounded-lg border border-danger/30 text-danger hover:bg-danger-bg transition-colors disabled:opacity-40"
            >
              Putuskan
            </button>
          </div>

          {!conn.token_expired && (
            <SyncPanel conn={conn} marketplace={marketplace} />
          )}
        </div>
      ))}

      <button
        onClick={onConnect}
        className="w-full text-sm text-ink-3 hover:text-ink border border-dashed border-border hover:border-border-2 rounded-[10px] py-3 transition-colors"
      >
        + Tambah toko lain
      </button>
    </div>
  )
}

export default function Connections() {
  const qc = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const [banner, setBanner] = useState<{ type: 'success' | 'error'; msg: string } | null>(null)

  useEffect(() => {
    const status = searchParams.get('status')
    const shop   = searchParams.get('shop')
    const msg    = searchParams.get('msg')
    const mp     = searchParams.get('marketplace') ?? 'tiktok'

    if (status === 'success') {
      const name = mp === 'shopee' ? 'Shopee' : mp === 'shopee_ams' ? 'Shopee Affiliate' : mp === 'lazada' ? 'Lazada' : 'TikTok Shop'
      setBanner({ type: 'success', msg: `Berhasil terhubung ke ${name} (ID: ${shop})` })
      qc.invalidateQueries({ queryKey: [`${mp}-status`] })
    } else if (status === 'error') {
      setBanner({ type: 'error', msg: `Koneksi gagal: ${msg ?? 'unknown error'}` })
    }
    // Hapus parameter dari alamat supaya banner tidak muncul lagi setiap halaman dimuat ulang.
    if (status) setSearchParams({}, { replace: true })
  }, [searchParams, qc, setSearchParams])

  const { data: tiktokData, isLoading: tiktokLoading } = useQuery({
    queryKey: ['tiktok-status'],
    queryFn: () => getTikTokStatus().then(r => r.data),
    refetchInterval: 30_000,
  })

  const tiktokRefreshMut = useMutation({
    mutationFn: (shop_id: string) => refreshToken('tiktok', shop_id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['tiktok-status'] })
      setBanner({ type: 'success', msg: 'Token TikTok berhasil diperbarui' })
    },
    onError: () => setBanner({ type: 'error', msg: 'Gagal memperbarui token TikTok' }),
  })

  const tiktokDisconnectMut = useMutation({
    mutationFn: (shop_id: string) => disconnectShop('tiktok', shop_id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['tiktok-status'] })
      setBanner({ type: 'success', msg: 'Koneksi TikTok dinonaktifkan' })
    },
  })

  const handleConnectTikTok = () => {
    const authUrl = tiktokData?.auth_url
    if (!authUrl) return
    window.open(authUrl, '_blank', 'width=600,height=700')
  }

  const { data: shopeeData, isLoading: shopeeLoading } = useQuery({
    queryKey: ['shopee-status'],
    queryFn: () => getShopeeStatus().then(r => r.data),
    refetchInterval: 30_000,
  })

  const shopeeRefreshMut = useMutation({
    mutationFn: (shop_id: string) => refreshToken('shopee', shop_id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['shopee-status'] })
      setBanner({ type: 'success', msg: 'Token Shopee berhasil diperbarui' })
    },
    onError: () => setBanner({ type: 'error', msg: 'Gagal memperbarui token Shopee' }),
  })

  const shopeeDisconnectMut = useMutation({
    mutationFn: (shop_id: string) => disconnectShop('shopee', shop_id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['shopee-status'] })
      setBanner({ type: 'success', msg: 'Koneksi Shopee dinonaktifkan' })
    },
  })

  const handleConnectShopee = () => {
    const authUrl = shopeeData?.auth_url
    if (!authUrl) return
    window.open(authUrl, '_blank', 'width=600,height=700')
  }

  const superadmin = useAuthStore((st) => st.user?.role) === 'superadmin'
  const { data: lazadaData, isLoading: lazadaLoading } = useQuery({
    queryKey: ['lazada-status'],
    queryFn: () => getLazadaStatus().then(r => r.data),
    refetchInterval: 30_000,
  })
  const lazadaDisconnectMut = useMutation({
    mutationFn: (shop_id: string) => disconnectShop('lazada', shop_id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['lazada-status'] })
      setBanner({ type: 'success', msg: 'Koneksi Lazada dinonaktifkan' })
    },
  })
  const handleConnectLazada = () => {
    if (lazadaData?.auth_url) window.location.href = lazadaData.auth_url
  }

  return (
    <div className="w-full px-4 py-6 sm:px-6 lg:px-8 space-y-6 page-wide">
      <div className="fade-up">
        <h1 className="font-display text-3xl text-ink">Koneksi Marketplace</h1>
      </div>

      {banner && (
        <div className={`px-4 py-3 rounded-[10px] border text-sm flex items-center gap-2.5 fade-up ${
          banner.type === 'success'
            ? 'bg-success-bg border-success/30 text-success'
            : 'bg-danger-bg border-danger/30 text-danger'
        }`}>
          {banner.type === 'success' ? <IkonCheckCircle2 size={16} strokeWidth={1.5} className="shrink-0" /> : <IkonXCircle size={16} strokeWidth={1.5} className="shrink-0" />}
          <span>{banner.msg}</span>
          <button
            onClick={() => setBanner(null)}
            className="ml-auto opacity-60 hover:opacity-100 text-lg leading-none"
          >
            ×
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-6 items-start">
      <div className="rounded-[10px] border border-border bg-bg-2 overflow-hidden fade-up-1">
        <div className="px-5 py-4 border-b border-border flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-[10px] bg-bg-3 border border-border flex items-center justify-center text-ink-3">
              <IkonStore size={16} strokeWidth={1.5} />
            </div>
            <div>
              <div className="text-sm font-medium text-ink">TikTok Shop</div>
              <div className="text-[11px] text-ink-3">Sinkronisasi pesanan &amp; income otomatis</div>
            </div>
          </div>
          {!tiktokLoading && tiktokData && (
            <span className={`text-[11px] font-medium ${tiktokData.connected ? 'text-success' : 'text-ink-3'}`}>
              ● {tiktokData.connected ? 'Terhubung' : 'Belum terhubung'}
            </span>
          )}
        </div>

        <div className="px-5 py-5 space-y-4">
          {tiktokLoading && (
            <div className="text-sm text-ink-3">Memuat status koneksi...</div>
          )}
          {!tiktokLoading && tiktokData && (
            <ConnectionList
              marketplace="tiktok"
              statusData={tiktokData}
              onConnect={handleConnectTikTok}
              onRefresh={shop_id => tiktokRefreshMut.mutate(shop_id)}
              onDisconnect={shop_id => tiktokDisconnectMut.mutate(shop_id)}
              refreshPending={tiktokRefreshMut.isPending}
              disconnectPending={tiktokDisconnectMut.isPending}
            />
          )}
        </div>

      </div>

      <div className="rounded-[10px] border border-border bg-bg-2 overflow-hidden fade-up-2">
        <div className="px-5 py-4 border-b border-border flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-[10px] bg-bg-3 border border-border flex items-center justify-center text-ink-3">
              <IkonShoppingBag size={16} strokeWidth={1.5} />
            </div>
            <div>
              <div className="text-sm font-medium text-ink">Shopee</div>
              <div className="text-[11px] text-ink-3">Sinkronisasi pesanan &amp; settlement otomatis</div>
            </div>
          </div>
          {!shopeeLoading && shopeeData && (
            <span className={`text-[11px] font-medium ${shopeeData.connected ? 'text-success' : 'text-ink-3'}`}>
              ● {shopeeData.connected ? 'Terhubung' : 'Belum terhubung'}
            </span>
          )}
        </div>

        <div className="px-5 py-5 space-y-4">
          {shopeeLoading && (
            <div className="text-sm text-ink-3">Memuat status koneksi...</div>
          )}
          {!shopeeLoading && shopeeData && (
            <ConnectionList
              marketplace="shopee"
              statusData={shopeeData}
              onConnect={handleConnectShopee}
              onRefresh={shop_id => shopeeRefreshMut.mutate(shop_id)}
              onDisconnect={shop_id => shopeeDisconnectMut.mutate(shop_id)}
              refreshPending={shopeeRefreshMut.isPending}
              disconnectPending={shopeeDisconnectMut.isPending}
            />
          )}
        </div>

      </div>

      <div className="bg-bg-2 border border-border rounded-[14px] overflow-hidden fade-up">
        <div className="px-5 py-4 border-b border-border flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-[10px] bg-bg-3 border border-border flex items-center justify-center text-ink-3">
              <IkonShoppingCart size={16} strokeWidth={1.5} />
            </div>
            <div>
              <div className="text-sm font-medium text-ink">Lazada</div>
              <div className="text-[11px] text-ink-3">Sinkronisasi pesanan &amp; stok otomatis</div>
            </div>
          </div>
          {!lazadaLoading && lazadaData && (
            <span className={`text-[11px] font-medium ${lazadaData.connected ? 'text-success' : 'text-ink-3'}`}>
              ● {lazadaData.connected ? 'Terhubung' : 'Belum terhubung'}
            </span>
          )}
        </div>

        <div className="px-5 py-5 space-y-4">
          {lazadaLoading && <div className="text-sm text-ink-3">Memuat status koneksi...</div>}
          {!lazadaLoading && lazadaData && (
            <ConnectionList
              marketplace="lazada"
              statusData={lazadaData}
              onConnect={handleConnectLazada}
              onRefresh={shop_id => api.post(`/api/lazada/oauth/refresh?shop_id=${shop_id}`).then(() => qc.invalidateQueries({ queryKey: ['lazada-status'] }))}
              onDisconnect={shop_id => lazadaDisconnectMut.mutate(shop_id)}
              refreshPending={false}
              disconnectPending={lazadaDisconnectMut.isPending}
            />
          )}
        </div>

      </div>
      </div>

      {superadmin && <KuotaDatabase />}
      <DiagnostikLazada />
    </div>
  )
}

interface KuotaDb {
  db_mb: number
  kuota_db_mb: number
  metrik_aktif: boolean
  egress: { gb: number; proyeksi_gb: number | null; kuota_gb: number } | null
  disk_persen: number | null
  galat: string | null
}

function Meter({ label, nilai, batas, teks, ket }: { label: string; nilai: number; batas: number; teks: string; ket?: string }) {
  const persen = Math.min(100, (nilai / batas) * 100)
  const warna = persen >= 95 ? 'bg-danger' : persen >= 80 ? 'bg-warning' : 'bg-accent'
  return (
    <div>
      <div className="flex justify-between text-xs"><span className="text-ink-3">{label}</span><span className="text-ink">{teks}</span></div>
      <div className="mt-1.5 h-1.5 rounded-full bg-bg-3"><div className={`h-1.5 rounded-full ${warna}`} style={{ width: `${persen}%` }} /></div>
      {ket && <div className="mt-1 text-[11px] text-ink-3">{ket}</div>}
    </div>
  )
}

function KuotaDatabase() {
  const { data } = useQuery({
    queryKey: ['kuota-database'],
    queryFn: () => api.get('/sistem/database/kuota').then(r => r.data as KuotaDb),
    staleTime: 10 * 60_000,
  })
  if (!data) return null
  const e = data.egress
  return (
    <div className="mt-5 rounded-xl border border-border bg-bg-2 p-4">
      <div className="text-sm font-medium text-ink">Kuota database (Supabase Free)</div>
      <div className="mt-3 grid gap-4 sm:grid-cols-3">
        <Meter label="Ukuran" nilai={data.db_mb} batas={data.kuota_db_mb} teks={`${data.db_mb} / ${data.kuota_db_mb} MB`} />
        {e && (
          <Meter label="Egress bulan ini" nilai={e.proyeksi_gb ?? e.gb} batas={e.kuota_gb} teks={`${e.gb} / ${e.kuota_gb} GB`}
            ket={e.proyeksi_gb != null ? `Perkiraan sebulan ${e.proyeksi_gb} GB` : 'Perkiraan muncul setelah 24 jam data'} />
        )}
        {data.disk_persen != null && (
          <Meter label="Disk" nilai={data.disk_persen} batas={100} teks={`${data.disk_persen}%`} ket="Read-only di 95%" />
        )}
      </div>
      {!data.metrik_aktif && <div className="mt-3 text-xs text-ink-3">Egress dan disk terbaca setelah SUPABASE_ACCESS_TOKEN diisi di Railway.</div>}
      {data.galat && <div className="mt-3 text-xs text-danger">Metrik Supabase gagal dibaca ({data.galat}).</div>}
    </div>
  )
}

// Hanya membaca dari Lazada. Hasilnya dasar pemetaan fee/pencairan & iklan Lazada —
// salin dan kirim ke pengembang; tidak ada yang ditulis ke toko.
function DiagnostikLazada() {
  const [hasil, setHasil] = useState<string>('')
  const [sedang, setSedang] = useState<string | null>(null)
  async function jalankan(nama: string, path: string) {
    setSedang(nama)
    try {
      const r = await api.get(path, { timeout: 120_000 })
      setHasil(JSON.stringify(r.data, null, 2))
    } catch (e: unknown) {
      const d = (e as { response?: { data?: unknown } })?.response?.data
      setHasil(JSON.stringify(d ?? String(e), null, 2))
    } finally {
      setSedang(null)
    }
  }
  return (
    <div className="mt-5 rounded-xl border border-border bg-bg-2 p-4">
      <div className="text-sm font-medium text-ink">Diagnostik Lazada</div>
      <div className="mt-3 flex flex-wrap gap-2">
        <button disabled={!!sedang} onClick={() => jalankan('keuangan', '/api/lazada/probe-keuangan?hari=180')}
          className="rounded-[10px] border border-border bg-bg-3 px-3 py-2 text-sm text-ink-2 hover:text-ink disabled:opacity-40">
          {sedang === 'keuangan' ? 'Membaca…' : 'Cek data keuangan'}
        </button>
        <button disabled={!!sedang} onClick={() => jalankan('iklan', '/api/lazada/probe-iklan?hari=90')}
          className="rounded-[10px] border border-border bg-bg-3 px-3 py-2 text-sm text-ink-2 hover:text-ink disabled:opacity-40">
          {sedang === 'iklan' ? 'Membaca…' : 'Cek data iklan'}
        </button>
        {hasil && (
          <button onClick={() => navigator.clipboard?.writeText(hasil)}
            className="rounded-[10px] border border-border px-3 py-2 text-sm text-accent">
            Salin hasil
          </button>
        )}
      </div>
      {hasil && <pre className="mt-3 max-h-80 overflow-auto rounded-lg bg-bg-3 p-3 text-[11px] text-ink-2">{hasil}</pre>}
    </div>
  )
}
