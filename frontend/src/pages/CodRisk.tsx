import { useState } from 'react'
import { usePagination } from '@/hooks/usePagination'
import Pagination from '@/components/Pagination'
import CodPesananTerbuka from '@/components/CodPesananTerbuka'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  ShieldAlert,
  PackageX,
  Users,
  Truck,
  Search,
  X,
} from 'lucide-react'

import {
  getCodRiskSummary,
  getCodRiskBuyers,
  getCodRiskAddresses,
  getCodRiskOrders,
  upsertFakeAccount,
} from '@/api'
import { useToast } from '@/components/ui'

import { fmtRp, fmtPct, fmtNum, bulanLabel, getLast6Months } from '@/utils/formatters'
import { exportToXlsx, fmtExcelRp, makeFilename } from '@/utils/export'
import MarketplaceSwitcher from '@/components/MarketplaceSwitcher'
import { useSettingsStore } from '@/store/settingsStore'
import type { CodRiskBuyer, CodRiskAddress, CodRiskOrder } from '@/types'
import Lapisan from '@/components/ui/Lapisan'

const MONTHS = getLast6Months()

type TabKey = 'buyers' | 'addresses' | 'orders'

// Pewarnaan sinyal alasan cancel: yang berbau "alamat gagal / ubah alamat"
// lebih mengindikasikan fraud eksternal; sisanya netral.
function cancelSignalClass(reason: string): string {
  const r = (reason || '').toLowerCase()
  if (r.includes('delivery failed') || r.includes('package')) return 'text-danger font-medium'
  if (r.includes('alamat') || r.includes('address'))          return 'text-warning'
  return 'text-ink-3'
}

function riskBadge(level: string, score: number) {
  if (level === 'high_risk') {
    return (
      <span className="inline-flex items-center rounded-[6px] bg-danger-bg px-2 py-0.5 text-[11px] font-medium text-danger">
        High Risk · {score}
      </span>
    )
  }

  if (level === 'mencurigakan') {
    return (
      <span className="inline-flex items-center rounded-[6px] bg-warning-bg px-2 py-0.5 text-[11px] font-medium text-warning">
        Mencurigakan · {score}
      </span>
    )
  }

  if (level === 'waspada') {
    return (
      <span className="inline-flex items-center rounded-[6px] bg-warning-bg px-2 py-0.5 text-[11px] font-medium text-warning">
        Waspada · {score}
      </span>
    )
  }

  return (
    <span className="inline-flex items-center rounded-[6px] bg-success-bg px-2 py-0.5 text-[11px] font-medium text-success">
      Aman · {score}
    </span>
  )
}

function EmptyState({ label }: { label: string }) {
  return (
    <div className="flex min-h-[160px] items-center justify-center rounded-[10px] border border-dashed border-border bg-bg-2 text-sm text-ink-3">
      {label}
    </div>
  )
}

function MiniStat({
  label,
  value,
  sub,
  icon,
  danger,
}: {
  label: string
  value: string
  sub?: string
  icon: React.ReactNode
  danger?: boolean
}) {
  return (
    <div className="rounded-[10px] border border-border bg-bg-2 p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-[11px] text-ink-3">{label}</div>
          <div className={`mt-1 text-xl font-medium ${danger ? 'text-danger' : 'text-ink'}`}>
            {value}
          </div>
          {sub && <div className="mt-1 text-xs text-ink-3">{sub}</div>}
        </div>
        <div className={`rounded-[10px] p-2 ${danger ? 'bg-danger-bg text-danger' : 'bg-bg-3 text-ink-2'}`}>
          {icon}
        </div>
      </div>
    </div>
  )
}

export default function CodRisk() {
  const [bulan, setBulan] = useState<string>(MONTHS[0])
  const [marketplace, setMarketplace] = useState<string>('')
  const [minScore, setMinScore] = useState<number>(30)
  const includeFake = useSettingsStore(s => s.includeFake)
  const [tab, setTab] = useState<TabKey>('buyers')
  const [detailBuyer, setDetailBuyer] = useState<CodRiskBuyer | null>(null)
  const [detailAddress, setDetailAddress] = useState<CodRiskAddress | null>(null)

  const periodeParam = bulan === 'all' ? undefined : bulan
  const marketplaceParam = marketplace || undefined

  const { data: summary, isLoading: loadingSummary } = useQuery({
    queryKey: ['cod-risk-summary', bulan, marketplace, includeFake],
    queryFn: () => getCodRiskSummary(periodeParam, marketplaceParam, includeFake).then(r => r.data),
  })

  const { data: buyers = [], isLoading: loadingBuyers } = useQuery({
    queryKey: ['cod-risk-buyers', bulan, marketplace, includeFake, minScore],
    queryFn: () => getCodRiskBuyers(periodeParam, marketplaceParam, includeFake, minScore, 100).then(r => r.data),
  })

  const { data: addresses = [], isLoading: loadingAddresses } = useQuery({
    queryKey: ['cod-risk-addresses', bulan, marketplace, includeFake, minScore],
    queryFn: () => getCodRiskAddresses(periodeParam, marketplaceParam, includeFake, minScore, 100).then(r => r.data),
  })

  const { data: orders = [], isLoading: loadingOrders } = useQuery({
    queryKey: ['cod-risk-orders', bulan, marketplace, includeFake],
    queryFn: () => getCodRiskOrders(periodeParam, marketplaceParam, includeFake, 150).then(r => r.data),
  })

  const periodeLabel = bulan === 'all' ? 'Semua Periode' : bulanLabel(bulan)

  return (
    <div className="w-full space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between fade-up">
        <div>
          <h1 className="font-display text-3xl text-ink">Deteksi Risiko COD</h1>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <select
            value={minScore}
            onChange={e => setMinScore(Number(e.target.value))}
            className="rounded-[10px] border border-border-2 bg-bg-2 px-3.5 py-2 text-sm text-ink"
          >
            <option value={0}>Min score 0</option>
            <option value={30}>Min score 30</option>
            <option value={60}>Min score 60</option>
            <option value={80}>Min score 80</option>
          </select>

          <MarketplaceSwitcher value={marketplace} onChange={setMarketplace} />

          <select
            value={bulan}
            onChange={e => setBulan(e.target.value)}
            className="rounded-[10px] border border-border-2 bg-bg-2 px-3.5 py-2 text-sm text-ink"
          >
            <option value="all">All Data</option>
            {MONTHS.map(m => (
              <option key={m} value={m}>
                {bulanLabel(m)}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="rounded-[10px] border border-warning/25 bg-warning-bg px-4 py-3 text-sm text-warning fade-up">
        <div className="flex gap-2">
          <AlertTriangle size={18} className="mt-0.5 shrink-0" />
          <div>
            <strong>Catatan:</strong> skor risiko ini adalah indikator awal, bukan vonis fraud final.
            Gunakan untuk prioritas pengecekan manual terhadap akun, alamat, dan order COD bermasalah.
          </div>
        </div>
      </div>

      <CodPesananTerbuka marketplace={marketplace} minScore={minScore} />

      <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 xl:grid-cols-4 fade-up-1">
        {loadingSummary ? (
          Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="h-[112px] animate-pulse rounded-[10px] bg-bg-2" />
          ))
        ) : summary ? (
          <>
            <MiniStat
              label="Total Order COD"
              value={fmtNum(summary.cod_orders)}
              sub={`${fmtNum(summary.total_orders)} total order · ${periodeLabel}`}
              icon={<Truck size={18} />}
            />
            <MiniStat
              label="COD Dibatalkan"
              value={fmtNum(summary.cod_cancelled_orders)}
              sub={`Cancel rate ${fmtPct(summary.cod_cancel_rate)}`}
              icon={<PackageX size={18} />}
              danger={summary.cod_cancelled_orders > 0}
            />
            <MiniStat
              label="Buyer Berisiko"
              value={fmtNum(summary.suspect_buyers)}
              sub={`${fmtNum(summary.high_risk_buyers)} high risk · ${fmtNum(summary.warning_buyers)} waspada`}
              icon={<Users size={18} />}
              danger={summary.suspect_buyers > 0}
            />
            <MiniStat
              label="Estimasi Kerugian Ongkir"
              value={fmtRp(summary.estimated_shipping_loss)}
              sub={`${fmtNum(summary.package_failed_orders)} package failed`}
              icon={<ShieldAlert size={18} />}
              danger={summary.estimated_shipping_loss > 0}
            />
            <MiniStat
              label="Cancel Setelah Shipped"
              value={fmtNum(summary.cancel_after_shipped_orders)}
              sub="Order COD yang sudah dikirim lalu batal/gagal."
              icon={<PackageX size={18} />}
              danger={summary.cancel_after_shipped_orders > 0}
            />
            <MiniStat
              label="Cancel Setelah Delivered"
              value={fmtNum(summary.cancel_after_delivered_orders)}
              sub="Indikasi paling kuat untuk dicek manual."
              icon={<ShieldAlert size={18} />}
              danger={summary.cancel_after_delivered_orders > 0}
            />
            <MiniStat
              label="Alamat Berisiko"
              value={fmtNum(summary.suspect_addresses)}
              sub={`${fmtNum(summary.high_risk_addresses)} high risk · ${fmtNum(summary.warning_addresses)} waspada`}
              icon={<AlertTriangle size={18} />}
            />
          </>
        ) : null}
      </div>

      {detailBuyer && (
        <BuyerDetailModal
          buyer={detailBuyer}
          bulan={periodeParam}
          marketplace={marketplaceParam}
          includeFake={includeFake}
          onClose={() => setDetailBuyer(null)}
        />
      )}
      {detailAddress && (
        <AddressDetailModal
          address={detailAddress}
          bulan={periodeParam}
          marketplace={marketplaceParam}
          includeFake={includeFake}
          onClose={() => setDetailAddress(null)}
        />
      )}

      <div className="px-4 py-2.5 bg-bg-2/50 border border-border rounded-[10px] text-[11px] text-ink-3 fade-up-2">
        Tombol <strong className="text-ink-2">"Fake"</strong> hanya untuk <strong className="text-ink-2">akun test milikmu</strong> (dikeluarkan dari penjualan; komisi yg terlanjur kebayar dihitung sbg biaya). <strong className="text-danger">Jangan</strong> fake-flag pembeli fraud, itu menyembunyikan kerugian nyata. Fraud: blokir COD di Seller Center; kerugian barang (mis. retur barang tukar) catat di <strong className="text-ink-2">Pengeluaran → kategori "kerugian_fraud"</strong>.
      </div>

      <div className="rounded-[10px] border border-border bg-bg-2 fade-up-2">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3">
          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => setTab('buyers')}
              className={`rounded-[10px] px-3 py-1.5 text-sm ${
                tab === 'buyers' ? 'bg-accent text-white' : 'bg-bg-3 text-ink-2 hover:text-ink'
              }`}
            >
              Buyer Risk
            </button>
            <button
              onClick={() => setTab('addresses')}
              className={`rounded-[10px] px-3 py-1.5 text-sm ${
                tab === 'addresses' ? 'bg-accent text-white' : 'bg-bg-3 text-ink-2 hover:text-ink'
              }`}
            >
              Address Risk
            </button>
            <button
              onClick={() => setTab('orders')}
              className={`rounded-[10px] px-3 py-1.5 text-sm ${
                tab === 'orders' ? 'bg-accent text-white' : 'bg-bg-3 text-ink-2 hover:text-ink'
              }`}
            >
              Risky Orders
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-2 text-xs text-ink-3">
              <Search size={14} />
              Data alamat dan nomor HP memakai hash/masking.
            </div>
            <button
              onClick={() => {
                if (tab === 'buyers' && buyers.length > 0) {
                  exportToXlsx(
                    buyers,
                    [
                      { key: 'buyer_username',         label: 'Username' },
                      { key: 'risk_level',             label: 'Risk Level' },
                      { key: 'risk_score',             label: 'Risk Score',      fmt: v => Number(v) },
                      { key: 'total_orders',           label: 'Total Order',     fmt: v => Number(v) },
                      { key: 'total_cod_orders',       label: 'COD Order',       fmt: v => Number(v) },
                      { key: 'cod_cancelled_orders',   label: 'COD Cancel',      fmt: v => Number(v) },
                      // Backend sudah return cancel_rate * 100 (mis. 15.0 untuk 15%),
                      // jangan multiply lagi. Sebelumnya ×100 lagi → cell jadi 1500.
                      { key: 'cod_cancel_rate',        label: 'Cancel Rate (%)', fmt: v => Number(Number(v).toFixed(1)) },
                      { key: 'package_failed_orders',  label: 'Paket Gagal',     fmt: v => Number(v) },
                      { key: 'unique_address_count',   label: 'Unique Alamat',   fmt: v => Number(v) },
                      { key: 'total_order_amount',     label: 'Total GMV (Rp)',  fmt: fmtExcelRp },
                      { key: 'estimated_shipping_loss', label: 'Est. Kerugian Ongkir (Rp)', fmt: fmtExcelRp },
                    ],
                    makeFilename('cod-risk-buyer', bulan),
                    'Buyer Risk',
                  )
                } else if (tab === 'addresses' && addresses.length > 0) {
                  exportToXlsx(
                    addresses,
                    [
                      { key: 'area_label',             label: 'Area' },
                      { key: 'address_key',            label: 'Address Key' },
                      { key: 'risk_level',             label: 'Risk Level' },
                      { key: 'risk_score',             label: 'Risk Score',      fmt: v => Number(v) },
                      { key: 'total_orders',           label: 'Total Order',     fmt: v => Number(v) },
                      { key: 'total_cod_orders',       label: 'COD Order',       fmt: v => Number(v) },
                      { key: 'cod_cancel_rate',        label: 'Cancel Rate (%)', fmt: v => Number(Number(v).toFixed(1)) },
                      { key: 'package_failed_orders',  label: 'Paket Gagal',     fmt: v => Number(v) },
                      { key: 'unique_buyer_count',     label: 'Unique Buyer',    fmt: v => Number(v) },
                      { key: 'estimated_shipping_loss', label: 'Est. Kerugian (Rp)', fmt: fmtExcelRp },
                    ],
                    makeFilename('cod-risk-alamat', bulan),
                    'Address Risk',
                  )
                } else if (tab === 'orders' && orders.length > 0) {
                  exportToXlsx(
                    orders,
                    [
                      { key: 'order_id',               label: 'Order ID' },
                      { key: 'buyer_username',         label: 'Username' },
                      { key: 'bulan',                  label: 'Bulan' },
                      { key: 'marketplace',            label: 'Marketplace' },
                      { key: 'payment_method',         label: 'Metode Bayar' },
                      { key: 'order_status',           label: 'Status Order' },
                      { key: 'cancel_reason',          label: 'Alasan Cancel',  fmt: v => String(v ?? '-') },
                      { key: 'area_label',             label: 'Area' },
                      { key: 'order_amount',           label: 'Nilai Order (Rp)', fmt: fmtExcelRp },
                      { key: 'estimated_shipping_loss', label: 'Est. Kerugian (Rp)', fmt: fmtExcelRp },
                    ],
                    makeFilename('cod-risk-order', bulan),
                    'Risky Orders',
                  )
                }
              }}
              disabled={
                (tab === 'buyers' && buyers.length === 0) ||
                (tab === 'addresses' && addresses.length === 0) ||
                (tab === 'orders' && orders.length === 0)
              }
              className="shrink-0 flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-lg border border-border bg-bg-3 text-ink-2 hover:text-ink hover:border-border-2 transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <span>↓</span> Export Excel
            </button>
          </div>
        </div>

        <div className="p-4">
          {tab === 'buyers' && (
            loadingBuyers ? (
              <EmptyState label="Memuat data buyer risk..." />
            ) : buyers.length ? (
              <BuyerTable rows={buyers} onSelect={setDetailBuyer} />
            ) : (
              <EmptyState label="Tidak ada buyer dengan skor sesuai filter." />
            )
          )}

          {tab === 'addresses' && (
            loadingAddresses ? (
              <EmptyState label="Memuat data address risk..." />
            ) : addresses.length ? (
              <AddressTable rows={addresses} onSelect={setDetailAddress} />
            ) : (
              <EmptyState label="Tidak ada alamat dengan skor sesuai filter." />
            )
          )}

          {tab === 'orders' && (
            loadingOrders ? (
              <EmptyState label="Memuat data order bermasalah..." />
            ) : orders.length ? (
              <OrderTable rows={orders} />
            ) : (
              <EmptyState label="Tidak ada risky order pada periode ini." />
            )
          )}
        </div>
      </div>
    </div>
  )
}

function BuyerTable({ rows, onSelect }: { rows: CodRiskBuyer[]; onSelect: (r: CodRiskBuyer) => void }) {
  const pg = usePagination(rows)
  const qc = useQueryClient()
  const toast = useToast()
  const [flagging, setFlagging] = useState<string | null>(null)

  async function flagAsFake(r: CodRiskBuyer) {
    // Prioritas pola: user_id (kalau ada) → match seluruh order user via buyer_user_id;
    // fallback ke buyer_username (kalau dari upload manual yg masked).
    const pola = (r.buyer_user_id || r.buyer_username || '').trim()
    if (!pola) { toast.error('Tidak ada user_id / username untuk ditandai'); return }
    const label = r.recipient_name || pola
    if (!confirm(`Tandai "${label}" (${pola}) sebagai fake order? Semua ordernya akan di-flag.`)) return
    setFlagging(pola)
    try {
      await upsertFakeAccount({
        pola_username: pola,
        marketplace: r.marketplace || 'all',
        keterangan: r.recipient_name ? `Auto dari COD Risk · ${r.recipient_name}` : 'Auto dari COD Risk',
      })
      toast.success(`Ditandai sebagai fake, order ter-flag otomatis`)
      qc.invalidateQueries({ queryKey: ['cod-risk-summary'] })
      qc.invalidateQueries({ queryKey: ['cod-risk-buyers'] })
      qc.invalidateQueries({ queryKey: ['cod-risk-addresses'] })
      qc.invalidateQueries({ queryKey: ['cod-risk-orders'] })
      qc.invalidateQueries({ queryKey: ['fakes'] })
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : 'Gagal menandai')
    } finally { setFlagging(null) }
  }

  return (
    <div>
      <div className="space-y-3 md:hidden">
        {pg.paged.map(r => (
          <div key={r.buyer_username} className="space-y-2 rounded-lg border border-border p-3 text-sm break-words">
            <div className="font-medium text-ink">{r.recipient_name || r.buyer_username || '-'}</div>
            {r.recipient_name && <div className="text-xs text-ink-3">{r.buyer_user_id || r.buyer_username}</div>}
            {riskBadge(r.risk_level, r.risk_score)}
            {r.top_cancel_reason && <p className={cancelSignalClass(r.top_cancel_reason)}>{r.top_cancel_by ? `${r.top_cancel_by} · ` : ''}{r.top_cancel_reason}</p>}
            <p>COD / total: {fmtNum(r.total_cod_orders)} / {fmtNum(r.total_orders)} · Cancel: {fmtPct(r.cod_cancel_rate)}</p>
            <p>Paket gagal: {fmtNum(r.package_failed_orders)} · Batal setelah dikirim: {fmtNum(r.cancel_after_shipped_orders)}</p>
            <p>Alamat: {fmtNum(r.unique_address_count)} · Nomor HP: {fmtNum(r.unique_phone_count)}</p>
            <p>Estimasi loss: {fmtRp(r.estimated_shipping_loss)}</p>
            <p>Area: {r.sample_areas?.join(' · ') || '-'}</p>
            <div className="flex flex-wrap gap-2">
              <button onClick={() => onSelect(r)} className="rounded-lg border border-border bg-bg-3 px-3 py-2">Lihat Order</button>
              <button onClick={() => flagAsFake(r)} disabled={flagging === (r.buyer_user_id || r.buyer_username)} className="rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-danger disabled:opacity-60">Tandai fake</button>
            </div>
          </div>
        ))}
      </div>
      <div className="hidden overflow-x-auto md:block">
        <table className="w-full min-w-[1020px] border-collapse text-sm">
          <thead>
            <tr>
              {[
                'Buyer',
                'Risk',
                'COD',
                'Cancel Rate',
                'Package Failed',
                'Cancel Shipped',
                'Alamat',
                'Nomor HP',
                'Estimasi Loss',
                'Area Sampel',
                '',
              ].map(h => (
                <th key={h} className="border-b border-border px-3 py-2 text-left text-[11px] font-medium text-ink-3">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pg.paged.map((r, i) => (
              <tr key={r.buyer_username} className={`border-b border-border ${i % 2 ? 'bg-bg/50' : ''}`}>
                <td className="px-3 py-2 text-xs text-ink align-top">
                  {r.recipient_name
                    ? <>
                        <div className="font-medium text-ink">{r.recipient_name}</div>
                        <div className="font-mono text-[11px] text-ink-3 mt-0.5">{r.buyer_user_id || r.buyer_username}</div>
                      </>
                    : <div className="font-mono">{r.buyer_username || '-'}</div>}
                  {r.top_cancel_reason && (
                    <div
                      className={`text-[11px] mt-1 truncate max-w-[240px] ${cancelSignalClass(r.top_cancel_reason)}`}
                      title={[
                        `${r.top_cancel_by || '?'} · ${r.top_cancel_reason}`,
                        r.top_payment_method && `Bayar: ${r.top_payment_method}`,
                        r.top_delivery_option && `Kurir: ${r.top_delivery_option}`,
                      ].filter(Boolean).join('\n')}
                    >
                      {r.top_cancel_by ? `${r.top_cancel_by} · ` : ''}{r.top_cancel_reason}
                    </div>
                  )}
                </td>
                <td className="px-3 py-2">{riskBadge(r.risk_level, r.risk_score)}</td>
                <td className="px-3 py-2 text-ink-2">
                  {fmtNum(r.total_cod_orders)} / {fmtNum(r.total_orders)}
                </td>
                <td className="px-3 py-2 font-medium text-danger">{fmtPct(r.cod_cancel_rate)}</td>
                <td className="px-3 py-2 text-ink-2">{fmtNum(r.package_failed_orders)}</td>
                <td className="px-3 py-2 text-ink-2">{fmtNum(r.cancel_after_shipped_orders)}</td>
                <td className="px-3 py-2 text-ink-2">{fmtNum(r.unique_address_count)}</td>
                <td className="px-3 py-2 text-ink-2">{fmtNum(r.unique_phone_count)}</td>
                <td className="px-3 py-2 font-medium text-danger">{fmtRp(r.estimated_shipping_loss)}</td>
                <td className="px-3 py-2 text-xs text-ink-3">
                  {r.sample_areas?.length ? r.sample_areas.join(' · ') : '-'}
                </td>
                <td className="px-3 py-2 text-right whitespace-nowrap">
                  <div className="inline-flex items-center gap-1.5">
                    <button
                      onClick={() => onSelect(r)}
                      className="rounded-[8px] border border-border bg-bg-3 px-2.5 py-1 text-[11px] font-medium text-ink-2 hover:border-border-2 hover:text-ink transition-colors"
                    >
                      Lihat Order
                    </button>
                    <button
                      onClick={() => flagAsFake(r)}
                      disabled={flagging === (r.buyer_user_id || r.buyer_username)}
                      className="rounded-[8px] border border-danger/40 bg-danger/10 px-2.5 py-1 text-[11px] font-medium text-danger hover:bg-danger/20 transition-colors disabled:opacity-60"
                      title="Tambahkan ke fake order, semua ordernya akan di-flag"
                    >
                      Tandai fake
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pagination
        page={pg.page} totalPages={pg.totalPages} pageSize={pg.pageSize}
        totalItems={pg.totalItems} startIdx={pg.startIdx} endIdx={pg.endIdx}
        onPageChange={pg.goTo} onPageSizeChange={pg.changePageSize}
      />
    </div>
  )
}

function AddressTable({ rows, onSelect }: { rows: CodRiskAddress[]; onSelect: (r: CodRiskAddress) => void }) {
  const pg = usePagination(rows)
  return (
    <div>
      <div className="space-y-3 md:hidden">
        {pg.paged.map(r => (
          <div key={r.address_key} className="space-y-2 rounded-lg border border-border p-3 text-sm break-words">
            <div className="font-medium text-ink">{r.area_label || '-'}</div>
            {riskBadge(r.risk_level, r.risk_score)}
            <p>Buyer berbeda: {fmtNum(r.unique_buyer_count)} · COD: {fmtNum(r.total_cod_orders)}</p>
            <p>Cancel: {fmtPct(r.cod_cancel_rate)} · Paket gagal: {fmtNum(r.package_failed_orders)}</p>
            <p>Batal setelah dikirim: {fmtNum(r.cancel_after_shipped_orders)} · Nomor HP: {fmtNum(r.unique_phone_count)}</p>
            <p>Estimasi loss: {fmtRp(r.estimated_shipping_loss)}</p>
            <p className="break-all text-xs text-ink-3">Hash alamat: {r.address_key}</p>
            <button onClick={() => onSelect(r)} className="rounded-lg border border-border bg-bg-3 px-3 py-2">Lihat Order</button>
          </div>
        ))}
      </div>
      <div className="hidden overflow-x-auto md:block">
        <table className="w-full min-w-[1020px] border-collapse text-sm">
          <thead>
            <tr>
              {[
                'Area',
                'Risk',
                'Buyer Berbeda',
                'COD',
                'Cancel Rate',
                'Package Failed',
                'Cancel Shipped',
                'Nomor HP',
                'Estimasi Loss',
                'Hash Alamat',
                '',
              ].map(h => (
                <th key={h} className="border-b border-border px-3 py-2 text-left text-[11px] font-medium text-ink-3">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pg.paged.map((r, i) => (
              <tr key={r.address_key} className={`border-b border-border ${i % 2 ? 'bg-bg/50' : ''}`}>
                <td className="px-3 py-2 text-ink">{r.area_label || '-'}</td>
                <td className="px-3 py-2">{riskBadge(r.risk_level, r.risk_score)}</td>
                <td className="px-3 py-2 text-ink-2">{fmtNum(r.unique_buyer_count)}</td>
                <td className="px-3 py-2 text-ink-2">{fmtNum(r.total_cod_orders)}</td>
                <td className="px-3 py-2 font-medium text-danger">{fmtPct(r.cod_cancel_rate)}</td>
                <td className="px-3 py-2 text-ink-2">{fmtNum(r.package_failed_orders)}</td>
                <td className="px-3 py-2 text-ink-2">{fmtNum(r.cancel_after_shipped_orders)}</td>
                <td className="px-3 py-2 text-ink-2">{fmtNum(r.unique_phone_count)}</td>
                <td className="px-3 py-2 font-medium text-danger">{fmtRp(r.estimated_shipping_loss)}</td>
                <td className="px-3 py-2 font-mono text-[11px] text-ink-3">{r.address_key}</td>
                <td className="px-3 py-2 text-right">
                  <button
                    onClick={() => onSelect(r)}
                    className="rounded-[8px] border border-border bg-bg-3 px-2.5 py-1 text-[11px] font-medium text-ink-2 hover:border-border-2 hover:text-ink transition-colors"
                  >
                    Lihat Order
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pagination
        page={pg.page} totalPages={pg.totalPages} pageSize={pg.pageSize}
        totalItems={pg.totalItems} startIdx={pg.startIdx} endIdx={pg.endIdx}
        onPageChange={pg.goTo} onPageSizeChange={pg.changePageSize}
      />
    </div>
  )
}

function MobileOrders({ rows, detail = false }: { rows: CodRiskOrder[]; detail?: boolean }) {
  return (
    <div className="space-y-3 md:hidden">
      {rows.map(r => (
        <div key={r.order_id} className="space-y-2 break-words rounded-lg border border-border p-3 text-sm text-ink-2">
          <p className="font-mono text-ink">...{r.order_id.slice(-10)}</p>
          {!detail && <p>Buyer: {r.buyer_username || '-'}</p>}
          <p>Status: {r.order_status || '-'} · Kurir: {r.shipping_provider_name || '-'}</p>
          <p>Alasan batal: {r.cancel_reason || '-'}</p>
          {!detail && <p>Area: {r.area_label || '-'}{r.detail_address && r.detail_address !== r.area_label ? ` · ${r.detail_address}` : ''}</p>}
          <p>Nilai: {fmtRp(r.order_amount)} · Estimasi loss: {fmtRp(r.estimated_shipping_loss)}</p>
          <div className="flex flex-wrap gap-1 text-xs">
            {r.is_package_failed && <span className="rounded-[6px] bg-danger-bg px-2 py-0.5 text-danger">Package failed</span>}
            {r.is_cancel_after_shipped && <span className="rounded-[6px] bg-warning-bg px-2 py-0.5 text-warning">After shipped</span>}
            {r.is_cancel_after_delivered && <span className="rounded-[6px] bg-danger-bg px-2 py-0.5 text-danger">After delivered</span>}
            {!detail && r.is_fake_order && <span className="rounded-[6px] bg-bg-3 px-2 py-0.5 text-ink-3">Fake checkout</span>}
          </div>
        </div>
      ))}
    </div>
  )
}

function OrderMiniTable({ rows, isLoading }: { rows: CodRiskOrder[]; isLoading: boolean }) {
  if (isLoading) {
    return (
      <div className="space-y-2 py-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="h-10 animate-pulse rounded-[8px] bg-bg-3" />
        ))}
      </div>
    )
  }

  if (!rows.length) {
    return (
      <div className="flex min-h-[100px] items-center justify-center text-sm text-ink-3">
        Tidak ada order COD bermasalah ditemukan.
      </div>
    )
  }

  return (
    <>
    <MobileOrders rows={rows} detail />
    <div className="hidden overflow-x-auto md:block">
      <table className="w-full min-w-[680px] border-collapse text-sm">
        <thead>
          <tr className="border-b border-border">
            {['Order ID', 'Status', 'Cancel Reason', 'Kurir', 'Nilai', 'Est. Loss', 'Flags'].map(h => (
              <th key={h} className="px-3 py-2 text-left text-[11px] font-medium text-ink-3">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.order_id} className={`border-b border-border ${i % 2 ? 'bg-bg-3/50' : ''}`}>
              <td className="px-3 py-2.5 font-mono text-[11px] text-ink-2">
                ...{r.order_id.slice(-10)}
              </td>
              <td className="px-3 py-2.5 text-xs text-ink-2">{r.order_status || '-'}</td>
              <td className="px-3 py-2.5 max-w-[180px] text-[11px] text-ink-3">{r.cancel_reason || '-'}</td>
              <td className="px-3 py-2.5 text-[11px] text-ink-3">{r.shipping_provider_name || '-'}</td>
              <td className="px-3 py-2.5 text-right text-xs text-ink-2">{fmtRp(r.order_amount)}</td>
              <td className="px-3 py-2.5 text-right text-xs font-medium text-danger">
                {r.estimated_shipping_loss > 0 ? fmtRp(r.estimated_shipping_loss) : <span className="text-ink-3 font-normal">Rp 0</span>}
              </td>
              <td className="px-3 py-2.5">
                <div className="flex flex-wrap gap-1">
                  {r.is_cancel_after_delivered && (
                    <span className="rounded-[6px] bg-danger-bg px-1.5 py-0.5 text-[11px] text-danger">After delivered</span>
                  )}
                  {r.is_cancel_after_shipped && (
                    <span className="rounded-[6px] bg-warning-bg px-1.5 py-0.5 text-[11px] text-warning">After shipped</span>
                  )}
                  {r.is_package_failed && (
                    <span className="rounded-[6px] bg-danger-bg px-1.5 py-0.5 text-[11px] text-danger">Package failed</span>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    </>
  )
}

function BuyerDetailModal({
  buyer,
  bulan,
  marketplace,
  includeFake,
  onClose,
}: {
  buyer: CodRiskBuyer
  bulan?: string
  marketplace?: string
  includeFake: boolean
  onClose: () => void
}) {
  const { data: orders = [], isLoading } = useQuery({
    queryKey: ['cod-risk-buyer-orders', buyer.buyer_username, bulan, marketplace, includeFake],
    queryFn: () =>
      getCodRiskOrders(bulan, marketplace, includeFake, 200, buyer.buyer_username).then(r => r.data),
  })

  return (
    <Lapisan className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-sm">
      <div className="max-h-[90vh] w-full max-w-4xl overflow-y-auto rounded-2xl border border-border bg-bg shadow-2xl">
        <div className="sticky top-0 z-10 flex items-start justify-between border-b border-border bg-bg px-5 py-4">
          <div>
            <div className="flex flex-wrap items-center gap-2.5 break-all">
              <h3 className="text-base font-medium text-ink font-mono">{buyer.buyer_username || '(unknown)'}</h3>
              {riskBadge(buyer.risk_level, buyer.risk_score)}
            </div>
            <p className="mt-1 text-xs text-ink-3">
              Riwayat order COD bermasalah dari buyer ini
            </p>
          </div>
          <button aria-label="Tutup"
            onClick={onClose}
            className="rounded-lg border border-border p-1.5 text-ink-2 hover:bg-bg-3"
          >
            <X size={16} />
          </button>
        </div>

        <div className="grid grid-cols-2 gap-3 border-b border-border p-4 sm:grid-cols-4">
          <div className="rounded-[8px] bg-bg-2 p-3">
            <div className="text-[11px] text-ink-3">Total order</div>
            <div className="mt-0.5 text-lg font-medium text-ink">{fmtNum(buyer.total_orders)}</div>
            <div className="text-[11px] text-ink-3">{fmtNum(buyer.total_cod_orders)} COD</div>
          </div>
          <div className="rounded-[8px] bg-bg-2 p-3">
            <div className="text-[11px] text-ink-3">COD cancel rate</div>
            <div className="mt-0.5 text-lg font-medium text-danger">{fmtPct(buyer.cod_cancel_rate)}</div>
            <div className="text-[11px] text-ink-3">{fmtNum(buyer.cod_cancelled_orders)} batal</div>
          </div>
          <div className="rounded-[8px] bg-bg-2 p-3">
            <div className="text-[11px] text-ink-3">Package failed</div>
            <div className="mt-0.5 text-lg font-medium text-danger">{fmtNum(buyer.package_failed_orders)}</div>
            <div className="text-[11px] text-ink-3">{fmtNum(buyer.cancel_after_shipped_orders)} after shipped</div>
          </div>
          <div className="rounded-[8px] bg-bg-2 p-3">
            <div className="text-[11px] text-ink-3">Est. kerugian</div>
            <div className="mt-0.5 text-lg font-medium text-danger">{fmtRp(buyer.estimated_shipping_loss)}</div>
            <div className="text-[11px] text-ink-3">{fmtNum(buyer.unique_address_count)} alamat berbeda</div>
          </div>
        </div>

        {buyer.sample_areas?.length > 0 && (
          <div className="border-b border-border px-4 py-3">
            <span className="text-[11px] text-ink-3 mr-2">Area:</span>
            <span className="text-xs text-ink-2">{buyer.sample_areas.join(' · ')}</span>
          </div>
        )}

        <div className="p-4">
          <div className="mb-2 flex items-center justify-between">
            <h4 className="text-xs font-medium text-ink-3">
              Daftar Order COD Bermasalah
            </h4>
            {!isLoading && (
              <span className="text-xs text-ink-3">{orders.length} order</span>
            )}
          </div>
          <OrderMiniTable rows={orders} isLoading={isLoading} />
        </div>
      </div>
    </Lapisan>
  )
}

function AddressDetailModal({
  address,
  bulan,
  marketplace,
  includeFake,
  onClose,
}: {
  address: CodRiskAddress
  bulan?: string
  marketplace?: string
  includeFake: boolean
  onClose: () => void
}) {
  const { data: orders = [], isLoading } = useQuery({
    queryKey: ['cod-risk-address-orders', address.address_key, bulan, marketplace, includeFake],
    queryFn: () =>
      getCodRiskOrders(bulan, marketplace, includeFake, 200, undefined, address.address_key).then(r => r.data),
  })

  return (
    <Lapisan className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-sm">
      <div className="max-h-[90vh] w-full max-w-4xl overflow-y-auto rounded-2xl border border-border bg-bg shadow-2xl">
        <div className="sticky top-0 z-10 flex items-start justify-between border-b border-border bg-bg px-5 py-4">
          <div>
            <div className="flex flex-wrap items-center gap-2.5 break-all">
              <h3 className="text-base font-medium text-ink">{address.area_label || 'Area tidak diketahui'}</h3>
              {riskBadge(address.risk_level, address.risk_score)}
            </div>
            <p className="mt-1 break-all font-mono text-[11px] text-ink-3">{address.address_key}</p>
          </div>
          <button aria-label="Tutup"
            onClick={onClose}
            className="rounded-lg border border-border p-1.5 text-ink-2 hover:bg-bg-3"
          >
            <X size={16} />
          </button>
        </div>

        <div className="grid grid-cols-2 gap-3 border-b border-border p-4 sm:grid-cols-4">
          <div className="rounded-[8px] bg-bg-2 p-3">
            <div className="text-[11px] text-ink-3">Buyer berbeda</div>
            <div className="mt-0.5 text-lg font-medium text-ink">{fmtNum(address.unique_buyer_count)}</div>
            <div className="text-[11px] text-ink-3">{fmtNum(address.unique_phone_count)} no. HP berbeda</div>
          </div>
          <div className="rounded-[8px] bg-bg-2 p-3">
            <div className="text-[11px] text-ink-3">COD cancel rate</div>
            <div className="mt-0.5 text-lg font-medium text-danger">{fmtPct(address.cod_cancel_rate)}</div>
            <div className="text-[11px] text-ink-3">{fmtNum(address.cod_cancelled_orders)} batal</div>
          </div>
          <div className="rounded-[8px] bg-bg-2 p-3">
            <div className="text-[11px] text-ink-3">Package failed</div>
            <div className="mt-0.5 text-lg font-medium text-danger">{fmtNum(address.package_failed_orders)}</div>
            <div className="text-[11px] text-ink-3">{fmtNum(address.cancel_after_shipped_orders)} after shipped</div>
          </div>
          <div className="rounded-[8px] bg-bg-2 p-3">
            <div className="text-[11px] text-ink-3">Est. kerugian</div>
            <div className="mt-0.5 text-lg font-medium text-danger">{fmtRp(address.estimated_shipping_loss)}</div>
            <div className="text-[11px] text-ink-3">{fmtNum(address.total_cod_orders)} order COD</div>
          </div>
        </div>

        {address.sample_buyers?.length > 0 && (
          <div className="border-b border-border px-4 py-3">
            <span className="text-[11px] text-ink-3 mr-2">Buyer sampel:</span>
            <span className="text-xs font-mono text-ink-2">{address.sample_buyers.join(' · ')}</span>
          </div>
        )}

        <div className="p-4">
          <div className="mb-2 flex items-center justify-between">
            <h4 className="text-xs font-medium text-ink-3">
              Daftar Order COD Bermasalah ke Alamat Ini
            </h4>
            {!isLoading && (
              <span className="text-xs text-ink-3">{orders.length} order</span>
            )}
          </div>
          <OrderMiniTable rows={orders} isLoading={isLoading} />
        </div>
      </div>
    </Lapisan>
  )
}

function OrderTable({ rows }: { rows: CodRiskOrder[] }) {
  const pg = usePagination(rows)
  return (
    <div>
      <MobileOrders rows={pg.paged} />
      <div className="hidden overflow-x-auto md:block">
        <table className="w-full min-w-[1100px] border-collapse text-sm">
          <thead>
            <tr>
              {[
                'Order',
                'Buyer',
                'Status',
                'Cancel Reason',
                'Area',
                'Kurir',
                'Order Amount',
                'Estimasi Loss',
                'Flags',
              ].map(h => (
                <th key={h} className="border-b border-border px-3 py-2 text-left text-[11px] font-medium text-ink-3">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pg.paged.map((r, i) => (
              <tr key={r.order_id} className={`border-b border-border ${i % 2 ? 'bg-bg/50' : ''}`}>
                <td className="px-3 py-2 font-mono text-xs text-ink">...{r.order_id.slice(-10)}</td>
                <td className="px-3 py-2 font-mono text-xs text-ink-2">{r.buyer_username || '-'}</td>
                <td className="px-3 py-2 text-ink-2">{r.order_status || '-'}</td>
                <td className="px-3 py-2 max-w-[280px] text-xs text-ink-2">{r.cancel_reason || '-'}</td>
                <td className="px-3 py-2 max-w-[240px] text-xs text-ink-3">
                  <div>{r.area_label || '-'}</div>
                  {/* Detail address — masked di manual TikTok upload, un-masked di API sync */}
                  {r.detail_address && r.detail_address !== r.area_label && (
                    <div className="mt-0.5 text-[11px] text-ink-3/70 max-w-[240px] truncate" title={r.detail_address}>
                      {r.detail_address}
                    </div>
                  )}
                </td>
                <td className="px-3 py-2 text-xs text-ink-2">{r.shipping_provider_name || '-'}</td>
                <td className="px-3 py-2 text-right text-ink-2">{fmtRp(r.order_amount)}</td>
                <td className="px-3 py-2 text-right font-medium text-danger">{fmtRp(r.estimated_shipping_loss)}</td>
                <td className="px-3 py-2">
                  <div className="flex flex-wrap gap-1">
                    {r.is_package_failed && (
                      <span className="rounded-[6px] bg-danger-bg px-2 py-0.5 text-[11px] text-danger">
                        Package failed
                      </span>
                    )}
                    {r.is_cancel_after_shipped && (
                      <span className="rounded-[6px] bg-warning-bg px-2 py-0.5 text-[11px] text-warning">
                        After shipped
                      </span>
                    )}
                    {r.is_cancel_after_delivered && (
                      <span className="rounded-[6px] bg-danger-bg px-2 py-0.5 text-[11px] text-danger">
                        After delivered
                      </span>
                    )}
                    {r.is_fake_order && (
                      <span className="rounded-[6px] bg-bg-3 px-2 py-0.5 text-[11px] text-ink-3">
                        Fake checkout
                      </span>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pagination
        page={pg.page} totalPages={pg.totalPages} pageSize={pg.pageSize}
        totalItems={pg.totalItems} startIdx={pg.startIdx} endIdx={pg.endIdx}
        onPageChange={pg.goTo} onPageSizeChange={pg.changePageSize}
      />
    </div>
  )
}