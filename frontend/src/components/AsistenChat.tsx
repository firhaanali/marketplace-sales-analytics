import { useRef, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Send } from 'lucide-react'
import { tanyaAsisten, setujuiUsulanAsisten, type JawabanAsisten, type UsulanAsisten } from '@/api'
import { useAuthStore } from '@/store/authStore'
import TeksJawaban from '@/components/TeksJawaban'

type Pesan = { dari: 'saya' | 'asisten'; teks: string; detail?: JawabanAsisten }

const CONTOH = ['Berapa laba bulan ini?', 'Produk apa yang perlu restock?', 'Ada usulan aksi?', 'Berapa biaya iklan?']
const rp = (n: number) => `Rp${Math.round(n).toLocaleString('id-ID')}`

function KartuUsulan({ u, bisa }: { u: UsulanAsisten; bisa: boolean }) {
  const [hasil, setHasil] = useState<string | null>(null)
  const jalan = useMutation({
    mutationFn: () => setujuiUsulanAsisten(u),
    onSuccess: (h) => setHasil(
      h.status === 'selesai' ? (h.hasil?.terverifikasi ? 'Berhasil, harga sudah dibaca ulang dari Shopee.' : 'Terkirim, tapi pembacaan ulang belum cocok. Cek di Seller Center.')
        : h.pesan ?? String(h.hasil?.galat ?? 'Gagal')),
    onError: () => setHasil('Gagal menghubungi server'),
  })
  const setujui = () => {
    const daftar = u.model.map(m => `${m.seller_sku}: ${rp(m.dari)} → ${rp(m.ke)}`).join('\n')
    if (window.confirm(`Ubah harga ${u.marketplace} ${u.nama ?? u.seller_sku}?\n\n${daftar}\n\nLangsung ditulis ke toko.`)) jalan.mutate()
  }
  return (
    <div className="mt-2 rounded-lg border border-border bg-bg-2 p-3 text-sm">
      <div className="font-medium text-ink">{u.nama ?? u.seller_sku} <span className="text-xs text-ink-3">{u.marketplace}</span></div>
      <div className="mt-1 space-y-0.5 text-xs text-ink-2">{u.model.map(m => <div key={m.seller_sku}>{m.seller_sku}: {rp(m.dari)} → <span className="text-ink">{rp(m.ke)}</span> <span className="text-ink-3">(HPP {rp(m.hpp)})</span></div>)}</div>
      {hasil ? <div className="mt-2 text-xs text-ink-2">{hasil}</div>
        : bisa && <button onClick={setujui} disabled={jalan.isPending}
          className="mt-2 rounded-lg bg-accent px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50">{jalan.isPending ? 'Menjalankan…' : 'Setujui'}</button>}
    </div>
  )
}

export default function AsistenChat({ panel = false }: { panel?: boolean }) {
  const [pesan, setPesan] = useState<Pesan[]>([])
  const [isi, setIsi] = useState('')
  const dasar = useRef<HTMLDivElement>(null)
  const superadmin = useAuthStore(s => s.user?.role) === 'superadmin'

  const kirim = useMutation({
    mutationFn: tanyaAsisten,
    onSuccess: (d) => {
      setPesan(p => [...p, { dari: 'asisten', teks: d.jawaban ?? d.pesan ?? 'Tidak ada jawaban', detail: d }])
      setTimeout(() => dasar.current?.scrollIntoView({ behavior: 'smooth' }), 50)
    },
    onError: () => setPesan(p => [...p, { dari: 'asisten', teks: 'Gagal menghubungi asisten' }]),
  })

  const tanya = (q: string) => {
    const t = q.trim()
    if (t.length < 2 || kirim.isPending) return
    setPesan(p => [...p, { dari: 'saya', teks: t }])
    setIsi('')
    kirim.mutate(t)
  }

  return (
    <div className={panel ? 'flex h-full min-h-0 flex-col gap-3' : 'flex flex-col gap-4'}>
      <div className={panel ? 'flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto' : 'flex flex-col gap-3'}>
        {pesan.length === 0 && (
          <div className="flex flex-wrap gap-2">
            {CONTOH.map(c => (
              <button key={c} onClick={() => tanya(c)}
                className="rounded-full border border-ink/10 bg-bg-2 px-3 py-2 text-left text-sm text-ink-2 hover:bg-bg-3">{c}</button>
            ))}
          </div>
        )}
        {pesan.map((m, i) => (
          <div key={i} className={m.dari === 'saya' ? 'self-end' : 'self-start'}>
            <div className={`max-w-[90%] rounded-xl px-4 py-3 text-sm ${m.dari === 'saya' ? 'ml-auto whitespace-pre-wrap bg-accent/10 text-ink' : 'bg-bg-3 text-ink'}`}>
              {m.dari === 'asisten' ? <TeksJawaban teks={m.teks} /> : m.teks}
            </div>
            {m.detail?.usulan?.map(u => <KartuUsulan key={u.sidik} u={u} bisa={superadmin} />)}
            {m.detail?.topik && <div className="mt-1 text-xs text-ink-3">Dari data: {m.detail.topik.join(', ')}</div>}
          </div>
        ))}
        {kirim.isPending && <div className="text-sm text-ink-3">Menulis jawaban</div>}
        <div ref={dasar} />
      </div>
      <form onSubmit={e => { e.preventDefault(); tanya(isi) }}
        className={panel ? 'flex gap-2' : 'sticky bottom-[calc(4rem+env(safe-area-inset-bottom))] flex gap-2 md:bottom-4'}>
        <input value={isi} onChange={e => setIsi(e.target.value)} maxLength={500} placeholder="Tanya"
          className="min-w-0 flex-1 rounded-xl border border-ink/10 bg-bg-2 px-4 py-3 text-base text-ink outline-none focus:border-accent" />
        <button type="submit" disabled={kirim.isPending || isi.trim().length < 2}
          className="flex items-center justify-center rounded-xl bg-accent px-4 text-white disabled:opacity-40" aria-label="Kirim">
          <Send size={18} />
        </button>
      </form>
    </div>
  )
}
