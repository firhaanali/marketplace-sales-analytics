import { useQuery } from '@tanstack/react-query'
import { getFakeOrderSummary } from '@/api'
import { fmtNum, fmtRp } from '@/utils/formatters'

type Props = {
  bulan?: string
  marketplace?: string
}

export default function FakeOrderAnalysis({
  bulan,
  marketplace,
}: Props) {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['fake-order-summary', bulan ?? 'all', marketplace],
    queryFn: () =>
      getFakeOrderSummary(
        bulan,
        marketplace,
      ).then(res => res.data),
  })

  return (
    <section className="rounded-[10px] border border-border bg-bg-2 fade-up-2">
      <div className="border-b border-border px-5 py-3.5">
        <h2 className="text-sm font-medium text-ink">
          Analisis Fake Order
        </h2>
        <p className="mt-1 text-xs text-ink-3">
          Ringkasan order yang sudah ditandai sebagai fake order.
        </p>
      </div>

      <div className="p-5">
        {isLoading && (
          <div className="rounded-[10px] border border-border bg-bg-3 p-4 text-sm text-ink-3">
            Memuat analisis fake order...
          </div>
        )}

        {isError && (
          <div className="rounded-[10px] border border-danger/30 bg-danger-bg p-4 text-sm text-danger">
            Gagal memuat analisis fake order.
          </div>
        )}

        {!isLoading && !isError && data && (
          <div className="space-y-5">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="rounded-[10px] border border-border bg-bg-3 p-4">
                <div className="text-[11px] text-ink-3">Jumlah fake order</div>
                <div className="mt-1 text-2xl font-medium text-ink">{fmtNum(data.jumlah_fake_order)}</div>
                <div className="mt-1 text-xs text-ink-3">
                  {fmtNum(data.jumlah_fake_item)} item ·{' '}
                  <span className={data.jumlah_fake_completed > 0 ? 'text-warning' : 'text-ink-3'}>
                    {fmtNum(data.jumlah_fake_completed)} selesai terkirim
                  </span>
                  {' '}· {fmtNum(data.jumlah_fake_order - data.jumlah_fake_completed)} dibatalkan
                </div>
              </div>

              <div className="rounded-[10px] border border-border bg-bg-3 p-4">
                <div className="text-[11px] text-ink-3">Nilai transaksi fake</div>
                <div className="mt-1 text-2xl font-medium text-ink">{fmtRp(data.net_sales_fake)}</div>
                <div className="mt-1 text-xs text-ink-3">
                  Total nilai order, barang kembali ke seller, bukan pendapatan
                </div>
              </div>

              <div className={`rounded-[10px] border p-4 ${
                data.fake_order_fee_cost > 0
                  ? 'border-danger/40 bg-danger-bg'
                  : 'border-border bg-bg-3'
              }`}>
                <div className={`text-[11px] ${data.fake_order_fee_cost > 0 ? 'text-danger/70' : 'text-ink-3'}`}>
                  Fee Dibayar ke Marketplace
                </div>
                <div className={`mt-1 text-2xl font-medium ${data.fake_order_fee_cost > 0 ? 'text-danger' : 'text-ink'}`}>
                  {fmtRp(data.fake_order_fee_cost)}
                </div>
                <div className="mt-1 text-xs text-ink-3">
                  {data.fake_order_fee_cost > 0
                    ? 'Kerugian nyata seller, tidak kembali meski barang retur'
                    : 'Rp 0, semua order dibatalkan, tidak ada fee dipotong'}
                </div>
              </div>
            </div>

            {data.fake_order_fee_cost > 0 && (
              <div className="rounded-[10px] border border-border bg-bg-3 px-4 py-3">
                <p className="text-[11px] text-ink-3 mb-2">Breakdown fee terbayar</p>
                <div className="flex flex-wrap gap-4 text-sm">
                  <div>
                    <span className="text-ink-3">Komisi Marketplace: </span>
                    <span className="font-medium text-ink">
                      {data.platform_commission_fake > 0 ? fmtRp(data.platform_commission_fake) : '—'}
                    </span>
                  </div>
                  <div>
                    <span className="text-ink-3">Komisi Affiliator: </span>
                    <span className="font-medium text-ink">
                      {data.affiliate_commission_fake > 0 ? fmtRp(data.affiliate_commission_fake) : '—'}
                    </span>
                  </div>
                  {(data.platform_commission_fake === 0 && data.affiliate_commission_fake === 0) && (
                    <span className="text-xs text-ink-3 italic">
                      Breakdown tersedia setelah upload ulang file income (butuh migrasi DB 009)
                    </span>
                  )}
                </div>
              </div>
            )}

            <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
              <div className="rounded-[10px] border border-border bg-bg-3">
                <div className="border-b border-border px-4 py-3">
                  <h3 className="text-sm font-medium text-ink">
                    Top SKU Terkena Fake Order
                  </h3>
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full min-w-[440px] text-sm">
                    <thead>
                      <tr className="border-b border-border">
                        <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3">
                          SKU
                        </th>
                        <th className="px-4 py-2.5 text-right text-[11px] font-medium text-ink-3">
                          Order
                        </th>
                        <th className="px-4 py-2.5 text-right text-[11px] font-medium text-ink-3">
                          Net Sales Hilang
                        </th>
                      </tr>
                    </thead>

                    <tbody>
                      {data.top_sku.length === 0 ? (
                        <tr>
                          <td
                            colSpan={3}
                            className="px-4 py-6 text-center text-sm text-ink-3"
                          >
                            Tidak ada data fake order.
                          </td>
                        </tr>
                      ) : (
                        data.top_sku.map(row => (
                          <tr
                            key={`${row.seller_sku}-${row.product_name}`}
                            className="border-b border-border"
                          >
                            <td className="px-4 py-3">
                              <div className="font-medium text-ink">
                                {row.seller_sku}
                              </div>
                              <div className="mt-0.5 line-clamp-1 text-xs text-ink-3">
                                {row.product_name}
                              </div>
                            </td>
                            <td className="px-4 py-3 text-right text-ink">
                              {fmtNum(row.jumlah_order)}
                            </td>
                            <td className="px-4 py-3 text-right text-ink">
                              {fmtRp(row.net_sales_fake)}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="rounded-[10px] border border-border bg-bg-3">
                <div className="border-b border-border px-4 py-3">
                  <h3 className="text-sm font-medium text-ink">
                    Top Buyer Username Fake
                  </h3>
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full min-w-[380px] text-sm">
                    <thead>
                      <tr className="border-b border-border">
                        <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3">
                          Username
                        </th>
                        <th className="px-4 py-2.5 text-right text-[11px] font-medium text-ink-3">
                          Order
                        </th>
                        <th className="px-4 py-2.5 text-right text-[11px] font-medium text-ink-3">
                          Net Sales Hilang
                        </th>
                      </tr>
                    </thead>

                    <tbody>
                      {data.top_buyer.length === 0 ? (
                        <tr>
                          <td
                            colSpan={3}
                            className="px-4 py-6 text-center text-sm text-ink-3"
                          >
                            Tidak ada data buyer fake.
                          </td>
                        </tr>
                      ) : (
                        data.top_buyer.map(row => (
                          <tr
                            key={row.buyer_username}
                            className="border-b border-border"
                          >
                            <td className="px-4 py-3 font-medium text-ink">
                              {row.buyer_username || '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-ink">
                              {fmtNum(row.jumlah_order)}
                            </td>
                            <td className="px-4 py-3 text-right text-ink">
                              {fmtRp(row.net_sales_fake)}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            <div className="rounded-[10px] border border-warning/30 bg-warning-bg p-4 text-sm text-warning">
              Fake order tidak dihitung sebagai omzet asli. Semua angka di atas adalah perspektif <strong>seller</strong>, net sales yang hilang dan dana yang benar-benar diterima. Biaya yang ditanggung buyer (handling fee COD, biaya proteksi, dll.) tidak ditampilkan karena tidak mempengaruhi keuangan seller.
            </div>
          </div>
        )}
      </div>
    </section>
  )
}
