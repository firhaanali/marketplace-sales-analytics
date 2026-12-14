import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Camera, ScanLine } from 'lucide-react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { getPesanan, getReturGudang, terimaReturGudang, type PesananResp } from '@/api'
import { useAuthStore } from '@/store/authStore'
import PengajuanRetur from '@/components/PengajuanRetur'
import { fmtNum, fmtRp } from '@/utils/formatters'

type Item = PesananResp['items'][number]
type Hasil = { kode: string; item: Item | null; waktu: number; ulang: boolean }

function tanggalWib(): string {
  return new Date(Date.now() + 7 * 3600_000).toISOString().slice(0, 10)
}

// Arah paket ditebak dari status pesanan, bukan dipilih saat scan: yang menunggu kurir = KELUAR;
// yang sudah dikirim lalu batal/retur = KEMBALI.
function arah(i: Item, kode?: string): 'keluar' | 'kembali' | null {
  if (kode && i.resi_retur === kode) return 'kembali'
  if (i.status === 'diproses') return 'keluar'
  if ((i.status === 'dibatalkan' && i.dikirim_at) || i.status === 'retur') return 'kembali'
  return null
}

// Putusan satu kalimat untuk orang yang sedang memegang paket: boleh dikirim, jangan, atau
// perlu dicatat. Warna dan kata pertama harus terbaca dari jarak dekat tanpa membaca detail.
function putusan(i: Item, kode?: string): { teks: string; ket: string; cls: string } {
  if (kode && i.resi_retur === kode) {
    return { teks: 'PAKET RETUR DARI PEMBELI', ket: 'Nomor resi ini milik pengembalian yang diajukan pembeli. Periksa kondisi barang sebelum dicatat.', cls: 'border-danger bg-danger-bg text-danger' }
  }
  if (i.status === 'dibatalkan') {
    return i.dikirim_at
      ? { teks: 'BATAL, paket kembali?', ket: 'Sudah pernah dikirim lalu dibatalkan. Bila paket ini baru tiba, catat di Retur masuk.', cls: 'border-danger bg-danger-bg text-danger' }
      : { teks: 'BATAL, JANGAN DIKIRIM', ket: 'Pesanan dibatalkan sebelum dikirim. Pisahkan barangnya.', cls: 'border-danger bg-danger-bg text-danger' }
  }
  if (i.status === 'retur') return { teks: 'RETUR', ket: 'Pesanan diretur. Catat di Retur masuk bila paketnya tiba.', cls: 'border-danger bg-danger-bg text-danger' }
  if (i.status === 'belum_bayar') return { teks: 'BELUM DIBAYAR', ket: 'Pembeli belum membayar. Jangan dikirim.', cls: 'border-warning bg-warning-bg text-warning' }
  if (i.status === 'diproses') {
    return i.resi
      ? { teks: 'SIAP DIKIRIM', ket: 'Pesanan valid dan menunggu diserahkan ke kurir.', cls: 'border-success bg-success-bg text-success' }
      : { teks: 'BELUM DIATUR PENGIRIMANNYA', ket: 'Belum ada resi, atur pengiriman dulu di Pesanan.', cls: 'border-warning bg-warning-bg text-warning' }
  }
  if (i.status === 'dikirim') return { teks: 'SUDAH DIKIRIM', ket: 'Paket sudah di tangan kurir / dalam perjalanan.', cls: 'border-accent bg-accent/10 text-accent' }
  if (i.status === 'selesai') return { teks: 'SELESAI', ket: 'Pesanan sudah diterima pembeli.', cls: 'border-border bg-bg-3 text-ink-2' }
  return { teks: (i.status_asli ?? i.status).toUpperCase(), ket: 'Status tidak dikenal.', cls: 'border-border bg-bg-3 text-ink-2' }
}

function TerimaRetur({ item, resiRetur }: { item: Item; resiRetur: boolean }) {
  const qc = useQueryClient()
  const bisaUbah = useAuthStore((st) => st.isStaffOrAbove())
  const { data } = useQuery({ queryKey: ['stok-gudang-retur'], queryFn: () => getReturGudang().then((r) => r.data.retur) })
  const menunggu = data?.find((r) => r.marketplace === item.marketplace && r.order_id === item.order_id)
  const terima = useMutation({
    mutationFn: () => terimaReturGudang({
      marketplace: item.marketplace, order_id: item.order_id, catatan: 'diterima lewat Scan Resi',
      items: menunggu!.items.map((i) => ({ seller_sku: i.seller_sku, qty: i.qty })),
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['stok-gudang-retur'] })
      qc.invalidateQueries({ queryKey: ['stok-gudang'] })
      qc.invalidateQueries({ queryKey: ['stok-produk'] })
    },
  })
  if (!data) return null
  if (!menunggu && resiRetur) {
    return (
      <div className="mt-3 space-y-1 text-sm text-ink">
        <div>Ini resi retur yang diajukan pembeli. Pesanannya tetap berstatus {item.status}, jadi belum masuk daftar Retur masuk otomatis.</div>
        <Link to="/stok?tab=gudang" className="text-xs text-accent underline underline-offset-2">Catat barang yang kembali di Stok Gudang (Barang masuk)</Link>
      </div>
    )
  }
  if (!menunggu) {
    return <div className="mt-3 text-sm font-medium">Retur ini sudah dicatat diterima (atau tidak perlu dicatat).</div>
  }
  return (
    <div className="mt-3 space-y-2 text-sm text-ink">
      <div>Menunggu diterima: {menunggu.items.map((i) => `${i.qty} × ${i.seller_sku}`).join(', ')}</div>
      {terima.isSuccess ? (
        <div className="font-medium text-success">Diterima, stok gudang bertambah.</div>
      ) : bisaUbah && (
        <div className="flex flex-wrap items-center gap-3">
          <button onClick={() => terima.mutate()} disabled={terima.isPending}
            className="rounded-[10px] bg-ink px-4 py-2 text-sm font-medium text-bg disabled:opacity-40">
            {terima.isPending ? 'Mencatat…' : 'Terima, barang baik'}
          </button>
          <Link to="/stok?tab=gudang" className="text-xs text-accent underline underline-offset-2">Barang rusak / jumlah beda? Catat manual</Link>
        </div>
      )}
      {terima.isError && <div className="text-xs text-danger">Gagal mencatat retur.</div>}
    </div>
  )
}

/** Wasm pembaca barcode dilayani dari domain sendiri (bukan CDN) agar tidak ada kode pihak ketiga saat runtime. */
async function muatPonyfill() {
  const [{ BarcodeDetector, setZXingModuleOverrides }, { default: wasmUrl }] = await Promise.all([
    import('barcode-detector/ponyfill'),
    import('zxing-wasm/reader/zxing_reader.wasm?url'),
  ])
  setZXingModuleOverrides({ locateFile: (path: string, prefix: string) => (path.endsWith('.wasm') ? wasmUrl : prefix + path) })
  return BarcodeDetector as unknown as new (o: { formats: string[] }) => { detect: (v: HTMLVideoElement) => Promise<{ rawValue: string }[]> }
}

export default function ScanResi() {
  const [kode, setKode] = useState('')
  const [hasil, setHasil] = useState<Hasil[]>([])
  const [sibuk, setSibuk] = useState(false)
  const [kamera, setKamera] = useState(false)
  const [galatKamera, setGalatKamera] = useState<string | null>(null)
  const fokus = useRef<HTMLInputElement>(null)
  const video = useRef<HTMLVideoElement>(null)
  const sudah = useRef<Set<string>>(new Set())
  const kameraDidukung = typeof navigator !== 'undefined' && !!navigator.mediaDevices?.getUserMedia

  useEffect(() => { fokus.current?.focus() }, [hasil.length])

  async function cari(mentah: string) {
    const k = mentah.trim()
    if (!k || sibuk) return
    setSibuk(true)
    try {
      const r = (await getPesanan({ q: k, dari: '2020-01-01', sampai: tanggalWib() })).data
      const tepat = r.items.find((i) => i.resi === k || i.order_id === k || i.resi_retur === k) ?? (r.items.length === 1 ? r.items[0] : null)
      const ulang = sudah.current.has(k)
      sudah.current.add(k)
      setHasil((prev) => [{ kode: k, item: tepat, waktu: Date.now(), ulang }, ...prev].slice(0, 30))
    } finally {
      setSibuk(false)
      setKode('')
    }
  }

  useEffect(() => {
    if (!kamera) return
    let berhenti = false
    let stream: MediaStream | null = null
    setGalatKamera(null)
    ;(async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: 'environment' } } })
        if (video.current) { video.current.srcObject = stream; await video.current.play() }
        // iPhone/Safari tidak punya BarcodeDetector bawaan → pakai ponyfill (dimuat hanya bila perlu).
        type Detektor = new (o: { formats: string[] }) => { detect: (v: HTMLVideoElement) => Promise<{ rawValue: string }[]> }
        const BD: Detektor = 'BarcodeDetector' in window
          ? (window as unknown as { BarcodeDetector: Detektor }).BarcodeDetector
          : await muatPonyfill()
        const det = new BD({ formats: ['code_128', 'code_39', 'qr_code', 'ean_13'] })
        let terakhir = ''
        while (!berhenti && video.current) {
          const f = await det.detect(video.current).catch(() => [])
          const v = f[0]?.rawValue
          if (v && v !== terakhir) { terakhir = v; navigator.vibrate?.(80); await cari(v) }
          await new Promise((r) => setTimeout(r, 400))
        }
      } catch (e) {
        const nama = (e as { name?: string })?.name
        setGalatKamera(
          nama === 'NotAllowedError' ? 'Izin kamera ditolak. Ketuk ikon gembok di kiri alamat situs → Izin → Kamera → Izinkan, lalu coba lagi.'
          : nama === 'NotFoundError' ? 'Kamera tidak ditemukan di perangkat ini.'
          : 'Kamera tidak bisa dinyalakan. Tutup aplikasi lain yang memakai kamera, lalu coba lagi.')
        setKamera(false)
      }
    })()
    return () => { berhenti = true; stream?.getTracks().forEach((t) => t.stop()) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kamera])

  const terakhir = hasil[0]
  const p = terakhir?.item ? putusan(terakhir.item, terakhir.kode) : null

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative min-w-0 basis-full sm:basis-auto sm:flex-1 sm:max-w-md">
          <ScanLine size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-3" />
          <input
            ref={fokus}
            value={kode}
            onChange={(e) => setKode(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') cari(kode) }}
            placeholder="Scan atau ketik no. resi / no. pesanan, lalu Enter"
            className="w-full rounded-[10px] border border-border-2 bg-bg py-2.5 pl-9 pr-3 text-base text-ink"
            autoFocus
            inputMode="text"
          />
        </div>
        {!kameraDidukung && (
          <span className="text-xs text-ink-3">Kamera butuh koneksi HTTPS dan izin kamera di browser ini.</span>
        )}
        {kameraDidukung && (
          <button
            onClick={() => setKamera((x) => !x)}
            className="flex items-center gap-2 rounded-[10px] border border-border bg-bg-3 px-3.5 py-2.5 text-sm text-ink-2 hover:text-ink"
          >
            <Camera size={15} /> {kamera ? 'Matikan kamera' : 'Aktifkan kamera'}
          </button>
        )}
        <span className="text-xs text-ink-3">{fmtNum(hasil.length)} discan sesi ini</span>
      </div>

      {galatKamera && <div className="rounded-xl border border-danger/30 bg-danger-bg p-3 text-sm text-danger">{galatKamera}</div>}
      {kamera && (
        <div className="relative w-full max-w-md overflow-hidden rounded-xl border border-border bg-black">
          <video ref={video} playsInline muted className="max-h-72 w-full object-cover" />
          <div className="pointer-events-none absolute inset-x-8 top-1/2 h-px bg-danger/80" />
          <div className="absolute bottom-0 inset-x-0 bg-black/60 px-3 py-1.5 text-center text-xs text-white">
            Arahkan barcode resi ke garis merah, hasil muncul otomatis
          </div>
        </div>
      )}

      {terakhir && (
        <div className={`rounded-xl border-2 p-5 ${p?.cls ?? 'border-border bg-bg-3 text-ink-2'}`}>
          {terakhir.item && p ? (
            <>
              {arah(terakhir.item, terakhir.kode) && (
                <div className="mb-1 text-[11px] font-medium opacity-80">
                  {arah(terakhir.item, terakhir.kode) === 'keluar' ? 'Paket keluar (kirim)' : 'Paket kembali (retur)'}
                </div>
              )}
              <div className="text-2xl font-medium tracking-tight">{p.teks}</div>
              <div className="mt-1 text-sm">{p.ket}</div>
              {terakhir.ulang && <div className="mt-2 text-sm font-medium">Kode ini sudah discan sebelumnya di sesi ini.</div>}
              <div className="mt-3 space-y-0.5 text-sm text-ink">
                <div className="font-mono text-xs">{terakhir.item.resi ?? '—'} · {terakhir.item.order_id}</div>
                {terakhir.item.resi_retur && (
                  <div className="font-mono text-xs">resi retur {terakhir.item.resi_retur}{terakhir.kode === terakhir.item.resi_retur ? ' (yang discan)' : ''}</div>
                )}
                <div>{terakhir.item.produk ?? terakhir.item.sku} · {fmtNum(terakhir.item.qty)} pcs{terakhir.item.jumlah_produk > 1 ? ` · ${terakhir.item.jumlah_produk} produk` : ''}</div>
                <div className="text-ink-2">{terakhir.item.penerima ?? '—'}{terakhir.item.kota ? `, ${terakhir.item.kota}` : ''} · {fmtRp(terakhir.item.net_sales)}</div>
              </div>
              {arah(terakhir.item, terakhir.kode) === 'kembali' && <TerimaRetur item={terakhir.item} resiRetur={terakhir.kode === terakhir.item.resi_retur} />}
              {arah(terakhir.item, terakhir.kode) === 'kembali' && <PengajuanRetur marketplace={terakhir.item.marketplace} orderId={terakhir.item.order_id} />}
            </>
          ) : (
            <>
              <div className="text-2xl font-medium">TIDAK DITEMUKAN</div>
              <div className="mt-1 text-sm">“{terakhir.kode}” tidak cocok dengan pesanan mana pun (atau cocok dengan beberapa). Cek kode atau cari manual di tab Pesanan.</div>
            </>
          )}
        </div>
      )}

      {hasil.length > 1 && (
        <div className="rounded-xl border border-border bg-bg-2 p-3">
          <div className="mb-2 text-xs text-ink-3">Riwayat scan</div>
          <div className="divide-y divide-border">
            {hasil.slice(1).map((h, k) => (
              <div key={k} className="flex items-center justify-between gap-3 py-1.5 text-xs">
                <span className="truncate font-mono text-ink-2">{h.kode}</span>
                <span className="shrink-0 text-ink-3">{h.item ? putusan(h.item, h.kode).teks : 'tidak ditemukan'}{h.ulang ? ' · ulang' : ''}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
