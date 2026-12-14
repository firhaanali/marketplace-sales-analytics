import { useRef, useState, type FormEvent, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Button } from '@/components/ui'
import {
  getLazadaShops, previewLazadaAlat, executeLazadaAlat, previewLazadaKategori,
  executeLazadaKategori, previewLazadaNonaktif, executeLazadaNonaktif,
  type LazadaAlatJenis,
} from '@/api'
import Lapisan from '@/components/ui/Lapisan'

type Jenis = LazadaAlatJenis | 'kategori' | 'nonaktif'
type Data = Record<string, unknown>
type Preview = { jenis: Jenis; shop: string; input: Data; hasil: Data }
const labels: Record<Jenis, string> = {
  voucher: 'Voucher', flexi: 'Flexi Combo', stok: 'Isi stok', kategori: 'Pindah kategori', nonaktif: 'Nonaktifkan listing',
}
const fieldClass = 'w-full rounded-lg border border-border bg-bg-3 px-3 py-2 text-base md:text-sm text-ink'

function errorText(error: unknown): string {
  const e = error as { response?: { data?: { detail?: unknown } }; message?: string }
  const detail = e.response?.data?.detail
  return typeof detail === 'string' ? detail : detail ? JSON.stringify(detail) : e.message || 'Permintaan gagal'
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="block space-y-1 text-sm text-ink-2"><span>{label}</span>{children}</label>
}

function Details({ data }: { data: unknown }) {
  if (data === null || data === undefined) return <span className="text-ink-3">Tidak tersedia</span>
  if (typeof data !== 'object') return <span className="break-words">{typeof data === 'boolean' ? (data ? 'Ya' : 'Tidak') : String(data)}</span>
  if (Array.isArray(data)) return data.length
    ? <ul className="space-y-2">{data.map((value, i) => <li key={i} className="border-l-2 border-border pl-3"><Details data={value} /></li>)}</ul>
    : <span className="text-ink-3">Tidak ada</span>
  const entries = Object.entries(data as Data).filter(([key]) => !['confirmation_token', '_payload'].includes(key))
  return <dl className="space-y-2">{entries.map(([key, value]) => <div key={key} className="grid gap-1 sm:grid-cols-[minmax(130px,1fr)_2fr]"><dt className="text-ink-3">{key.replace(/_/g, ' ')}</dt><dd className="min-w-0"><Details data={value} /></dd></div>)}</dl>
}

function parseLines(text: string, type: 'stok' | 'flexi'): Array<[string, number]> {
  const lines = text.split('\n').map(line => line.trim()).filter(Boolean)
  if (!lines.length || lines.length > (type === 'stok' ? 50 : 3)) throw new Error(type === 'stok' ? 'Isi 1–50 baris SKU dan stok.' : 'Isi 1–3 tingkat Flexi Combo.')
  const parsed = lines.map(line => {
    const parts = line.split(',').map(x => x.trim())
    if (parts.length !== 2 || !parts[0] || !/^\d+$/.test(parts[1])) throw new Error('Gunakan satu baris per nilai, dipisahkan koma.')
    const number = Number(parts[1])
    if (!Number.isSafeInteger(number)) throw new Error('Angka terlalu besar.')
    return [parts[0], number] as [string, number]
  })
  if (new Set(parsed.map(([a]) => a)).size !== parsed.length) throw new Error('Baris pertama tidak boleh duplikat.')
  if (type === 'stok' && parsed.some(([, qty]) => qty > 10000)) throw new Error('Stok maksimal 10.000 per SKU.')
  if (type === 'flexi' && parsed.some(([qty, pct]) => !/^\d+$/.test(qty) || Number(qty) < 1 || pct < 1 || pct > 10)) throw new Error('Jumlah minimal 1; diskon 1–10%.')
  return parsed
}

export default function AlatLazada() {
  const [jenis, setJenis] = useState<Jenis>('voucher')
  const [shop, setShop] = useState('')
  const [nama, setNama] = useState('')
  const [voucherJenis, setVoucherJenis] = useState('toko')
  const [potongan, setPotongan] = useState('')
  const [minimum, setMinimum] = useState('')
  const [kuota, setKuota] = useState('')
  const [perPembeli, setPerPembeli] = useState('1')
  const [hari, setHari] = useState('30')
  const [lines, setLines] = useState('')
  const [itemId, setItemId] = useState('')
  const [kategori, setKategori] = useState('')
  const [atribut, setAtribut] = useState('')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [result, setResult] = useState<Data | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [dialog, setDialog] = useState(false)
  const revision = useRef(0)
  const executeLock = useRef(false)
  const shops = useQuery({ queryKey: ['lazada-shops'], queryFn: () => getLazadaShops().then(r => r.data) })
  const shopIds = shops.data?.shop_ids ?? []
  const selectedShop = shop || (shopIds.length === 1 ? shopIds[0] : '')
  const firstShopAction = jenis === 'kategori' || jenis === 'nonaktif'
  const wrongShop = firstShopAction && !!selectedShop && selectedShop !== shopIds[0]

  function changed() {
    revision.current += 1
    setPreview(null)
    setResult(null)
    setError('')
    setDialog(false)
  }

  async function runPreview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    changed()
    const rev = revision.current
    setBusy(true)
    try {
      if (!selectedShop || wrongShop) throw new Error('Pilih toko yang sesuai sebelum pratinjau.')
      let input: Data
      let hasil: Data
      if (jenis === 'voucher') {
        input = { shop_id: selectedShop, jenis: voucherJenis, nama: nama.trim(), potongan: Number(potongan), min_belanja: Number(minimum), kuota: Number(kuota), per_pembeli: Number(perPembeli), hari: Number(hari) }
        hasil = (await previewLazadaAlat(jenis, input)).data
      } else if (jenis === 'flexi') {
        input = { shop_id: selectedShop, nama: nama.trim(), tingkat: parseLines(lines, 'flexi').map(([qty, pct]) => [Number(qty), pct]), kuota_pesanan: Number(kuota), hari: Number(hari) }
        hasil = (await previewLazadaAlat(jenis, input)).data
      } else if (jenis === 'stok') {
        input = { shop_id: selectedShop, changes: parseLines(lines, 'stok').map(([seller_sku, quantity]) => ({ seller_sku, quantity })) }
        hasil = (await previewLazadaAlat(jenis, input)).data
      } else if (jenis === 'kategori') {
        if (atribut.trim()) {
          const parsed: unknown = JSON.parse(atribut)
          if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('Atribut harus berupa objek JSON.')
        }
        const params = { item_id: itemId.trim(), kategori: kategori.trim(), ...(atribut.trim() ? { atribut: atribut.trim() } : {}) }
        input = params
        hasil = (await previewLazadaKategori(params)).data
        if (hasil.status !== 'ok' || String(hasil.item_id ?? '') !== params.item_id || String(hasil.kategori_baru ?? '') !== params.kategori || !Array.isArray(hasil.kurang)) throw new Error('Pratinjau kategori tidak lengkap atau tidak cocok dengan input.')
      } else {
        input = { item_id: itemId.trim() }
        hasil = (await previewLazadaNonaktif(itemId.trim())).data
        const item = hasil.item as Data | undefined
        const lain = item?.lain as Data | undefined
        if (hasil.status !== 'ok' || item?.galat || String(lain?.item_id ?? '') !== itemId.trim() || !item?.status) throw new Error('Detail listing tidak terbaca. Periksa ID dan coba lagi.')
      }
      if (rev === revision.current) setPreview({ jenis, shop: selectedShop, input, hasil })
    } catch (e) { if (rev === revision.current) setError(errorText(e)) }
    finally { setBusy(false) }
  }

  const issues = preview ? ['errors', 'kurang'].flatMap(key => {
    const value = preview.hasil[key]
    return Array.isArray(value) ? value.map(String) : value ? [String(value)] : []
  }) : []
  const token = preview?.hasil.confirmation_token
  const ready = !!preview && issues.length === 0 && (preview.jenis === 'kategori' || preview.jenis === 'nonaktif' || (typeof token === 'string' && !!token && preview.hasil.ready_to_execute === true))

  async function execute() {
    if (!preview || !ready || busy || executeLock.current) return
    executeLock.current = true
    setDialog(false)
    setBusy(true)
    setError('')
    setPreview(null)
    try {
      let response
      if (preview.jenis === 'kategori') {
        response = await executeLazadaKategori(preview.input as { item_id: string; kategori: string; atribut?: string })
      } else if (preview.jenis === 'nonaktif') {
        response = await executeLazadaNonaktif(String(preview.input.item_id))
      } else {
        response = await executeLazadaAlat(preview.jenis, preview.shop, String(token))
      }
      setResult({ diminta: preview.input, ...response.data })
    } catch (e) { setError(`Hasil belum pasti: ${errorText(e)}. Periksa di Lazada sebelum mencoba lagi.`) }
    finally { executeLock.current = false; setBusy(false) }
  }

  return <div className="page-wide space-y-5 p-4 lg:p-8">
    <header><h1 className="text-2xl font-medium text-ink">Alat Lazada</h1></header>
    {shops.isLoading && <p className="text-ink-3">Memuat toko…</p>}
    {shops.isError && <div className="text-danger">Toko gagal dimuat. <button type="button" className="underline" onClick={() => shops.refetch()}>Coba lagi</button></div>}
    {shops.data && !shopIds.length && <p className="text-warning">Tidak ada toko Lazada terhubung.</p>}
    <div className="flex flex-wrap gap-2" aria-label="Jenis tindakan">{(Object.keys(labels) as Jenis[]).map(key => <button type="button" key={key} onClick={() => { changed(); setJenis(key); setLines('') }} className={`rounded-lg border px-3 py-2 text-sm ${jenis === key ? 'border-accent bg-accent/10 text-accent' : 'border-border text-ink-2'}`}>{labels[key]}</button>)}</div>
    <form onSubmit={runPreview} onChange={changed} className="space-y-4 rounded-xl border border-border bg-bg-2 p-4">
      <Field label="Toko Lazada"><select className={fieldClass} value={selectedShop} onChange={e => setShop(e.target.value)} required><option value="">Pilih toko</option>{shopIds.map(id => <option key={id} value={id}>{id}</option>)}</select></Field>
      {firstShopAction && <p className="text-sm text-warning">Pindah kategori dan nonaktifkan menggunakan toko pertama yang terhubung: {shopIds[0] || 'belum tersedia'}.</p>}
      {wrongShop && <p className="text-sm text-danger">Pilih toko pertama untuk tindakan ini.</p>}
      {(jenis === 'voucher' || jenis === 'flexi') && <><Field label="Nama"><input className={fieldClass} value={nama} onChange={e => setNama(e.target.value)} minLength={3} maxLength={60} required /></Field>
        <div className="grid gap-3 sm:grid-cols-2"><Field label={jenis === 'voucher' ? 'Kuota voucher' : 'Kuota pesanan'}><input className={fieldClass} type="number" min="1" max="500" step="1" required value={kuota} onChange={e => setKuota(e.target.value)} /></Field><Field label="Masa berlaku (hari)"><input className={fieldClass} type="number" min="1" max="90" step="1" required value={hari} onChange={e => setHari(e.target.value)} /></Field></div></>}
      {jenis === 'voucher' && <><Field label="Jenis voucher"><select className={fieldClass} value={voucherJenis} onChange={e => setVoucherJenis(e.target.value)}><option value="toko">Toko</option><option value="pengikut">Pengikut</option></select></Field><div className="grid gap-3 sm:grid-cols-2"><Field label="Potongan (Rp)"><input className={fieldClass} type="number" min="1" step="1" required value={potongan} onChange={e => setPotongan(e.target.value)} /></Field><Field label="Minimum belanja (Rp)"><input className={fieldClass} type="number" min="1" step="1" required value={minimum} onChange={e => setMinimum(e.target.value)} /></Field></div><Field label="Maksimal per pembeli"><input className={fieldClass} type="number" min="1" max="5" step="1" required value={perPembeli} onChange={e => setPerPembeli(e.target.value)} /></Field></>}
      {(jenis === 'flexi' || jenis === 'stok') && <Field label={jenis === 'stok' ? 'SKU dan stok baru (satu per baris, contoh: SKU-1, 10)' : 'Tingkat jumlah dan persen (satu per baris, contoh: 2, 5)'}><textarea className={fieldClass} rows={4} required value={lines} onChange={e => setLines(e.target.value)} /></Field>}
      {jenis === 'stok' && <p className="text-sm text-warning">Ini mengisi stok listing sekali; perubahan stok dari kanal lain tidak otomatis dicerminkan.</p>}
      {firstShopAction && <Field label="ID listing Lazada"><input className={fieldClass} inputMode="numeric" pattern="[0-9]+" required value={itemId} onChange={e => setItemId(e.target.value)} /></Field>}
      {jenis === 'kategori' && <><Field label="ID kategori baru"><input className={fieldClass} inputMode="numeric" pattern="[0-9]+" required value={kategori} onChange={e => setKategori(e.target.value)} /></Field><Field label="Atribut kategori (opsional, objek JSON)"><textarea className={fieldClass} rows={3} value={atribut} onChange={e => setAtribut(e.target.value)} placeholder={'{"nama_atribut": "nilai"}'} /></Field></>}
      <Button type="submit" disabled={busy || !selectedShop || wrongShop}>{busy ? 'Memproses…' : 'Lihat pratinjau'}</Button>
    </form>
    {error && <p role="alert" className="rounded-lg border border-danger/30 bg-danger-bg p-3 text-sm text-danger">{error}</p>}
    {preview && <section className="space-y-3 rounded-xl border border-border bg-bg-2 p-4"><h2 className="font-medium">Pratinjau {labels[preview.jenis]}</h2><p className="text-sm text-ink-3">Toko {preview.shop}. {firstShopAction ? 'Data dibaca kembali saat eksekusi.' : 'Token pratinjau berlaku 5 menit.'}</p><div className="space-y-3 text-sm"><Details data={preview.input} /><Details data={preview.hasil} /></div>{issues.length > 0 && <div role="alert" className="text-sm text-danger">{issues.map((issue, i) => <p key={i}>{issue}</p>)}</div>}<Button type="button" disabled={!ready || busy} onClick={() => setDialog(true)}>Lanjut ke konfirmasi</Button></section>}
    {result && <section className="space-y-3 rounded-xl border border-border bg-bg-2 p-4 text-sm"><h2 className="font-medium text-base">Hasil dari Lazada</h2><p className="text-warning">Periksa status, hasil baca ulang, dan perbedaan di bawah sebelum tindakan berikutnya.</p><Details data={result} /></section>}
    {dialog && preview && <Lapisan className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" role="dialog" aria-modal="true" aria-labelledby="confirm-title"><div className="max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded-xl bg-bg-2 p-5 shadow-xl"><h2 id="confirm-title" className="text-lg font-medium">Konfirmasi {labels[preview.jenis]}</h2><p className="my-3 text-sm text-warning">Nilai berikut akan dikirim ke toko {preview.shop}. Periksa seluruh rincian.</p><div className="space-y-4 text-sm"><Details data={preview.input} /><Details data={preview.hasil} /></div><div className="mt-5 flex flex-wrap justify-end gap-2"><Button variant="outline" type="button" onClick={() => setDialog(false)}>Batal</Button><Button variant="danger" type="button" onClick={execute} disabled={!ready || busy}>Konfirmasi dan kirim</Button></div></div></Lapisan>}
  </div>
}
