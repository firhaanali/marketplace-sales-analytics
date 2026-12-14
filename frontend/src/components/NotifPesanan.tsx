import { useEffect, useRef, useState } from 'react'
import { Bell, BellOff, BellRing } from 'lucide-react'
import { useNavigate } from 'react-router-dom'

import { getKunciPush, getPesananBaru, hapusLanggananPush, simpanLanggananPush, ujiPush } from '@/api'
import { useToast } from '@/components/ui'
import { fmtRp } from '@/utils/formatters'
import { POLA_MEREK } from '@/config/merek'

const KUNCI_SEJAK = 'notif-pesanan-sejak'
const KUNCI_AKTIF = 'notif-pesanan-aktif'
const JEDA_MS = 60_000

function baca(k: string): string | null { try { return localStorage.getItem(k) } catch { return null } }
function tulis(k: string, v: string) { try { localStorage.setItem(k, v) } catch {} }

function kunciKeBytes(b64: string): Uint8Array {
  const pad = '='.repeat((4 - (b64.length % 4)) % 4)
  const raw = atob((b64 + pad).replace(/-/g, '+').replace(/_/g, '/'))
  return Uint8Array.from(raw, (c) => c.charCodeAt(0))
}

async function berlanggananPush(): Promise<boolean> {
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) return false
  const cfg = (await getKunciPush()).data
  if (!cfg.aktif || !cfg.kunci) return false
  const reg = await navigator.serviceWorker.ready
  const sub = (await reg.pushManager.getSubscription()) ?? await reg.pushManager.subscribe({
    userVisibleOnly: true, applicationServerKey: kunciKeBytes(cfg.kunci) as unknown as BufferSource,
  })
  await simpanLanggananPush(sub.toJSON())
  return true
}

async function berhentiPush(): Promise<void> {
  if (!('serviceWorker' in navigator)) return
  const sub = await (await navigator.serviceWorker.ready).pushManager.getSubscription()
  if (sub) { await hapusLanggananPush(sub.endpoint).catch(() => undefined); await sub.unsubscribe() }
}

function bunyi() {
  try {
    const ctx = new (window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext)()
    const o = ctx.createOscillator(); const g = ctx.createGain()
    o.connect(g); g.connect(ctx.destination)
    o.frequency.value = 880; g.gain.value = 0.08
    o.start(); o.stop(ctx.currentTime + 0.18)
  } catch { /* browser memblokir audio, toast tetap muncul */ }
}

export default function NotifPesanan() {
  const toast = useToast()
  const navigate = useNavigate()
  const [aktif, setAktif] = useState(() => baca(KUNCI_AKTIF) === '1')
  const [izin, setIzin] = useState<NotificationPermission | 'tidak-ada'>(
    typeof Notification === 'undefined' ? 'tidak-ada' : Notification.permission)
  const sedang = useRef(false)
  const [push, setPush] = useState(false)
  const [menu, setMenu] = useState(false)
  const kotak = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!aktif) return
    if (!baca(KUNCI_SEJAK)) tulis(KUNCI_SEJAK, new Date().toISOString())
    const periksa = async () => {
      if (sedang.current) return
      sedang.current = true
      try {
        const sejak = baca(KUNCI_SEJAK) ?? new Date().toISOString()
        const r = (await getPesananBaru(sejak)).data
        tulis(KUNCI_SEJAK, r.sekarang)
        if (r.jumlah > 0) {
          const judul = r.jumlah === 1 ? 'Pesanan baru' : `${r.jumlah} pesanan baru`
          const isi = r.contoh.map((c) => `${(c.produk ?? c.order_id).split('|')[0].replace(POLA_MEREK, '').trim()} ×${c.qty}`).join(', ')
            + ` · ${fmtRp(r.nilai)}`
          toast.success(`${judul}: ${isi}`)
          bunyi()
          navigator.vibrate?.(120)
          if (!push && typeof Notification !== 'undefined' && Notification.permission === 'granted') {
            const n = new Notification(judul, { body: isi, tag: 'pesanan-baru' })
            n.onclick = () => { window.focus(); navigate('/pesanan'); n.close() }
          }
        }
      } catch { /* jaringan putus, coba lagi di putaran berikutnya */ } finally { sedang.current = false }
    }
    periksa()
    const t = setInterval(periksa, JEDA_MS)
    return () => clearInterval(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [aktif, push])

  useEffect(() => {
    if (!aktif || !('serviceWorker' in navigator)) return
    navigator.serviceWorker.ready.then((r) => r.pushManager?.getSubscription()).then((s) => setPush(!!s)).catch(() => undefined)
  }, [aktif])

  useEffect(() => {
    if (!menu) return
    const tutup = (e: MouseEvent) => { if (!kotak.current?.contains(e.target as Node)) setMenu(false) }
    document.addEventListener('mousedown', tutup)
    return () => document.removeEventListener('mousedown', tutup)
  }, [menu])

  async function kirimTes() {
    setMenu(false)
    try {
      if (push) {
        const r = (await ujiPush()).data as { terkirim: number; aktif: boolean }
        if (!r.aktif) toast.error('Web Push belum dikonfigurasi di server (kunci VAPID belum diisi).')
        else if (r.terkirim === 0) toast.error('Server tidak berhasil mengirim ke perangkat ini. Matikan lalu nyalakan lonceng, lalu coba lagi.')
        else toast.success(`Tes terkirim ke ${r.terkirim} perangkat, notifikasi akan muncul sebentar lagi.`)
        return
      }
      toast.success('Tes: pesanan baru muncul seperti ini.')
      bunyi()
      navigator.vibrate?.(120)
      if (typeof Notification !== 'undefined' && Notification.permission === 'granted') new Notification('Tes notifikasi', { body: 'Notifikasi dalam aplikasi berfungsi.' })
      else toast.info('Izin notifikasi browser belum diberikan, hanya toast dan bunyi yang tampil.')
    } catch { toast.error('Tes gagal dikirim.') }
  }

  async function ubah() {
    setMenu(false)
    if (aktif) {
      await berhentiPush().catch(() => undefined)
      setPush(false); setAktif(false); tulis(KUNCI_AKTIF, '0'); return
    }
    if (typeof Notification !== 'undefined' && Notification.permission === 'default') {
      setIzin(await Notification.requestPermission())
    }
    tulis(KUNCI_SEJAK, new Date().toISOString())
    setAktif(true); tulis(KUNCI_AKTIF, '1')
    let tertutup = false
    if (typeof Notification !== 'undefined' && Notification.permission === 'granted') {
      tertutup = await berlanggananPush().catch(() => false)
    }
    setPush(tertutup)
    toast.success(tertutup
      ? 'Notifikasi pesanan baru aktif, juga saat aplikasi tertutup.'
      : 'Notifikasi pesanan baru aktif selama aplikasi terbuka (notifikasi saat tertutup belum diaktifkan di server).')
  }

  const Ikon = !aktif ? BellOff : izin === 'granted' ? BellRing : Bell
  return (
    <div className="relative" ref={kotak}>
      <button
        onClick={() => setMenu((x) => !x)}
        className={`rounded-[10px] p-2 hover:bg-bg-3 ${aktif ? 'text-accent' : 'text-ink-3'}`}
        title={aktif ? `Notifikasi pesanan baru: aktif${push ? ' (juga saat aplikasi tertutup)' : ''}` : 'Notifikasi pesanan baru: mati'}
        aria-label="Notifikasi pesanan baru"
        aria-expanded={menu}
      >
        <Ikon size={18} />
      </button>
      {menu && (
        <div className="absolute right-0 top-full z-50 mt-2 w-64 rounded-xl border border-border bg-bg-2 p-2 shadow-xl">
          <div className="px-2 pb-2 pt-1 text-xs text-ink-3">
            Notifikasi pesanan baru: <span className={aktif ? 'font-medium text-success' : 'font-medium'}>{aktif ? 'aktif' : 'mati'}</span>
            {aktif && <div>{push ? 'Juga saat aplikasi tertutup.' : 'Hanya saat aplikasi terbuka.'}</div>}
          </div>
          <button onClick={ubah} className="w-full rounded-[8px] px-2 py-2 text-left text-sm text-ink hover:bg-bg-3">
            {aktif ? 'Matikan notifikasi' : 'Nyalakan notifikasi'}
          </button>
          <button onClick={kirimTes} className="w-full rounded-[8px] px-2 py-2 text-left text-sm text-ink hover:bg-bg-3">
            Kirim tes
          </button>
        </div>
      )}
    </div>
  )
}
