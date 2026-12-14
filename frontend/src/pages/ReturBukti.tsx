import { useEffect, useState } from 'react'
import { useQuery, useMutation, useQueryClient, keepPreviousData } from '@tanstack/react-query'
import { AlertTriangle, ChevronDown, ImageOff, PackageCheck, RefreshCw, Clock, ShieldAlert } from 'lucide-react'

import { getReturBukti, tandaiReturFraud, syncReturShopee, syncReturTiktok, syncReturLazada, getReturSetelahSampai } from '@/api'
import { useToast } from '@/components/ui'
import { useAuthStore } from '@/store/authStore'
import { fmtRp, fmtNum } from '@/utils/formatters'
import type { ReturBukti } from '@/api'
import { LABEL_MP } from '@/config/marketplace'
import AksiRetur from '@/components/AksiRetur'

/** "12 Apr", or "12 Apr 2025" when it is not this year: the lists run newest first across a year. */
function tglTerakhir(iso: string | null) {
  if (!iso) return '-'
  const t = new Date(iso)
  return t.toLocaleDateString('id-ID', { day: '2-digit', month: 'short', ...(t.getFullYear() !== new Date().getFullYear() && { year: 'numeric' }) })
}

const MENUNGGU_PENJUAL = ['BUYER_SHIPPED_ITEM', 'RETURN_OR_REFUND_REQUEST_PENDING', 'REQUESTED', 'PROCESSING']

// Tenggat sanggahan menentukan apakah kerugian masih bisa dicegah atau sudah
// mengunci — jadi itu yang diwarnai, bukan besar nilainya.

// Warna dibedakan per marketplace supaya asal retur terbaca sekilas tanpa
// harus membaca tulisannya.
const KELAS_MP: Record<string, string> = {
  tiktok: 'bg-ink/10 text-ink',
  shopee: 'bg-warning-bg text-warning',
  lazada: 'bg-info-bg text-info',
}

function BadgeMarketplace({ mp }: { mp: string }) {
  return (
    <span className={`rounded-md px-2 py-0.5 text-[11px] font-medium ${KELAS_MP[mp] ?? 'bg-bg-3 text-ink-2'}`}>
      {LABEL_MP[mp] ?? mp}
    </span>
  )
}

function warnaTenggat(sisa: number | null): string {
  if (sisa === null) return 'text-ink-3'
  if (sisa < 0) return 'text-ink-3 line-through'
  if (sisa < 1) return 'text-danger font-semibold'
  if (sisa < 3) return 'text-warning font-medium'
  return 'text-ink-2'
}

function labelTenggat(sisa: number | null): string {
  if (sisa === null) return 'tanpa tenggat'
  if (sisa < 0) return 'tenggat lewat'
  if (sisa < 1) return 'kurang dari 1 hari'
  return `${sisa} hari lagi`
}

function Foto({ url, alt }: { url: string; alt: string }) {
  return (
    <a href={url} target="_blank" rel="noreferrer" title={alt}>
      <img
        src={url}
        alt={alt}
        loading="lazy"
        className="h-28 w-28 rounded-lg border border-border object-cover transition hover:scale-105"
      />
    </a>
  )
}

export default function ReturBuktiPage() {
  const bisaTarik = useAuthStore((s) => s.user?.role) === 'superadmin'
  const bisaTandai = ['superadmin', 'staff'].includes(useAuthStore((s) => s.user?.role) ?? '')
  const superadmin = useAuthStore((s) => s.user?.role) === 'superadmin'
  const [hanyaSampai, setHanyaSampai] = useState(false)
  const [minTanda, setMinTanda] = useState(0)
  const [mp, setMp] = useState('')
  const [hanyaSanggah, setHanyaSanggah] = useState(false)
  const toast = useToast()
  const qc = useQueryClient()

  const { data, isLoading } = useQuery({
    queryKey: ['retur-bukti', hanyaSampai, hanyaSanggah, minTanda, mp],
    queryFn: () =>
      getReturBukti({
        hanya_sudah_sampai: hanyaSampai,
        hanya_perlu_sanggah: hanyaSanggah,
        min_tanda: minTanda || undefined,
        marketplace: mp || undefined,
      }).then((r) => r.data),
    placeholderData: keepPreviousData,
  })

  const { data: pola } = useQuery({
    queryKey: ['retur-setelah-sampai'],
    queryFn: () => getReturSetelahSampai().then((r) => r.data),
  })

  const sync = useMutation({
    // Kedua marketplace ditarik sekaligus: TikTok memberi alasan + riwayat
    // sengketa, Shopee memberi foto bukti. Menarik salah satu saja membuat
    // halaman ini terlihat lengkap padahal separuh.
    mutationFn: async () => {
      const hasil = await Promise.allSettled([syncReturShopee(180), syncReturTiktok(180), syncReturLazada(180)])
      if (hasil.every((h) => h.status === 'rejected')) throw hasil[0]
      return hasil
    },
    onSuccess: () => {
      toast.success('Data retur ditarik dari Shopee dan TikTok.')
      qc.invalidateQueries({ queryKey: ['retur-bukti'] })
    },
    onError: (e: unknown) => {
      const d = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      toast.error(d || 'Gagal menarik data retur.')
    },
  })

  const tandai = useMutation({
    mutationFn: (v: { mp: string; sn: string; fraud: boolean }) => tandaiReturFraud(v.mp, v.sn, v.fraud),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['retur-bukti'] }),
    onError: () => toast.error('Gagal menyimpan tanda'),
  })

  const rows: ReturBukti[] = data?.retur ?? []
  // HP: tampilkan 10 kasus dulu (tiap kasus memuat banyak foto) dan lipat isinya sampai diketuk.
  const [tampil, setTampil] = useState(10)
  const [terbuka, setTerbuka] = useState<Set<string>>(new Set())
  const [alamatBuka, setAlamatBuka] = useState(false)
  useEffect(() => { setTampil(10) }, [hanyaSampai, hanyaSanggah, minTanda, mp])
  const bukaTutup = (k: string) =>
    setTerbuka((t) => { const n = new Set(t); if (n.has(k)) n.delete(k); else n.add(k); return n })

  return (
    <div className="w-full space-y-4 px-4 py-4 sm:space-y-6 sm:px-6 sm:py-6 lg:px-8">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h1 className="text-xl font-semibold text-ink">Bukti Retur</h1>
        </div>
        {bisaTarik && <button
          onClick={() => sync.mutate()}
          disabled={sync.isPending}
          className="flex items-center gap-2 rounded-lg bg-bg-3 px-3 py-2 text-sm text-ink-2 hover:text-ink disabled:opacity-50"
        >
          <RefreshCw size={15} className={sync.isPending ? 'animate-spin' : ''} />
          {sync.isPending ? 'Menarik…' : 'Tarik data retur'}
        </button>}
      </div>

      {pola && (
        <div className="grid grid-cols-3 gap-2 sm:gap-3">
          <div className="rounded-xl bg-bg-2 p-3 sm:p-4">
            <div className="text-xs text-ink-3">Barang sampai lalu direfund</div>
            <div className="mt-1 text-xl font-semibold text-danger tabular-nums sm:text-2xl">
              {fmtNum(pola.ringkas.kasus)}
            </div>
            <div className="mt-1 hidden text-xs text-ink-3 sm:block">
              kerugian {fmtRp(pola.ringkas.kerugian_total)}
            </div>
          </div>
          <div className="rounded-xl bg-bg-2 p-3 sm:p-4">
            <div className="text-xs text-ink-3">Dipesan jam 00–03</div>
            <div className="mt-1 text-xl font-semibold text-ink tabular-nums sm:text-2xl">
              {pola.sebaran_jam.persen_kasus}%
            </div>
            <div className="mt-1 hidden text-xs text-ink-3 sm:block">
              baseline semua order {pola.sebaran_jam.persen_baseline}%
              {pola.sebaran_jam.pengayaan_kali
                ? ` · ${pola.sebaran_jam.pengayaan_kali}× lebih sering`
                : ''}
            </div>
          </div>
          <div className="rounded-xl bg-bg-2 p-3 sm:p-4">
            <div className="text-xs text-ink-3">Alamat dengan &gt;1 kasus</div>
            <div className="mt-1 text-xl font-semibold text-ink tabular-nums sm:text-2xl">
              {fmtNum(pola.ringkas.alamat_berulang)}
            </div>
            <div className="mt-1 hidden text-xs text-ink-3 sm:block">
              jam malam bukan penyaring, hanya pembobot
            </div>
          </div>
        </div>
      )}

      {(data?.pembeli_berulang?.length ?? 0) > 0 && (
        <div className="rounded-xl border border-border bg-bg-2 p-4 sm:p-5">
          <div className="text-sm font-medium text-ink">Pembeli untuk ditinjau</div>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[640px] text-sm">
              <thead>
                <tr className="text-left text-xs text-ink-3">
                  <th className="pb-2 pr-4 font-normal">Pembeli</th>
                  <th className="pb-2 pr-4 font-normal">Marketplace</th>
                  <th className="pb-2 pr-4 text-right font-normal">Retur</th>
                  <th className="pb-2 pr-4 text-right font-normal">Barang sampai</th>
                  <th className="pb-2 pr-4 text-right font-normal">Klaim kondisi</th>
                  <th className="pb-2 pr-4 text-right font-normal">Ditandai fraud</th>
                  <th className="pb-2 pr-4 text-right font-normal">Kerugian</th>
                  <th className="pb-2 pr-4 font-normal">Terakhir</th>
                  <th className="pb-2" />
                </tr>
              </thead>
              <tbody>
                {data!.pembeli_berulang!.map((b) => (
                  <tr key={b.pembeli} className="border-t border-border">
                    <td className="py-2 pr-4">
                      <div className="text-ink">{b.pembeli}</div>
                      {b.kota && <div className="text-xs text-ink-3">{b.kota}</div>}
                    </td>
                    <td className="py-2 pr-4">
                      <span className="flex flex-wrap gap-1">
                        {b.marketplace.map((m) => <BadgeMarketplace key={m} mp={m} />)}
                      </span>
                    </td>
                    <td className="py-2 pr-4 text-right tabular-nums font-medium text-danger">{b.kasus}</td>
                    <td className="py-2 pr-4 text-right tabular-nums text-ink-2">{b.barang_sampai}</td>
                    <td className="py-2 pr-4 text-right tabular-nums text-ink-2">{b.klaim_barang}</td>
                    <td className={`py-2 pr-4 text-right tabular-nums ${b.fraud ? 'font-medium text-danger' : 'text-ink-3'}`}>{b.fraud ?? 0}</td>
                    <td className="py-2 pr-4 text-right tabular-nums text-ink-2">{fmtRp(b.rugi)}</td>
                    <td className="py-2 pr-4 text-ink-3 whitespace-nowrap">
                      {tglTerakhir(b.terakhir)}
                    </td>
                    <td className="py-2 text-right">
                      <button onClick={() => { navigator.clipboard?.writeText(b.pembeli); toast.success('Username disalin') }}
                        className="rounded-md px-2 py-1 text-xs text-ink-3 hover:bg-bg-3 hover:text-ink">Salin</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {(data?.alamat_teratas?.length ?? 0) > 0 && (
        <div className="rounded-xl border border-border bg-bg-2 p-4 sm:p-5">
          <button onClick={() => setAlamatBuka((x) => !x)} aria-expanded={alamatBuka}
            className="flex w-full items-center justify-between text-left sm:cursor-default">
            <span className="text-sm font-medium text-ink">Alamat yang berulang kali meretur</span>
            <ChevronDown size={16} className={`text-ink-3 transition-transform sm:hidden ${alamatBuka ? 'rotate-180' : ''}`} />
          </button>
          <div className={alamatBuka ? '' : 'hidden sm:block'}>
          <p className="mt-1 text-xs text-ink-3">
            Banyak retur dari satu akun masih bisa penjelasan biasa. Banyak retur
            dari akun <span className="text-ink-2">berbeda</span> di alamat yang
            sama jauh lebih sulit dijelaskan.
          </p>
          <div className="mt-4 overflow-x-auto">
            <table className="kartu-hp w-full min-w-[460px] text-sm">
              <thead>
                <tr className="text-left text-xs text-ink-3">
                  <th className="pb-2 pr-4 font-normal">Kota</th>
                  <th className="pb-2 pr-4 font-normal">Marketplace</th>
                  <th className="pb-2 pr-4 text-right font-normal">Retur</th>
                  <th className="pb-2 pr-4 text-right font-normal">Akun berbeda</th>
                  <th className="pb-2 pr-4 text-right font-normal">Nilai</th>
                  <th className="pb-2 font-normal">Terakhir</th>
                </tr>
              </thead>
              <tbody>
                {data!.alamat_teratas!.map((a) => (
                  <tr key={a.alamat_key} className="border-t border-border">
                    <td className="py-2 pr-4 text-ink-2">{a.kota ?? '—'}</td>
                    <td className="py-2 pr-4">
                      <span className="flex flex-wrap gap-1">
                        {a.marketplace.map((m) => <BadgeMarketplace key={m} mp={m} />)}
                      </span>
                    </td>
                    <td className="py-2 pr-4 text-right tabular-nums text-ink">{a.kasus}</td>
                    <td
                      className={`py-2 pr-4 text-right tabular-nums ${
                        a.akun_berbeda > 1 ? 'font-semibold text-danger' : 'text-ink-2'
                      }`}
                    >
                      {a.akun_berbeda}
                    </td>
                    <td className="py-2 pr-4 text-right tabular-nums text-ink-2">{fmtRp(a.rugi)}</td>
                    <td className="py-2 text-ink-3 whitespace-nowrap">{tglTerakhir(a.terakhir)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 pt-1 text-sm">
        <label className="flex items-center gap-2 text-ink-2">
          <input
            type="checkbox"
            checked={hanyaSampai}
            onChange={(e) => setHanyaSampai(e.target.checked)}
          />
          Hanya yang barangnya sudah sampai
        </label>
        <label className="flex items-center gap-2 text-ink-2">
          <input
            type="checkbox"
            checked={hanyaSanggah}
            onChange={(e) => setHanyaSanggah(e.target.checked)}
          />
          Hanya yang masih bisa disanggah
        </label>
        <div className="tabbar !gap-1.5 w-full sm:w-auto sm:!flex-wrap sm:items-center">
          <span className="hidden text-ink-3 sm:inline">Marketplace:</span>
          {['', 'tiktok', 'shopee'].map((m) => (
            <button
              key={m || 'semua'}
              onClick={() => setMp(m)}
              className={`rounded-md px-2 py-1 text-xs transition-colors ${
                mp === m ? 'bg-accent/15 text-accent' : 'text-ink-3 hover:bg-bg-3 hover:text-ink-2'
              }`}
            >
              {m === '' ? 'semua' : LABEL_MP[m]}
              {data?.per_marketplace && m !== '' && mp === ''
                ? ` (${data.per_marketplace[m] ?? 0})`
                : ''}
            </button>
          ))}
        </div>

        <div className="tabbar !gap-1.5 w-full sm:w-auto sm:!flex-wrap sm:items-center">
          <span className="text-ink-3">Tanda janggal:</span>
          {[0, 1, 2, 3].map((n) => (
            <button
              key={n}
              onClick={() => setMinTanda(n)}
              className={`rounded-md px-2 py-1 text-xs transition-colors ${
                minTanda === n
                  ? 'bg-accent/15 text-accent'
                  : 'text-ink-3 hover:bg-bg-3 hover:text-ink-2'
              }`}
            >
              {n === 0 ? 'semua' : `≥${n}`}
            </button>
          ))}
        </div>
        {data && (
          <span className="text-ink-3">
            {fmtNum(data.total)} retur · {fmtNum(data.tanpa_foto_bukti ?? 0)} tanpa foto ·{' '}
            {fmtNum(data.masih_bisa_disanggah ?? 0)} masih bisa disanggah · {fmtNum(data.ditandai_fraud ?? 0)} ditandai fraud
          </span>
        )}
      </div>

      {isLoading && <div className="text-sm text-ink-3">Memuat…</div>}

      {!isLoading && rows.length === 0 && (
        <div className="rounded-xl bg-bg-2 p-6 text-sm text-ink-3">
          {data?.catatan ?? 'Belum ada data retur.'}
        </div>
      )}

      <div className="space-y-6">
        {rows.slice(0, tampil).map((r) => {
          const kunci = `${r.marketplace}-${r.return_sn}`
          const buka = terbuka.has(kunci)
          return (
          <div key={kunci} className="rounded-xl border border-border bg-bg-2 p-4 sm:p-6">
            <div onClick={() => bukaTutup(kunci)} className="flex cursor-pointer flex-wrap items-start justify-between gap-3 sm:cursor-default">
              <div className="min-w-0">
                <div className="text-sm font-medium text-ink truncate">
                  {r.produk ?? r.order_id}
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-ink-3">
                  <BadgeMarketplace mp={r.marketplace} />
                  <span>
                    {r.order_id} · {r.buyer_username ?? 'pembeli tidak diketahui'} ·{' '}
                    {r.status ?? '—'}
                  </span>
                </div>
              </div>
              <div className="text-right shrink-0">
                <div className="text-sm font-semibold text-danger tabular-nums">
                  {fmtRp(r.kerugian_tercatat ?? r.refund_amount)}
                </div>
                <div className={`mt-1.5 flex items-center justify-end gap-1 text-xs ${warnaTenggat(r.sisa_hari_sanggah)}`}>
                  <Clock size={12} />
                  {labelTenggat(r.sisa_hari_sanggah)}
                </div>
                {bisaTandai && (
                  <button
                    onClick={(e) => { e.stopPropagation(); tandai.mutate({ mp: r.marketplace, sn: r.return_sn, fraud: !r.fraud }) }}
                    disabled={tandai.isPending}
                    className={`mt-2 rounded-md border px-2.5 py-1 text-xs transition-colors ${
                      r.fraud ? 'border-danger/40 bg-danger-bg text-danger' : 'border-border text-ink-3 hover:text-ink'
                    }`}
                  >
                    {r.fraud ? 'Ditandai fraud (batalkan)' : 'Tandai fraud'}
                  </button>
                )}
              </div>
            </div>

            {superadmin && MENUNGGU_PENJUAL.includes(r.status ?? '') && (
              <div className="mt-3" onClick={(e) => e.stopPropagation()}>
                {r.marketplace === 'lazada'
                  ? <div className="text-xs text-ink-3">Setujui atau tolak retur Lazada lewat Seller Center.</div>
                  : <AksiRetur marketplace={r.marketplace} returnSn={r.return_sn} refund={r.refund_amount} orderId={r.order_id} />}
              </div>
            )}

            <div className={`mt-4 gap-x-12 gap-y-6 lg:grid-cols-[minmax(0,1fr)_auto] ${buka ? 'grid' : 'hidden sm:grid'}`}>
            <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              {r.barang_sudah_sampai && (
                <span className="inline-flex items-center gap-1 rounded-md bg-danger-bg px-2 py-1 text-xs text-danger border border-danger/30">
                  <PackageCheck size={12} /> barang sudah sampai lalu diretur
                </span>
              )}
              {r.foto_pembeli.length === 0 && (
                <span className="inline-flex items-center gap-1 rounded-md bg-warning-bg px-2 py-1 text-xs text-warning">
                  <ImageOff size={12} /> pembeli tidak mengunggah foto
                </span>
              )}
              {(r.alasan_label || r.alasan_kode) && (
                <span
                  className="rounded-md bg-bg-3 px-2 py-1 text-xs text-ink-2"
                  title={r.alasan_kode ?? undefined}
                >
                  {r.alasan_label ?? r.alasan_kode}
                </span>
              )}
            </div>

            {r.tanda.length > 0 && (
              <div className="mt-3 flex flex-wrap items-center gap-1.5">
                {r.tanda.map((t) => (
                  <span
                    key={t}
                    className="rounded-md border border-warning/30 bg-warning-bg px-2 py-0.5 text-[11px] text-warning"
                  >
                    {t}
                  </span>
                ))}
              </div>
            )}

            {r.diterima_oleh && (
              <p className="mt-3 max-w-xl text-xs leading-relaxed text-ink-3" title="dari catatan jasa kirim">
                {r.diterima_oleh}
              </p>
            )}

            {r.alasan_tulisan && (
              <p className="mt-4 max-w-xl rounded-lg bg-bg-3 px-4 py-3 text-sm italic leading-relaxed text-ink-2">
                “{r.alasan_tulisan}”
              </p>
            )}

            {r.riwayat.length > 0 && (
              <ol className="mt-4 max-w-xl space-y-2 border-l border-border pl-4 text-xs leading-relaxed">
                {r.riwayat.map((e, i) => (
                  <li key={i} className="text-ink-3">
                    <span className="text-ink-2">{e.role ?? '—'}</span>
                    {' · '}
                    {e.keterangan ?? e.event}
                    {e.alasan ? <span className="italic">, “{e.alasan}”</span> : null}
                  </li>
                ))}
              </ol>
            )}

            </div>

            <div className="flex flex-wrap items-start gap-x-10 gap-y-6">
              <div>
                <div className="mb-3 flex items-center gap-1.5 text-xs text-ink-3">
                  <AlertTriangle size={12} /> Foto dari pembeli
                </div>
                <div className="flex flex-wrap gap-3.5">
                  {r.foto_pembeli.length > 0 ? (
                    r.foto_pembeli.map((u) => <Foto key={u} url={u} alt="bukti pembeli" />)
                  ) : (
                    <span className="text-xs text-ink-3">tidak ada</span>
                  )}
                  {r.video_pembeli.map((u) => (
                    <a
                      key={u}
                      href={u}
                      target="_blank"
                      rel="noreferrer"
                      className="flex h-28 w-28 items-center justify-center rounded-lg border border-border bg-bg-3 text-xs text-ink-2"
                    >
                      video
                    </a>
                  ))}
                </div>
              </div>
              <div className="sm:border-l sm:border-border sm:pl-12">
                <div className="mb-3 flex items-center gap-1.5 text-xs text-ink-3">
                  <ShieldAlert size={12} /> Produk asli
                </div>
                <div className="flex flex-wrap gap-3.5">
                  {r.foto_produk_asli.length > 0 ? (
                    r.foto_produk_asli.slice(0, 4).map((u) => (
                      <Foto key={u} url={u} alt="produk asli" />
                    ))
                  ) : (
                    <span className="text-xs text-ink-3">tidak ada</span>
                  )}
                </div>
              </div>
            </div>
            </div>
            {!buka && (
              <button onClick={() => bukaTutup(kunci)} className="mt-3 flex w-full items-center justify-center gap-1 rounded-lg bg-bg-3 text-xs text-ink-2 sm:hidden">
                <ChevronDown size={14} /> Lihat foto & rincian
              </button>
            )}
          </div>
          )
        })}
        {rows.length > tampil && (
          <button onClick={() => setTampil((n) => n + 10)}
            className="w-full rounded-xl border border-border bg-bg-2 py-3 text-sm text-ink-2 hover:text-ink">
            Muat lagi ({fmtNum(rows.length - tampil)} tersisa)
          </button>
        )}
      </div>
    </div>
  )
}
