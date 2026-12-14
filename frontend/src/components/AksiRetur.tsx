import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getPilihanRetur, jalankanAksiRetur, unggahBuktiRetur, type FotoBukti } from '@/api'
import { fmtRp } from '@/utils/formatters'

function galatDari(e: unknown) {
  return (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail ?? 'Gagal menghubungi marketplace'
}

/** Setujui refund / sanggah retur langsung ke marketplace. Hanya superadmin; setiap aksi minta konfirmasi. */
export default function AksiRetur({ marketplace, returnSn, refund, orderId }: { marketplace: string; returnSn: string; refund: number; orderId: string }) {
  const qc = useQueryClient()
  const [mode, setMode] = useState<'pilih' | 'sanggah'>('pilih')
  const [alasan, setAlasan] = useState('')
  const [catatan, setCatatan] = useState('')
  const [foto, setFoto] = useState<FotoBukti[]>([])
  const unggah = useMutation({
    mutationFn: (f: File) => unggahBuktiRetur(returnSn, f, marketplace),
    onSuccess: (g) => setFoto((x) => [...x, g].slice(0, 5)),
  })
  const [email, setEmail] = useState(() => { try { return localStorage.getItem('emailSanggah') ?? '' } catch { return '' } })
  const pilihan = useQuery({ queryKey: ['retur-pilihan', marketplace, returnSn], queryFn: () => getPilihanRetur(marketplace, returnSn), retry: false })
  const aksi = useMutation({
    mutationFn: jalankanAksiRetur,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['retur-pilihan', marketplace, returnSn] })
      qc.invalidateQueries({ queryKey: ['retur-bukti-pesanan', marketplace, orderId] })
    },
  })

  if (pilihan.isLoading) return <div className="text-xs text-ink-3">Memeriksa status di marketplace</div>
  if (pilihan.isError) return <div className="text-xs text-danger">{galatDari(pilihan.error)}</div>
  const p = pilihan.data
  if (!p) return null
  if (aksi.isSuccess) return <div className="text-sm font-medium text-success">Terkirim ke marketplace. Status sekarang: {aksi.data.status ?? 'belum terbaca'}</div>
  if (!p.bisa) return <div className="text-xs text-ink-3">Tidak ada tindakan yang menunggu di marketplace (status {p.status ?? 'tidak diketahui'}).</div>

  const tenggat = p.tenggat ? new Date(p.tenggat * 1000).toLocaleString('id-ID', { dateStyle: 'medium', timeStyle: 'short' }) : null

  const setujui = () => {
    if (!window.confirm(`Setujui retur ini? Refund ${fmtRp(refund)} akan diberikan ke pembeli dan tidak bisa dibatalkan.`)) return
    aksi.mutate({ marketplace, return_sn: returnSn, setuju: true })
  }
  const pilihAlasan = p.alasan.find((a) => a.kode === alasan)
  const kurangFoto = !!pilihAlasan?.wajib_foto && foto.length === 0
  const kirimSanggah = () => {
    if (!alasan || kurangFoto) return
    if (p.perlu_email && !email) return
    if (!window.confirm('Kirim sanggahan ke marketplace? Marketplace akan meninjau dan memutuskan.')) return
    try { if (email) localStorage.setItem('emailSanggah', email) } catch {}
    aksi.mutate({ marketplace, return_sn: returnSn, setuju: false, alasan, catatan: catatan || undefined,
      email: email || undefined, gambar: foto.length ? foto : undefined })
  }

  return (
    <div className="space-y-2 border-t border-border pt-2">
      {tenggat && <div className="text-xs text-ink-2">Tenggat tindakan: {tenggat}</div>}
      {mode === 'pilih' ? (
        <div className="flex flex-wrap gap-2">
          <button onClick={setujui} disabled={aksi.isPending}
            className="rounded-[10px] bg-ink px-4 py-2 text-sm font-medium text-bg disabled:opacity-40">Setujui refund</button>
          <button onClick={() => setMode('sanggah')} disabled={aksi.isPending}
            className="rounded-[10px] border border-danger/40 px-4 py-2 text-sm font-medium text-danger disabled:opacity-40">Sanggah</button>
        </div>
      ) : (
        <div className="space-y-2">
          {p.alasan.length === 0 ? (
            <div className="text-xs text-danger">Daftar alasan tidak tersedia{p.galat_alasan ? `: ${p.galat_alasan}` : ''}. Sanggah lewat Seller Center.</div>
          ) : (
            <select value={alasan} onChange={(e) => setAlasan(e.target.value)}
              className="w-full rounded-[8px] border border-border bg-bg-3 px-3 py-2 text-base text-ink">
              <option value="">Pilih alasan</option>
              {p.alasan.map((a) => <option key={a.kode} value={a.kode}>{a.teks}</option>)}
            </select>
          )}
          {kurangFoto && <div className="text-xs text-warning">Alasan ini wajib dilampiri foto. Tambahkan minimal satu foto bukti.</div>}
          <textarea value={catatan} onChange={(e) => setCatatan(e.target.value)} maxLength={500} rows={3} placeholder="Jelaskan kondisi barang"
            className="w-full rounded-[8px] border border-border bg-bg-3 px-3 py-2 text-base text-ink" />
          <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                {foto.map((g, i) => g.url
                  ? <img key={i} src={g.url} alt="Bukti" className="h-14 w-14 rounded-[8px] object-cover" />
                  : <div key={i} className="flex h-14 w-14 items-center justify-center rounded-[8px] bg-bg-3 text-xs text-ink-2">Foto {i + 1}</div>)}
                {foto.length < 5 && (
                  <label className="flex h-14 cursor-pointer items-center rounded-[8px] border border-dashed border-border px-3 text-xs text-ink-2">
                    {unggah.isPending ? 'Mengunggah' : 'Tambah foto bukti'}
                    <input type="file" accept="image/jpeg,image/png,image/webp" capture="environment" className="hidden"
                      onChange={(e) => { const f = e.target.files?.[0]; if (f) unggah.mutate(f); e.target.value = '' }} />
                  </label>
                )}
              </div>
              {unggah.isError && <div className="text-xs text-danger">{galatDari(unggah.error)}</div>}
            </div>
          {p.perlu_email && (
            <input value={email} onChange={(e) => setEmail(e.target.value)} type="email" placeholder="Email toko"
              className="w-full rounded-[8px] border border-border bg-bg-3 px-3 py-2 text-base text-ink" />
          )}
          <div className="flex flex-wrap gap-2">
            <button onClick={kirimSanggah} disabled={aksi.isPending || unggah.isPending || !alasan || kurangFoto || (p.perlu_email && !email)}
              className="rounded-[10px] bg-danger px-4 py-2 text-sm font-medium text-white disabled:opacity-40">Kirim sanggahan</button>
            <button onClick={() => setMode('pilih')} className="px-2 text-sm text-ink-3">Batal</button>
          </div>
        </div>
      )}
      {aksi.isError && <div className="text-xs text-danger">{galatDari(aksi.error)}</div>}
    </div>
  )
}
