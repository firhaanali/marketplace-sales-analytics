import { useState, useMemo } from 'react'
import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { getFinancialStatement } from '@/api'
import { useBulanAwal } from '@/hooks/useBulanAwal'
import { fmtRp, bulanLabel, getLast6Months } from '@/utils/formatters'

export default function LaporanKeuangan() {
  const [bulan, setBulan, bulanOtomatis] = useBulanAwal()
  const [marketplace, setMp] = useState('')
  const months = useMemo(() => getLast6Months(), [])

  const { data, isFetching } = useQuery({
    queryKey: ['financial', bulan, marketplace],
    queryFn: () => getFinancialStatement({ bulan: bulan || undefined, marketplace: marketplace || undefined }).then(r => r.data),
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  })

  const lr = data?.laba_rugi
  const opexShown = !marketplace

  // Biaya yang bernilai 0 saat ada pendapatan hampir pasti belum tercatat, bukan benar-benar nol
  const adaPendapatan = (lr?.pendapatan ?? 0) > 0
  const Row = ({ label, val, bold, neg, indent, hr, kosongMencurigakan }: {
    label: string; val: number; bold?: boolean; neg?: boolean; indent?: boolean; hr?: boolean
    kosongMencurigakan?: boolean
  }) => (
    <div className={`flex items-center justify-between py-1.5 ${hr ? 'border-t border-border mt-1 pt-2' : ''} ${indent ? 'pl-4' : ''}`}>
      <span className={`text-sm ${bold ? 'font-medium text-ink' : 'text-ink-2'}`}>
        {label}
        {kosongMencurigakan && adaPendapatan && val === 0 && (
          <span className="ml-2 rounded-[6px] bg-warning-bg px-2 py-0.5 text-[11px] font-normal text-warning">belum tercatat?</span>
        )}
      </span>
      <span className={`text-sm tabular-nums ${bold ? 'font-medium' : ''} ${neg || (bold && val < 0) ? 'text-danger' : bold ? 'text-success' : 'text-ink'}`}>
        {neg ? `(${fmtRp(val)})` : fmtRp(val)}
      </span>
    </div>
  )

  return (
    <div className="p-6 lg:p-8 page-wide space-y-6">
      <header className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h1 className="text-2xl font-medium text-ink">Laporan Keuangan</h1>
          <p className="text-sm text-ink-3 mt-1"><span className="hidden sm:inline">Basis kas (settlement).</span>{' '}{bulanOtomatis && <span className="block text-xs text-warning mt-1">Bulan ini belum ada data settlement, menampilkan bulan lalu.</span>}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <select value={marketplace} onChange={e => setMp(e.target.value)}
            className="px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-sm text-ink">
            <option value="">Semua Marketplace</option>
            <option value="tiktok">TikTok</option>
            <option value="shopee">Shopee</option>
            <option value="lazada">Lazada</option>
          </select>
          <select value={bulan} onChange={e => setBulan(e.target.value)}
            className="px-3 py-2 bg-bg-3 border border-border rounded-[8px] text-sm text-ink">
            <option value="">Semua Periode</option>
            {months.map(m => <option key={m} value={m}>{bulanLabel(m)}</option>)}
          </select>
        </div>
      </header>

      {!data ? (
        <div className="text-sm text-ink-3">{isFetching ? 'Memuat…' : 'Tidak ada data'}</div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          <section className="bg-bg-2 border border-border rounded-[12px] p-5 lg:col-span-2">
            <h2 className="text-sm font-medium text-ink mb-2 flex items-center gap-2">
              Laporan Laba Rugi
              {data.pencairan?.sementara && (
                <span className="text-[11px] font-medium px-1.5 py-0.5 rounded-[6px] bg-warning-bg text-warning border border-warning/30">sementara</span>
              )}
            </h2>
            {lr && <>
              <Row label="Pendapatan (net)" val={lr.pendapatan} />
              {data.pencairan?.sementara && (
                <div className="flex justify-between py-1 pl-4 text-xs text-ink-3">
                  <span>Belum cair · {data.pencairan.pesanan - data.pencairan.pesanan_cair} pesanan</span>
                  <span>{fmtRp(data.pencairan.omzet_belum_cair)}</span>
                </div>
              )}
              <Row label="Harga Pokok Penjualan (HPP)" val={lr.hpp} neg indent />
              <Row label="Laba Kotor" val={lr.laba_kotor} bold hr />
              <Row label="Biaya marketplace + komisi" val={lr.biaya_marketplace} neg indent />
              <Row label="Laba setelah fee" val={lr.laba_setelah_fee} bold hr />
              <Row label="Biaya iklan" val={lr.biaya_iklan} neg indent kosongMencurigakan />
              <Row label="Kerugian retur" val={lr.kerugian_retur} neg indent />
              {opexShown
                ? <Row label="Beban operasional" val={lr.beban_operasional} neg indent kosongMencurigakan />
                : <div className="flex justify-between py-1.5 pl-4"><span className="text-sm text-ink-3">Beban operasional</span><span className="text-xs text-ink-3">pilih Semua Marketplace</span></div>}
              <Row label="Laba Bersih Usaha" val={lr.laba_bersih} bold hr />
              <Row label="Est. PPh Final (0,5% omzet)" val={data.pajak.pph_final_est} neg indent />
              <Row label="Laba Setelah Pajak (est)" val={data.pajak.laba_setelah_pajak} bold hr />
            </>}
            {(data.iklan_belum_tercatat?.length ?? 0) > 0 && (
              <p className="mt-2 rounded-[8px] bg-warning-bg px-3 py-2 text-xs text-warning">
                Biaya iklan belum tercatat untuk:{' '}
                {data.iklan_belum_tercatat!.map(x => `${x.marketplace} ${bulanLabel(x.bulan)}`).join(', ')}.
                {' '}Laba kanal itu bisa terlalu tinggi.
              </p>
            )}
            <p className="text-[11px] text-ink-3 mt-2">PPh final = estimasi 0,5% × omzet, disetor manual. PPN sudah termasuk di biaya marketplace.</p>
          </section>

          <section className="bg-bg-2 border border-border rounded-[12px] p-5">
            <h2 className="text-sm font-medium text-ink mb-2">Aset (parsial)</h2>
            <Row label="Piutang usaha (pending settlement)" val={data.neraca_parsial.piutang_usaha} />
            <Row label="Persediaan (stok × HPP)" val={data.neraca_parsial.persediaan} />
            <p className="text-[11px] text-ink-3 mt-2">Bukan neraca penuh: kas, modal, dan hutang belum tercatat.</p>
          </section>

          <section className="bg-bg-2 border border-border rounded-[12px] p-5">
            <h2 className="text-sm font-medium text-ink mb-2">Arus Kas (sederhana)</h2>
            <Row label="Masuk (settlement diterima)" val={data.arus_kas.masuk} />
            <Row label="Keluar (iklan + retur + opex)" val={data.arus_kas.keluar} neg indent />
            <Row label="Arus Kas Bersih" val={data.arus_kas.bersih} bold hr neg={data.arus_kas.bersih < 0} />
          </section>

          <p className="lg:col-span-2 text-[11px] text-ink-3">{data.catatan}</p>
        </div>
      )}
    </div>
  )
}
