import { useState } from 'react'
import { useQuery, keepPreviousData } from '@tanstack/react-query'
import FakeOrderAnalysis from '@/components/FakeOrderAnalysis'
import MarketplaceSwitcher from '@/components/MarketplaceSwitcher'
import { getFakeOrders } from '@/api'
import { fmtRp, fmtNum, bulanLabel, getLast6Months } from '@/utils/formatters'
import { PAGE_SIZE_OPTIONS, DEFAULT_PAGE_SIZE } from '@/hooks/usePagination'
import type { FakeOrderDetailRow } from '@/types'
import Lapisan from '@/components/ui/Lapisan'

const MONTHS = getLast6Months()

export default function FakeOrder() {
  const [bulan, setBulan] = useState<string>(MONTHS[0])
  const [marketplace, setMarketplace] = useState<string>('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE)
  const [selected, setSelected] = useState<FakeOrderDetailRow | null>(null)

  const periodeParam = bulan === 'all' ? undefined : bulan

  const { data, isLoading, isError } = useQuery({
    queryKey: ['fake-orders-list', bulan, marketplace, search, page, pageSize],
    queryFn: () =>
      getFakeOrders({
        bulan: periodeParam,
        marketplace: marketplace || undefined,
        q: search || undefined,
        limit: pageSize,
        offset: (page - 1) * pageSize,
      }).then(r => r.data),
    placeholderData: keepPreviousData,
  })

  const rows = data?.items ?? []
  const total = data?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / pageSize))

  function handleBulanChange(val: string) { setBulan(val); setPage(1) }
  function handleMarketplaceChange(val: string) { setMarketplace(val); setPage(1) }
  function handleSearchChange(val: string) { setSearch(val); setPage(1) }
  function handlePageSizeChange(size: number) { setPageSize(size); setPage(1) }

  return (
    <div className="w-full px-4 py-6 sm:px-6 lg:px-8 space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between fade-up">
        <div>
          <h1 className="font-display text-3xl text-ink">Fake Order</h1>
        </div>

        <div className="flex flex-wrap gap-2.5">
          <input
            value={search}
            onChange={e => handleSearchChange(e.target.value)}
            placeholder="Cari"
            className="w-full sm:w-[260px] bg-bg-2 border border-border-2 text-ink text-sm rounded-[10px] px-3.5 py-2"
          />

          <MarketplaceSwitcher value={marketplace} onChange={handleMarketplaceChange} />

          <select
            value={bulan}
            onChange={e => handleBulanChange(e.target.value)}
            className="w-full sm:w-auto bg-bg-2 border border-border-2 text-ink text-sm rounded-[10px] px-3.5 py-2 cursor-pointer"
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

      <FakeOrderAnalysis bulan={periodeParam} marketplace={marketplace} />

      <section className="rounded-[10px] border border-border bg-bg-2 fade-up-3">
        <div className="flex flex-col gap-1 border-b border-border px-5 py-3.5 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-sm font-medium text-ink">
              Detail Fake Order
            </h2>
            <p className="mt-1 text-xs text-ink-3">
              {data
                ? `${fmtNum(total)} item fake order ditemukan, halaman ${page} dari ${totalPages}`
                : 'Daftar order fake'}
            </p>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="kartu-hp w-full min-w-[1100px] text-sm border-collapse">
            <thead>
              <tr>
                {[
                  { label: 'Order', right: false },
                  { label: 'Username', right: false },
                  { label: 'SKU', right: false },
                  { label: 'Qty', right: true },
                  { label: 'Net Sales', right: true },
                  { label: 'Fee Dibayar ke MP', right: true },
                  { label: 'Status', right: false },
                  { label: 'Bulan', right: false },
                  { label: '', right: false },
                ].map(({ label, right }) => (
                  <th
                    key={label}
                    className={`px-4 py-2.5 text-[11px] font-medium text-ink-3 border-b border-border ${
                      right ? 'text-right' : 'text-left'
                    }`}
                  >
                    {label}
                  </th>
                ))}
              </tr>
            </thead>

            <tbody>
              {isLoading ? (
                Array.from({ length: 8 }).map((_, i) => (
                  <tr key={i} className="border-b border-border">
                    {Array.from({ length: 9 }).map((__, j) => (
                      <td key={j} className="px-4 py-3">
                        <div className="h-3 w-3/4 animate-pulse rounded bg-bg-3" />
                      </td>
                    ))}
                  </tr>
                ))
              ) : isError ? (
                <tr>
                  <td colSpan={9} className="py-10 text-center text-sm text-danger">
                    Gagal memuat detail fake order.
                  </td>
                </tr>
              ) : rows.length === 0 ? (
                <tr>
                  <td colSpan={9} className="py-10 text-center text-sm text-ink-3">
                    Tidak ada fake order.
                  </td>
                </tr>
              ) : (
                rows.map(row => (
                  <tr
                    key={row.order_item_key}
                    className="border-b border-border hover:bg-bg-3/60"
                  >
                    <td className="px-4 py-3 font-mono text-xs text-ink-2">
                      ...{row.order_id.slice(-10)}
                    </td>
                    <td className="px-4 py-3 font-medium text-ink">
                      {row.buyer_username || '-'}
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-medium text-ink">{row.seller_sku}</div>
                      <div className="mt-0.5 line-clamp-1 text-xs text-ink-3">
                        {row.product_name || '-'}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-right text-ink-2">
                      {fmtNum(row.quantity)}
                    </td>
                    <td className="px-4 py-3 text-right text-ink-2">
                      {fmtRp(row.net_sales)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      {row.fee_cost > 0 ? (
                        <span className="font-medium text-danger">{fmtRp(row.fee_cost)}</span>
                      ) : (
                        <span className="text-ink-3 text-xs">Rp 0 (batal)</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-ink-2">
                      {row.order_status || '-'}
                    </td>
                    <td className="px-4 py-3 text-ink-2">
                      {row.bulan || '-'}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <button
                        type="button"
                        onClick={() => setSelected(row)}
                        className="rounded-[10px] border border-border bg-bg-3 px-3 py-1.5 text-xs font-medium text-ink-2 hover:text-ink"
                      >
                        Detail
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <PaginationServerSide
          page={page}
          pageSize={pageSize}
          total={total}
          totalPages={totalPages}
          onPageChange={setPage}
          onPageSizeChange={handlePageSizeChange}
        />
      </section>

      {selected && (
        <FakeOrderDetailModal
          row={selected}
          onClose={() => setSelected(null)}
        />
      )}
    </div>
  )
}

function FakeOrderDetailModal({
  row,
  onClose,
}: {
  row: FakeOrderDetailRow
  onClose: () => void
}) {
  return (
    <Lapisan className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-sm">
      <div className="max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-2xl border border-border bg-bg shadow-2xl">
        <div className="flex items-start justify-between border-b border-border px-5 py-4">
          <div>
            <h3 className="text-base font-medium text-ink">
              Detail Fake Order
            </h3>
            <p className="mt-1 font-mono text-xs text-ink-3">
              {row.order_id}
            </p>
          </div>

          <button
            onClick={onClose}
            className="rounded-lg border border-border px-3 py-1.5 text-xs text-ink-2 hover:bg-bg-3"
          >
            Tutup
          </button>
        </div>

        <div className="grid gap-3 p-5 sm:grid-cols-2">
          <Info label="Username" value={row.buyer_username} />
          <Info label="Marketplace" value={row.marketplace} />
          <Info label="SKU" value={row.seller_sku} />
          <Info label="Variasi" value={row.variation} />
          <Info label="Produk" value={row.product_name} wide />
          <Info label="Status Order" value={row.order_status} />
          <Info label="Substatus" value={row.order_substatus} />
          <Info label="Payment Method" value={row.payment_method} />
          <Info label="Net Sales (omzet hilang)" value={fmtRp(row.net_sales)} />
          <Info label="Settlement Diterima Seller" value={fmtRp(row.settlement_amount)} />

          <div className="sm:col-span-2 rounded-[10px] border border-danger/30 bg-danger-bg p-3">
            <div className="text-[11px] text-danger/70 mb-2">
              Biaya Ditanggung Seller
            </div>
            <div className="grid grid-cols-3 gap-3">
              <div>
                <div className="text-[11px] text-ink-3">Total fee</div>
                <div className="mt-0.5 text-sm font-medium text-danger">{fmtRp(row.fee_cost)}</div>
              </div>
              <div>
                <div className="text-[11px] text-ink-3">Komisi marketplace</div>
                <div className="mt-0.5 text-sm font-medium text-ink">{row.platform_commission > 0 ? fmtRp(row.platform_commission) : '-'}</div>
              </div>
              <div>
                <div className="text-[11px] text-ink-3">Komisi affiliator</div>
                <div className="mt-0.5 text-sm font-medium text-ink">{row.affiliate_commission > 0 ? fmtRp(row.affiliate_commission) : '-'}</div>
              </div>
            </div>
            {row.fee_cost === 0 && (
              <p className="mt-2 text-[11px] text-ink-3">
                Fee = Rp 0 karena order dibatalkan sebelum settlement, tidak ada potongan ke seller.
              </p>
            )}
          </div>
          <Info label="Penerima" value={row.recipient_name} />
          <Info label="No HP" value={row.recipient_phone} />
          <Info label="Provinsi" value={row.province} />
          <Info label="Kota" value={row.city} />
          <Info label="Kecamatan" value={row.district} />
          <Info label="Desa" value={row.village} />
          <Info label="Alamat" value={row.detail_address} wide />
          <Info label="Tracking ID" value={row.tracking_id} />
          <Info label="Kurir" value={row.shipping_provider_name} />
          <Info label="Delivery Option" value={row.delivery_option} />
        </div>
      </div>
    </Lapisan>
  )
}

function PaginationServerSide({
  page, pageSize, total, totalPages, onPageChange, onPageSizeChange,
}: {
  page: number; pageSize: number; total: number; totalPages: number
  onPageChange: (p: number) => void; onPageSizeChange: (s: number) => void
}) {
  if (total === 0) return null
  const startIdx = (page - 1) * pageSize + 1
  const endIdx = Math.min(page * pageSize, total)
  const pageNums = Array.from({ length: totalPages }, (_, i) => i + 1)
    .filter(p => p === 1 || p === totalPages || Math.abs(p - page) <= 1)
    .reduce<(number | '…')[]>((acc, p, idx, arr) => {
      if (idx > 0 && p - (arr[idx - 1] as number) > 1) acc.push('…')
      acc.push(p)
      return acc
    }, [])

  return (
    <div className="flex flex-col gap-2 border-t border-border px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex flex-wrap items-center gap-3 text-xs text-ink-3">
        <span>
          Menampilkan{' '}
          <span className="font-medium text-ink">{fmtNum(startIdx)}–{fmtNum(endIdx)}</span>
          {' '}dari{' '}
          <span className="font-medium text-ink">{fmtNum(total)}</span> data
        </span>
        <span className="hidden sm:inline text-border">|</span>
        <label className="flex items-center gap-1.5">
          Tampilkan
          <select
            value={pageSize}
            onChange={e => onPageSizeChange(Number(e.target.value))}
            className="rounded-lg border border-border bg-bg-3 px-2 py-1 text-xs text-ink focus:outline-none focus:ring-2 focus:ring-accent/30"
          >
            {PAGE_SIZE_OPTIONS.map(n => <option key={n} value={n}>{n}</option>)}
          </select>
          per halaman
        </label>
      </div>
      {totalPages > 1 && (
        <div className="flex items-center gap-1">
          {[['«', 1, page === 1], ['‹ Prev', page - 1, page === 1]].map(([label, target, disabled]) => (
            <button key={label as string} onClick={() => onPageChange(target as number)} disabled={disabled as boolean}
              className="rounded-[8px] border border-border bg-bg-3 px-2.5 py-1.5 text-xs text-ink-2 hover:text-ink disabled:cursor-not-allowed disabled:opacity-40 transition-colors">
              {label as string}
            </button>
          ))}
          {pageNums.map((p, i) => p === '…' ? (
            <span key={`d-${i}`} className="px-1 text-xs text-ink-3">…</span>
          ) : (
            <button key={p} onClick={() => onPageChange(p as number)}
              className={`min-w-[28px] rounded-[8px] border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                p === page ? 'border-accent bg-accent text-white' : 'border-border bg-bg-3 text-ink-2 hover:text-ink'
              }`}>
              {p}
            </button>
          ))}
          {[['Next ›', page + 1, page === totalPages], ['»', totalPages, page === totalPages]].map(([label, target, disabled]) => (
            <button key={label as string} onClick={() => onPageChange(target as number)} disabled={disabled as boolean}
              className="rounded-[8px] border border-border bg-bg-3 px-2.5 py-1.5 text-xs text-ink-2 hover:text-ink disabled:cursor-not-allowed disabled:opacity-40 transition-colors">
              {label as string}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

function Info({
  label,
  value,
  wide,
}: {
  label: string
  value?: string | number | null
  wide?: boolean
}) {
  return (
    <div className={`rounded-[10px] border border-border bg-bg-2 p-3 ${wide ? 'sm:col-span-2' : ''}`}>
      <div className="text-[11px] text-ink-3">
        {label}
      </div>
      <div className="mt-1 break-words text-sm font-medium text-ink">
        {value || '-'}
      </div>
    </div>
  )
}