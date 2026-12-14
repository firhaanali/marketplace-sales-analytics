import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Upload, Download } from 'lucide-react'
import { isiTemplateCampaign, simpanCampaignTemplate, type HasilTemplateCampaign } from '@/api'
import { fmtRp } from '@/utils/formatters'

function unduh(b64: string, nama: string) {
  const bin = atob(b64)
  const arr = new Uint8Array(bin.length)
  for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i)
  const url = URL.createObjectURL(new Blob([arr], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' }))
  const a = document.createElement('a')
  a.href = url; a.download = nama; a.click()
  URL.revokeObjectURL(url)
}

function CatatCampaign({ hasil, flash, afiliasi }: { hasil: HasilTemplateCampaign; flash: boolean; afiliasi: number }) {
  const [nama, setNama] = useState('')
  const [mulai, setMulai] = useState('')
  const [selesai, setSelesai] = useState('')
  const items = hasil.baris
    .map(b => ({ seller_sku: b.sku, harga_normal: b.harga_normal, harga_promo: (flash ? b.harga : b.harga_semua) as number, hpp: b.hpp }))
    .filter(i => i.harga_promo != null)
  const simpan = useMutation({
    mutationFn: () => simpanCampaignTemplate({
      nama: nama.trim(), tipe: flash ? 'flash_sale' : 'campaign', komisi_pct: afiliasi, items,
      mulai_at: `${mulai}T00:00:00+07:00`, berakhir_at: `${selesai}T23:59:00+07:00`,
    }),
  })
  const galat = simpan.error as { response?: { data?: { detail?: string } } } | null
  return (
    <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3 text-sm text-ink-2">
      <span className="text-ink">Sudah diunggah ke Seller Center? Catat:</span>
      <input value={nama} onChange={e => setNama(e.target.value)} placeholder="Nama campaign"
        className="w-56 rounded-[8px] border border-border bg-bg-3 px-2 py-1.5 text-base text-ink sm:text-sm" />
      <input type="date" value={mulai} onChange={e => setMulai(e.target.value)} aria-label="Mulai"
        className="rounded-[8px] border border-border bg-bg-3 px-2 py-1.5 text-base text-ink sm:text-sm" />
      <span>s/d</span>
      <input type="date" value={selesai} onChange={e => setSelesai(e.target.value)} aria-label="Selesai"
        className="rounded-[8px] border border-border bg-bg-3 px-2 py-1.5 text-base text-ink sm:text-sm" />
      <button type="button" disabled={!nama.trim() || !mulai || !selesai || simpan.isPending || !items.length}
        onClick={() => simpan.mutate()}
        className="rounded-[8px] border border-border bg-bg-3 px-3 py-1.5 text-sm text-ink hover:bg-bg-2 disabled:opacity-50">
        {simpan.isPending ? 'Menyimpan…' : `Simpan ${items.length} SKU`}
      </button>
      {simpan.data && <span className="text-success">Tercatat di Promo & Campaign ({simpan.data.sku} SKU).</span>}
      {galat && <span className="text-danger">{galat.response?.data?.detail ?? 'Gagal menyimpan.'}</span>}
    </div>
  )
}

function Laba({ harga, laba, status }: { harga: number | null; laba: number | null; status: string }) {
  if (harga == null) return <td className="px-2 py-1.5 text-ink-3">{status}</td>
  if (laba == null) return <td className="px-2 py-1.5 text-ink-3">{status}</td>
  return <td className={`px-2 py-1.5 text-right ${laba >= 0 ? 'text-success' : 'text-danger'}`}>{fmtRp(laba)}</td>
}

export default function IsiTemplateCampaign() {
  const [nama, setNama] = useState('')
  const [naik, setNaik] = useState(10000)
  const [tanpaNaik, setTanpaNaik] = useState('Aster, Begonia')
  const [afiliasi, setAfiliasi] = useState(12.5)
  const [jenis, setJenis] = useState<'voucher' | 'flash'>('voucher')
  const [kecualikan, setKecualikan] = useState('')
  const [ketat, setKetat] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  const [hasil, setHasil] = useState<HasilTemplateCampaign | null>(null)
  const isi = useMutation({
    mutationFn: ({ f, n, t, p, j = jenis, k = kecualikan, kt = ketat }: { f: File; n: number; t: string; p: number; j?: 'voucher' | 'flash'; k?: string; kt?: boolean }) =>
      isiTemplateCampaign(f, n, t, p, j, k, kt),
    onSuccess: setHasil,
  })
  const flash = jenis === 'flash'
  const ikut = (k: 'harga' | 'harga_semua') => hasil?.baris.filter(b => b[k] != null).length ?? 0
  const dasar = nama.replace(/\.xlsx$/i, '')
  const galat = isi.error as { response?: { data?: { detail?: string } } } | null

  return (
    <section className="space-y-3 rounded-[12px] border border-border bg-bg-2 p-3 sm:p-4">
      <div className="flex flex-wrap items-center gap-3">
        <select value={jenis} aria-label="Jenis campaign"
          onChange={e => {
            const j = e.target.value as 'voucher' | 'flash'
            setJenis(j); setHasil(null)
            if (file) isi.mutate({ f: file, n: naik, t: tanpaNaik, p: afiliasi, j })
          }}
          className="rounded-[8px] border border-border bg-bg-3 px-2 py-1.5 text-base text-ink sm:text-sm">
          <option value="voucher">Voucher Boost, 12.12, dll</option>
          <option value="flash">Flash Sale campaign</option>
        </select>
        {flash && (
          <label className="flex items-center gap-2 text-sm text-ink-2" title="Produk ini TIDAK didaftarkan ke campaign.">
            Tidak diikutkan
            <input value={kecualikan} onChange={e => setKecualikan(e.target.value)} placeholder="mis. Jasmin, Rosella"
              onBlur={() => { if (file) isi.mutate({ f: file, n: naik, t: tanpaNaik, p: afiliasi }) }}
              className="w-44 rounded-[8px] border border-border bg-bg-3 px-2 py-1.5 text-base text-ink sm:text-sm" />
          </label>
        )}
        {flash && (
          <label className="flex items-center gap-2 text-sm text-ink-2" title="Panel Seller Center: harga campaign ≤ harga terendah yang dibayar pembeli 30 hari. Nyalakan bila TikTok menolak file.">
            <input type="checkbox" checked={ketat}
              onChange={e => { setKetat(e.target.checked); if (file) isi.mutate({ f: file, n: naik, t: tanpaNaik, p: afiliasi, kt: e.target.checked }) }} />
            Patuhi harga 30 hari
          </label>
        )}
        {!flash && <label className="flex items-center gap-2 text-sm text-ink-2">
          Naik maks
          <input type="number" step={1000} min={0} value={naik}
            onChange={e => setNaik(Math.max(0, Number(e.target.value) || 0))}
            onBlur={() => { if (file) isi.mutate({ f: file, n: naik, t: tanpaNaik, p: afiliasi }) }}
            className="w-28 rounded-[8px] border border-border bg-bg-3 px-2 py-1.5 text-base text-ink sm:text-sm" />
        </label>}
        <label className="flex items-center gap-2 text-sm text-ink-2">
          Affiliator %
          <input type="number" step={0.5} min={0} max={50} value={afiliasi}
            onChange={e => setAfiliasi(Math.max(0, Number(e.target.value) || 0))}
            onBlur={() => { if (file) isi.mutate({ f: file, n: naik, t: tanpaNaik, p: afiliasi }) }}
            className="w-20 rounded-[8px] border border-border bg-bg-3 px-2 py-1.5 text-base text-ink sm:text-sm" />
        </label>
        {!flash && <label className="flex items-center gap-2 text-sm text-ink-2" title="Produk ini tetap IKUT campaign, hanya harganya tidak dinaikkan (tetap di harga yang dipakai affiliator).">
          Ikut, harga tetap
          <input value={tanpaNaik} onChange={e => setTanpaNaik(e.target.value)}
            onBlur={() => { if (file) isi.mutate({ f: file, n: naik, t: tanpaNaik, p: afiliasi }) }}
            className="w-44 rounded-[8px] border border-border bg-bg-3 px-2 py-1.5 text-base text-ink sm:text-sm" />
        </label>}
        <label className="flex cursor-pointer items-center gap-2 rounded-[8px] border border-border bg-bg-3 px-3 py-2 text-sm text-ink-2 hover:text-ink">
          <Upload size={16} />
          {isi.isPending ? 'Membaca' : 'Unggah template'}
          <input type="file" accept=".xlsx" className="hidden" onChange={e => {
            const f = e.target.files?.[0]
            if (f) { setNama(f.name); setFile(f); isi.mutate({ f, n: naik, t: tanpaNaik, p: afiliasi }) }
            e.target.value = ''
          }} />
        </label>
        {hasil && flash && (
          <button onClick={() => unduh(hasil.file_b64, dasar + '_flash.xlsx')}
            className="flex items-center gap-2 rounded-[8px] bg-accent px-3 py-2 text-sm font-medium text-ink hover:bg-accent/90">
            <Download size={16} /> Harga flash sale ({ikut('harga')} SKU)
          </button>
        )}
        {hasil && !flash && (
          <>
            <button onClick={() => unduh(hasil.file_semua_b64, dasar + '_naik.xlsx')}
              className="flex items-center gap-2 rounded-[8px] bg-accent px-3 py-2 text-sm font-medium text-ink hover:bg-accent/90">
              <Download size={16} /> 1. Harga campaign ({ikut('harga_semua')} SKU)
            </button>
            <button onClick={() => unduh(hasil.file_b64, dasar + '_harga_normal.xlsx')}
              className="flex items-center gap-2 rounded-[8px] border border-border bg-bg-3 px-3 py-2 text-sm text-ink-2 hover:text-ink">
              <Download size={16} /> 2. Harga normal, bila ditolak ({ikut('harga')} SKU)
            </button>
          </>
        )}
      </div>
      {hasil?.fee && (
        <div className="text-xs text-ink-3">
          Fee TikTok 30 hari terakhir {hasil.fee.baru ?? '-'}%
          {hasil.fee.lama != null && <> (sebelumnya {hasil.fee.lama}%{hasil.fee.baru != null && Math.abs(hasil.fee.baru - hasil.fee.lama) >= 1 &&
            <span className="text-warning"> · berubah {hasil.fee.baru > hasil.fee.lama ? 'naik' : 'turun'} {Math.abs(hasil.fee.baru - hasil.fee.lama).toFixed(1)} poin</span>})</>}
          {' '}+ affiliator {hasil.fee.afiliasi}% = potongan {hasil.fee.potongan}%
        </div>
      )}
      {galat && <div className="text-sm text-danger">{galat.response?.data?.detail ?? 'Template tidak terbaca'}</div>}
      {hasil && <CatatCampaign key={dasar + jenis} hasil={hasil} flash={flash} afiliasi={afiliasi} />}
      {hasil && (
        <div className="max-h-[32rem] overflow-auto">
          <table className="w-full text-xs tabular-nums">
            <thead className="sticky top-0 bg-bg-2 text-left text-ink-3">
              <tr>
                <th className="px-2 py-2 font-medium">SKU</th>
                <th className="px-2 py-2 text-right font-medium" title="Penjualan 30 hari dari template TikTok: SKU ini / seluruh produk. Naik atau tidaknya harga ditentukan per produk.">Laku 30 hr (SKU / produk)</th>
                <th className="px-2 py-2 text-right font-medium">HPP</th>
                <th className="px-2 py-2 text-right font-medium">Batas TikTok</th>
                <th className="px-2 py-2 text-right font-medium">Harga normal</th>
                {!flash && <th className="px-2 py-2 text-right font-medium">Laba/pcs</th>}
                <th className="px-2 py-2 text-right font-medium">{flash ? 'Harga flash' : 'Harga campaign'}</th>
                <th className="px-2 py-2 text-right font-medium">Laba/pcs</th>
                <th className="px-2 py-2 font-medium">Keterangan</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {hasil.baris.map((b, i) => (
                <tr key={i}>
                  <td className="px-2 py-1.5 text-ink">{b.sku}</td>
                  <td className="px-2 py-1.5 text-right">{b.laku_30h == null ? '' : `${b.laku_sku ?? '-'} / ${b.laku_30h}`}</td>
                  <td className="px-2 py-1.5 text-right">{b.hpp != null ? fmtRp(b.hpp) : ''}</td>
                  <td className="px-2 py-1.5 text-right">{b.batas_tiktok != null ? fmtRp(b.batas_tiktok) : 'tanpa batas'}</td>
                  <td className="px-2 py-1.5 text-right">{!flash && b.harga != null ? fmtRp(b.harga) : (b.harga_normal != null ? fmtRp(b.harga_normal) : '')}</td>
                  {!flash && <Laba harga={b.harga} laba={b.laba} status={b.status} />}
                  <td className="px-2 py-1.5 text-right font-medium text-ink">{b.harga_semua != null ? fmtRp(b.harga_semua) : 'kosong'}</td>
                  <Laba harga={b.harga_semua} laba={b.laba_semua} status={b.status_semua} />
                  <td className={`px-2 py-1.5 ${b.status_semua?.includes('cuci stok') ? 'text-danger' : b.alasan === 'naik' ? 'text-warning' : 'text-ink-3'}`}>
                    {b.status_semua?.includes('cuci stok') ? `ikut untuk cuci stok, ${b.status_semua}` : b.alasan}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
