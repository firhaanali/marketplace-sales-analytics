import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { getMatriksIzin, ubahIzinUser, type GrupIzin, type LevelIzin } from '@/api'
import type { AuthUser } from '@/store/authStore'
import { useToast } from '@/components/ui'

const PERAN = ['superadmin', 'staff', 'viewer'] as const
type Peran = (typeof PERAN)[number]
const LABEL_PERAN: Record<string, string> = { superadmin: 'Superadmin', staff: 'Staff', viewer: 'Viewer' }
const LEVEL: LevelIzin[] = ['tidak', 'baca', 'ubah']
const LABEL_LEVEL: Record<LevelIzin, string> = { tidak: 'Tidak', baca: 'Baca', ubah: 'Ubah' }
const KELAS_LEVEL: Record<LevelIzin, string> = {
  ubah: 'bg-success-bg text-success',
  baca: 'bg-accent/10 text-accent',
  tidak: 'bg-bg-3 text-ink-3',
}

export const useMatriksIzin = () =>
  useQuery({ queryKey: ['izin-matriks'], queryFn: getMatriksIzin, staleTime: 10 * 60_000 })

/** How many groups this user is narrowed in, for the user list. */
export function jumlahDibatasi(u: AuthUser) {
  return Object.keys(u.izin ?? {}).length
}

const batasPeran = (g: GrupIzin, u: AuthUser): LevelIzin => g.peran[u.role as Peran] ?? 'tidak'

/** The switch when it narrows the role, otherwise what the role allows. */
function levelUser(g: GrupIzin, u: AuthUser): LevelIzin {
  const maks = batasPeran(g, u)
  const setel = u.izin?.[g.kode] as LevelIzin | undefined
  return setel && LEVEL.indexOf(setel) < LEVEL.indexOf(maks) ? setel : maks
}

function Lencana({ level }: { level: LevelIzin }) {
  return <span className={`text-[11px] px-2 py-0.5 rounded-[6px] font-medium ${KELAS_LEVEL[level]}`}>{LABEL_LEVEL[level]}</span>
}

function PilihLevel({ g, u, sibuk, onPilih }: {
  g: GrupIzin; u: AuthUser; sibuk: boolean; onPilih: (l: LevelIzin) => void
}) {
  const maks = batasPeran(g, u)
  const nilai = levelUser(g, u)
  const dipersempit = nilai !== maks
  return (
    <div role="radiogroup" aria-label={`${g.label} untuk ${u.username}`}
      className={`inline-flex shrink-0 rounded-[8px] border border-border bg-bg-3 p-0.5 ${sibuk ? 'opacity-60 pointer-events-none' : ''}`}>
      {LEVEL.map(l => {
        const tersedia = LEVEL.indexOf(l) <= LEVEL.indexOf(maks)
        const aktif = nilai === l
        return (
          <button key={l} type="button" role="radio" aria-checked={aktif} disabled={!tersedia}
            title={tersedia ? undefined : `Di atas batas peran ${LABEL_PERAN[u.role] ?? u.role}`}
            onClick={() => !aktif && onPilih(l)}
            className={`text-[11px] px-2.5 py-1 rounded-[6px] transition-colors disabled:opacity-30 disabled:cursor-not-allowed ${
              aktif
                ? dipersempit ? 'bg-warning-bg text-warning font-medium' : 'bg-bg-2 text-ink font-medium shadow-sm'
                : 'text-ink-3 enabled:hover:text-ink'
            }`}>
            {LABEL_LEVEL[l]}
          </button>
        )
      })}
    </div>
  )
}

function Keterangan({ g }: { g: GrupIzin }) {
  return (
    <>
      <div className="text-ink">{g.label}</div>
      <div className="text-[11px] text-ink-3 mt-0.5">{g.lihat}</div>
      <div className="text-[11px] text-ink-3">{g.ubah ? `Ubah: ${g.ubah}` : 'Hanya laporan, tidak ada yang bisa diubah'}</div>
    </>
  )
}

/** One save at a time, so quick clicks can't overwrite each other's switches. */
function useSimpanIzin() {
  const qc = useQueryClient()
  const toast = useToast()
  const [sibuk, setSibuk] = useState(false)
  const simpan = async (u: AuthUser, g: GrupIzin, level: LevelIzin) => {
    const izin = { ...(u.izin ?? {}) } as Record<string, LevelIzin>
    if (level === batasPeran(g, u)) delete izin[g.kode]   // same as the role: no switch stored
    else izin[g.kode] = level
    setSibuk(true)
    try {
      const { data } = await ubahIzinUser(u.id, izin)
      qc.setQueryData<AuthUser[]>(['users'], lama => lama?.map(x => (x.id === data.id ? data : x)))
      toast.success(`Izin ${u.username} untuk ${g.label}: ${LABEL_LEVEL[level]}`)
    } catch (e: unknown) {
      const err = e as { response?: { data?: { detail?: string } } }
      toast.error(err?.response?.data?.detail ?? 'Gagal menyimpan izin')
    } finally { setSibuk(false) }
  }
  return { simpan, sibuk }
}

export function HakAkses({ users }: { users: AuthUser[] }) {
  const { data, isLoading } = useMatriksIzin()
  const { simpan, sibuk } = useSimpanIzin()
  const diatur = users.filter(u => u.role !== 'superadmin')
  const garis = (i: number) => (i === 0 ? 'border-l border-border' : '')

  return (
    <div className="rounded-[10px] border border-border bg-bg-2">
      <div className="border-b border-border px-5 py-3.5">
        <span className="text-sm font-medium text-ink">Hak akses</span>
        <p className="text-xs text-ink-3 mt-0.5">
          Peran menentukan batas atas. Izin tiap user bisa dipersempit; perubahan langsung tersimpan dan tercatat di
          Audit Trail. Superadmin selalu penuh.
        </p>
      </div>
      {isLoading || !data ? (
        <p className="py-10 text-center text-sm text-ink-3">Memuat…</p>
      ) : (
        <>
          <div className="hidden md:block overflow-x-auto">
            <table className="w-full text-sm border-collapse">
              <thead>
                <tr className="text-[11px] text-ink-3">
                  <th rowSpan={2} className="px-4 py-2 text-left font-medium align-bottom border-b border-border">Fitur</th>
                  <th colSpan={PERAN.length} className="px-3 pt-2 text-left font-medium border-l border-border">Batas peran</th>
                  {diatur.length > 0 && (
                    <th colSpan={diatur.length} className="px-3 pt-2 text-left font-medium border-l border-border">Izin per user</th>
                  )}
                </tr>
                <tr className="text-[11px] text-ink-3 border-b border-border">
                  {PERAN.map((p, i) => <th key={p} className={`px-3 pb-2 pt-1 text-left font-normal ${garis(i)}`}>{LABEL_PERAN[p]}</th>)}
                  {diatur.map((u, i) => (
                    <th key={u.id} className={`px-3 pb-2 pt-1 text-left font-normal whitespace-nowrap ${garis(i)}`}>
                      <span className="text-xs font-medium text-ink">{u.username}</span> {LABEL_PERAN[u.role] ?? u.role}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.grup.map(g => (
                  <tr key={g.kode} className="border-b border-border last:border-0 align-top">
                    <td className="px-4 py-3 min-w-[260px] max-w-[420px]"><Keterangan g={g} /></td>
                    {PERAN.map((p, i) => <td key={p} className={`px-3 py-3 ${garis(i)}`}><Lencana level={g.peran[p]} /></td>)}
                    {diatur.map((u, i) => (
                      <td key={u.id} className={`px-3 py-2.5 ${garis(i)}`}>
                        <PilihLevel g={g} u={u} sibuk={sibuk} onPilih={l => simpan(u, g, l)} />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="md:hidden divide-y divide-border">
            {data.grup.map(g => (
              <div key={g.kode} className="px-4 py-3 space-y-2 text-sm">
                <div><Keterangan g={g} /></div>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-ink-3">
                  {PERAN.map(p => <span key={p} className="inline-flex items-center gap-1">{LABEL_PERAN[p]} <Lencana level={g.peran[p]} /></span>)}
                </div>
                {diatur.map(u => (
                  <div key={u.id} className="flex items-center justify-between gap-2">
                    <span className="text-xs text-ink truncate">{u.username}</span>
                    <PilihLevel g={g} u={u} sibuk={sibuk} onPilih={l => simpan(u, g, l)} />
                  </div>
                ))}
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  )
}
