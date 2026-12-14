import { KeyRound as IkonKeyRound, ShieldCheck as IkonShieldCheck, Trash2 as IkonTrash2 } from 'lucide-react'
import { useState } from 'react'
import LipatHP from '@/components/LipatHP'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  getUsers, createUser, updateUser, resetUserPassword,
  deleteUser, getAuditLogs, changePassword,
} from '@/api'
import { AREA, LABEL_AREA, aksesUser, type Area } from '@/config/area'
import { useAuthStore } from '@/store/authStore'
import type { AuthUser } from '@/store/authStore'
import { useToast } from '@/components/ui'
import { HakAkses, jumlahDibatasi } from '@/components/HakAkses'
import Lapisan from '@/components/ui/Lapisan'

const ROLE_LABEL: Record<string, string> = {
  superadmin: 'Superadmin',
  staff: 'Staff',
  viewer: 'Viewer',
}
const ROLE_CLASS: Record<string, string> = {
  superadmin: 'bg-accent/10 text-accent',
  staff: 'bg-success-bg text-success',
  viewer: 'bg-bg-3 text-ink-3',
}

type Tab = 'users' | 'akses' | 'audit'

export default function Users() {
  const qc = useQueryClient()
  const toast = useToast()
  const currentUser = useAuthStore(s => s.user)
  const [tab, setTab] = useState<Tab>('users')

  const { data: users = [], isLoading } = useQuery({
    queryKey: ['users'],
    queryFn: () => getUsers().then(r => r.data),
  })

  const [newForm, setNewForm] = useState<{ username: string; email: string; password: string; role: string; akses: Area[] }>(
    { username: '', email: '', password: '', role: 'viewer', akses: [...AREA] },
  )
  const [creating, setCreating] = useState(false)
  const [createErrors, setCreateErrors] = useState<Record<string, string>>({})

  const handleCreate = async () => {
    const errs: Record<string, string> = {}
    if (!newForm.username.trim()) errs.username = 'Username wajib diisi'
    if (newForm.password.length < 6) errs.password = 'Minimal 6 karakter'
    if (newForm.role !== 'superadmin' && newForm.akses.length === 0) errs.akses = 'Pilih minimal satu area'
    if (Object.keys(errs).length) { setCreateErrors(errs); return }
    setCreating(true)
    try {
      await createUser({ ...newForm, email: newForm.email || undefined })
      toast.success(`User ${newForm.username} berhasil dibuat`)
      setNewForm({ username: '', email: '', password: '', role: 'viewer', akses: [...AREA] })
      setCreateErrors({})
      qc.invalidateQueries({ queryKey: ['users'] })
    } catch (e: unknown) {
      const axiosErr = e as { response?: { data?: { detail?: string } } }
      toast.error(axiosErr?.response?.data?.detail ?? 'Gagal membuat user')
    } finally { setCreating(false) }
  }

  const handleAkses = async (u: AuthUser, area: Area) => {
    const kini = aksesUser(u)
    const next = kini.includes(area) ? kini.filter(a => a !== area) : AREA.filter(a => a === area || kini.includes(a))
    if (next.length === 0) { toast.error('Minimal satu area harus aktif'); return }
    try {
      await updateUser(u.id, { akses: next })
      toast.success(`Akses ${u.username}: ${next.map(a => LABEL_AREA[a]).join(' + ')}`)
      qc.invalidateQueries({ queryKey: ['users'] })
    } catch (e: unknown) {
      const axiosErr = e as { response?: { data?: { detail?: string } } }
      toast.error(axiosErr?.response?.data?.detail ?? 'Gagal mengubah akses')
    }
  }

  const handleToggle = async (u: AuthUser) => {
    if (u.id === currentUser?.id) { toast.error('Tidak bisa menonaktifkan akun sendiri'); return }
    try {
      await updateUser(u.id, { is_active: !u.is_active })
      toast.success(`${u.username} ${u.is_active ? 'dinonaktifkan' : 'diaktifkan'}`)
      qc.invalidateQueries({ queryKey: ['users'] })
    } catch { toast.error('Gagal mengubah status') }
  }

  const [pwForm, setPwForm] = useState({ old: '', new1: '', new2: '' })
  const [pwSaving, setPwSaving] = useState(false)
  const handleChangePw = async () => {
    if (pwForm.new1 !== pwForm.new2) { toast.error('Password baru tidak cocok'); return }
    if (pwForm.new1.length < 6) { toast.error('Minimal 6 karakter'); return }
    setPwSaving(true)
    try {
      const res = await changePassword(pwForm.old, pwForm.new1)
      // Other sessions end with the old password; keep this one on the token the server just issued.
      const tokenBaru = res.data?.access_token
      const { user, setAuth } = useAuthStore.getState()
      if (tokenBaru && user) setAuth(tokenBaru, user)
      toast.success('Password berhasil diubah. Perangkat lain perlu login ulang.')
      setPwForm({ old: '', new1: '', new2: '' })
    } catch (e: unknown) {
      const axiosErr = e as { response?: { data?: { detail?: string } } }
      toast.error(axiosErr?.response?.data?.detail ?? 'Gagal mengubah password')
    } finally { setPwSaving(false) }
  }

  const [resetTarget, setResetTarget] = useState<AuthUser | null>(null)
  const [resetPw, setResetPw] = useState('')
  const [resetting, setResetting] = useState(false)
  const handleReset = async () => {
    if (!resetTarget || resetPw.length < 6) return
    setResetting(true)
    try {
      await resetUserPassword(resetTarget.id, resetPw)
      toast.success(`Password ${resetTarget.username} berhasil direset`)
      setResetTarget(null); setResetPw('')
      qc.invalidateQueries({ queryKey: ['users'] })
    } catch { toast.error('Gagal reset password') } finally { setResetting(false) }
  }

  const [deleteTarget, setDeleteTarget] = useState<AuthUser | null>(null)
  const [deleting, setDeleting] = useState(false)
  const handleDelete = async () => {
    if (!deleteTarget) return
    setDeleting(true)
    try {
      await deleteUser(deleteTarget.id)
      toast.success(`User ${deleteTarget.username} berhasil dihapus`)
      setDeleteTarget(null)
      qc.invalidateQueries({ queryKey: ['users'] })
    } catch { toast.error('Gagal menghapus user') } finally { setDeleting(false) }
  }

  const [auditPage, setAuditPage] = useState(1)
  const [auditFilter, setAuditFilter] = useState({ action: '', resource_type: '', username: '' })
  const auditQuery = useQuery({
    queryKey: ['audit-logs', auditPage, auditFilter],
    queryFn: () => getAuditLogs({ page: auditPage, page_size: 50, ...auditFilter }).then(r => r.data),
    enabled: tab === 'audit',
  })

  return (
    <div className="w-full px-4 py-6 sm:px-6 lg:px-8 space-y-5">
      <div className="fade-up">
        <h1 className="font-display text-3xl text-ink">Manajemen Akun</h1>
      </div>

      <div className="flex gap-1 border-b border-border fade-up-1">
        {(['users', 'akses', 'audit'] as Tab[]).map(t => (
          <button key={t} onClick={() => setTab(t)}
            className={`px-4 py-2.5 text-sm transition-colors -mb-px border-b-2 ${
              tab === t ? 'text-accent border-accent font-medium' : 'text-ink-2 border-transparent hover:text-ink'
            }`}>
            {t === 'users' ? 'Daftar User' : t === 'akses' ? 'Hak Akses' : 'Audit Trail'}
          </button>
        ))}
      </div>

      {tab === 'users' && (
        <div className="flex flex-col gap-4 fade-up">
          <div className="order-2 md:order-none grid grid-cols-1 xl:grid-cols-2 gap-4">
            <LipatHP judul="Buat user baru"><div className="rounded-[10px] border border-border bg-bg-2">
              <div className="border-b border-border px-5 py-3.5">
                <span className="text-sm font-medium text-ink">Buat User Baru</span>
              </div>
              <div className="p-5 space-y-3.5">
                <div>
                  <label className="text-[11px] font-medium text-ink-3 block mb-1.5">Username *</label>
                  <input value={newForm.username} onChange={e => setNewForm(f => ({ ...f, username: e.target.value }))}
                    placeholder="nama_staff" className="w-full px-3.5 py-2 text-sm bg-bg-3 border border-border-2 rounded-[10px] text-ink focus:outline-none focus:ring-2 focus:ring-accent/20 focus:border-accent transition-colors" />
                  {createErrors.username && <p className="text-xs text-danger mt-1">{createErrors.username}</p>}
                </div>
                <div>
                  <label className="text-[11px] font-medium text-ink-3 block mb-1.5">Email</label>
                  <input type="email" value={newForm.email} onChange={e => setNewForm(f => ({ ...f, email: e.target.value }))}
                    placeholder="staff@contoh.com" className="w-full px-3.5 py-2 text-sm bg-bg-3 border border-border-2 rounded-[10px] text-ink focus:outline-none focus:ring-2 focus:ring-accent/20 focus:border-accent transition-colors" />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="text-[11px] font-medium text-ink-3 block mb-1.5">Password *</label>
                    <input type="password" value={newForm.password} onChange={e => setNewForm(f => ({ ...f, password: e.target.value }))}
                      placeholder="min 6 karakter" className="w-full px-3.5 py-2 text-sm bg-bg-3 border border-border-2 rounded-[10px] text-ink focus:outline-none focus:ring-2 focus:ring-accent/20 focus:border-accent transition-colors" />
                    {createErrors.password && <p className="text-xs text-danger mt-1">{createErrors.password}</p>}
                  </div>
                  <div>
                    <label className="text-[11px] font-medium text-ink-3 block mb-1.5">Role *</label>
                    <select value={newForm.role} onChange={e => setNewForm(f => ({ ...f, role: e.target.value }))}
                      className="w-full px-3.5 py-2 text-sm bg-bg-3 border border-border-2 rounded-[10px] text-ink focus:outline-none focus:ring-2 focus:ring-accent/20 focus:border-accent transition-colors">
                      <option value="viewer">Viewer</option>
                      <option value="staff">Staff</option>
                      <option value="superadmin">Superadmin</option>
                    </select>
                  </div>
                </div>
                <div>
                  <label className="text-[11px] font-medium text-ink-3 block mb-1.5">Akses area *</label>
                  {newForm.role === 'superadmin' ? (
                    <p className="text-xs text-ink-3">Superadmin selalu punya kedua area.</p>
                  ) : (
                    <div className="flex flex-wrap gap-3">
                      {AREA.map(a => (
                        <label key={a} className="flex items-center gap-1.5 text-sm text-ink-2">
                          <input
                            type="checkbox"
                            checked={newForm.akses.includes(a)}
                            onChange={() => setNewForm(f => ({
                              ...f,
                              akses: f.akses.includes(a) ? f.akses.filter(x => x !== a) : AREA.filter(x => x === a || f.akses.includes(x)),
                            }))}
                          />
                          {LABEL_AREA[a]}
                        </label>
                      ))}
                    </div>
                  )}
                  <p className="text-[11px] text-ink-3 mt-1">
                    Bisnis = dashboard, laba, keuangan, harga, promosi, HPP. Omnichannel = pesanan, stok, resi, retur.
                  </p>
                  {createErrors.akses && <p className="text-xs text-danger mt-1">{createErrors.akses}</p>}
                </div>
                <button onClick={handleCreate} disabled={creating}
                  className="w-full py-2.5 rounded-xl bg-accent text-white text-sm font-medium hover:bg-accent/90 transition-colors disabled:opacity-50 flex items-center justify-center gap-2">
                  {creating && <span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />}
                  {creating ? 'Membuat…' : '+ Buat User'}
                </button>
              </div>
            </div></LipatHP>

            <LipatHP judul="Ganti password saya"><div className="rounded-[10px] border border-border bg-bg-2">
              <div className="border-b border-border px-5 py-3.5">
                <span className="text-sm font-medium text-ink">Ganti Password Saya</span>
                <p className="text-xs text-ink-3 mt-0.5">Login sebagai: <strong>{currentUser?.username}</strong></p>
              </div>
              <div className="p-5 space-y-3.5">
                {(['old', 'new1', 'new2'] as const).map((key, idx) => (
                  <div key={key}>
                    <label className="text-[11px] font-medium text-ink-3 block mb-1.5">
                      {idx === 0 ? 'Password Lama' : idx === 1 ? 'Password Baru' : 'Konfirmasi Password Baru'}
                    </label>
                    <input type="password" value={pwForm[key]} onChange={e => setPwForm(f => ({ ...f, [key]: e.target.value }))}
                      placeholder="••••••••" className="w-full px-3.5 py-2 text-sm bg-bg-3 border border-border-2 rounded-[10px] text-ink focus:outline-none focus:ring-2 focus:ring-accent/20 focus:border-accent transition-colors" />
                  </div>
                ))}
                <button onClick={handleChangePw} disabled={pwSaving || !pwForm.old || !pwForm.new1 || !pwForm.new2}
                  className="w-full py-2.5 rounded-xl bg-accent text-white text-sm font-medium hover:bg-accent/90 transition-colors disabled:opacity-50 flex items-center justify-center gap-2">
                  {pwSaving && <span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />}
                  {pwSaving ? 'Menyimpan…' : 'Simpan Password Baru'}
                </button>
              </div>
            </div></LipatHP>
          </div>

          <div className="order-1 md:order-none rounded-[10px] border border-border bg-bg-2">
            <div className="border-b border-border px-5 py-3.5">
              <span className="text-sm font-medium text-ink">Daftar User <span className="text-ink-3 font-normal">({users.length} akun)</span></span>
            </div>
            <div className="overflow-x-auto">
              {isLoading ? (
                <p className="py-10 text-center text-sm text-ink-3">Memuat…</p>
              ) : (
                <table className="kartu-hp w-full min-w-[700px] text-sm border-collapse">
                  <thead>
                    <tr>{['Username', 'Email', 'Role', 'Akses', 'Status', 'Terakhir Login', ''].map((h, i) => (
                      <th key={i} className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 border-b border-border">{h}</th>
                    ))}</tr>
                  </thead>
                  <tbody>
                    {users.map((u: AuthUser) => (
                      <tr key={u.id} className="border-b border-border group hover:bg-bg-3 transition-colors">
                        <td className="px-4 py-3 font-medium text-ink">
                          {u.username}
                          {u.id === currentUser?.id && <span className="ml-2 text-[11px] text-accent">(saya)</span>}
                        </td>
                        <td className="px-4 py-3 text-ink-2">{u.email ?? '—'}</td>
                        <td className="px-4 py-3">
                          <span className={`text-[11px] px-2 py-0.5 rounded-[6px] font-medium ${ROLE_CLASS[u.role] ?? 'bg-bg-3 text-ink-2'}`}>
                            {ROLE_LABEL[u.role] ?? u.role}
                          </span>
                        </td>
                        <td className="px-4 py-3">
                          {u.role === 'superadmin' ? (
                            <span className="text-[11px] text-ink-3">Semua</span>
                          ) : (
                            <div className="flex gap-1">
                              {AREA.map(a => {
                                const aktif = aksesUser(u).includes(a)
                                return (
                                  <button key={a} onClick={() => handleAkses(u, a)}
                                    title={aktif ? `Cabut akses ${LABEL_AREA[a]}` : `Beri akses ${LABEL_AREA[a]}`}
                                    className={`text-[11px] px-2 py-0.5 rounded-[6px] border transition-colors ${
                                      aktif ? 'border-accent/40 bg-accent/10 text-accent' : 'border-border text-ink-3 line-through hover:text-ink'
                                    }`}>
                                    {LABEL_AREA[a]}
                                  </button>
                                )
                              })}
                              {jumlahDibatasi(u) > 0 && (
                                <span className="text-[11px] px-2 py-0.5 rounded-[6px] bg-warning-bg text-warning"
                                  title="Izin dipersempit di beberapa fitur">{jumlahDibatasi(u)} dibatasi</span>
                              )}
                            </div>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <button onClick={() => handleToggle(u)}
                            disabled={u.id === currentUser?.id}
                            className={`text-[11px] font-medium px-2.5 py-1 rounded-[6px] transition-colors ${
                              u.is_active
                                ? 'bg-success-bg text-success hover:bg-danger-bg hover:text-danger'
                                : 'bg-danger-bg text-danger hover:bg-success-bg hover:text-success'
                            } disabled:cursor-not-allowed disabled:opacity-60`}>
                            {u.is_active ? 'Aktif' : 'Nonaktif'}
                          </button>
                        </td>
                        <td className="px-4 py-3 text-ink-3 text-xs">
                          {u.last_login ? new Date(u.last_login).toLocaleString('id-ID', { dateStyle: 'short', timeStyle: 'short' }) : '—'}
                        </td>
                        <td className="px-3 py-3">
                          <div className="flex items-center justify-end gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                            {u.role !== 'superadmin' && (
                              <button onClick={() => setTab('akses')}
                                className="text-ink-3 hover:text-accent p-1 rounded text-sm" title="Atur izin"><IkonShieldCheck size={14} strokeWidth={1.5} /></button>
                            )}
                            <button onClick={() => { setResetTarget(u); setResetPw('') }}
                              className="text-ink-3 hover:text-warning p-1 rounded text-sm" title="Reset password"><IkonKeyRound size={14} strokeWidth={1.5} /></button>
                            {u.id !== currentUser?.id && (
                              <button onClick={() => setDeleteTarget(u)}
                                className="text-ink-3 hover:text-danger p-1 rounded text-sm" title="Hapus user"><IkonTrash2 size={14} strokeWidth={1.5} /></button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>
      )}

      {tab === 'akses' && <div className="fade-up"><HakAkses users={users} /></div>}

      {tab === 'audit' && (
        <div className="space-y-4 fade-up">
          <div className="flex flex-wrap gap-2">
            {(['action', 'resource_type', 'username'] as const).map(key => (
              <input key={key} value={auditFilter[key]}
                onChange={e => { setAuditFilter(f => ({ ...f, [key]: e.target.value })); setAuditPage(1) }}
                placeholder={key === 'action' ? 'Filter aksi (LOGIN, DELETE…)' : key === 'resource_type' ? 'Tipe (sku, hpp…)' : 'Username'}
                className="px-3 py-1.5 text-sm bg-bg-3 border border-border rounded-lg text-ink focus:outline-none focus:ring-1 focus:ring-accent/30 w-52" />
            ))}
          </div>

          <div className="rounded-[10px] border border-border bg-bg-2">
            <div className="border-b border-border px-5 py-3.5">
              <span className="text-sm font-medium text-ink">Audit Trail</span>
              <p className="text-xs text-ink-3 mt-0.5">Rekam jejak semua perubahan data oleh setiap user</p>
            </div>
            <div className="overflow-x-auto">
              {auditQuery.isLoading ? (
                <p className="py-10 text-center text-sm text-ink-3">Memuat…</p>
              ) : !auditQuery.data?.items?.length ? (
                <p className="py-10 text-center text-sm text-ink-3">Belum ada log</p>
              ) : (
                <table className="kartu-hp w-full min-w-[900px] text-sm border-collapse">
                  <thead>
                    <tr>{['Waktu', 'User', 'Aksi', 'Tipe', 'Resource ID', 'IP', 'Detail'].map((h, i) => (
                      <th key={i} className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 border-b border-border">{h}</th>
                    ))}</tr>
                  </thead>
                  <tbody>
                    {auditQuery.data.items.map((log) => (
                      <tr key={log.id} className="border-b border-border hover:bg-bg-3 transition-colors">
                        <td className="px-4 py-2.5 text-xs text-ink-3 whitespace-nowrap">
                          {new Date(log.created_at).toLocaleString('id-ID', { dateStyle: 'short', timeStyle: 'short' })}
                        </td>
                        <td className="px-4 py-2.5 font-medium text-ink">{log.username_snapshot ?? '—'}</td>
                        <td className="px-4 py-2.5">
                          <span className={`text-[11px] px-2 py-0.5 rounded-[6px] font-medium ${
                            log.action.startsWith('DELETE') ? 'bg-danger-bg text-danger' :
                            log.action.startsWith('CREATE') || log.action.startsWith('UPSERT') ? 'bg-success-bg text-success' :
                            log.action === 'LOGIN' ? 'bg-accent/10 text-accent' :
                            log.action === 'LOGIN_FAILED' ? 'bg-warning-bg text-warning' :
                            'bg-bg-3 text-ink-2'
                          }`}>{log.action}</span>
                        </td>
                        <td className="px-4 py-2.5 text-ink-3 text-xs">{log.resource_type ?? '—'}</td>
                        <td className="px-4 py-2.5 text-ink-2 font-mono text-xs max-w-[180px] truncate">{log.resource_id ?? '—'}</td>
                        <td className="px-4 py-2.5 text-ink-3 text-xs">{log.ip_address ?? '—'}</td>
                        <td className="px-4 py-2.5 text-ink-3 text-xs max-w-[200px]">
                          {log.detail ? (
                            <span className="font-mono truncate block" title={JSON.stringify(log.detail)}>
                              {JSON.stringify(log.detail).slice(0, 60)}{JSON.stringify(log.detail).length > 60 ? '…' : ''}
                            </span>
                          ) : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
            <div className="flex items-center justify-between px-5 py-3 border-t border-border">
              <span className="text-xs text-ink-3">
                {auditQuery.data?.total
                  ? `Halaman ${auditPage} dari ${Math.max(1, Math.ceil(auditQuery.data.total / 50))} · ${auditQuery.data.total} log`
                  : `Halaman ${auditPage}`}
              </span>
              <div className="flex gap-2">
                <button onClick={() => setAuditPage(p => Math.max(1, p - 1))} disabled={auditPage === 1}
                  className="px-3 py-1 text-xs rounded-lg border border-border text-ink-2 hover:bg-bg-3 disabled:opacity-40">← Prev</button>
                <button
                  onClick={() => setAuditPage(p => p + 1)}
                  disabled={
                    !auditQuery.data?.items?.length
                    || auditPage >= Math.ceil((auditQuery.data?.total ?? 0) / 50)
                  }
                  className="px-3 py-1 text-xs rounded-lg border border-border text-ink-2 hover:bg-bg-3 disabled:opacity-40"
                >Next →</button>
              </div>
            </div>
          </div>
        </div>
      )}

      {resetTarget && (
        <Lapisan className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40 backdrop-blur-sm">
          <div className="bg-bg w-full max-w-sm rounded-2xl border border-border p-6 space-y-4 shadow-2xl">
            <h3 className="font-medium text-ink">Reset Password</h3>
            <p className="text-sm text-ink-2">Reset password untuk <strong>{resetTarget.username}</strong></p>
            <input type="password" value={resetPw} onChange={e => setResetPw(e.target.value)}
              placeholder="Password baru (min 6 karakter)"
              className="w-full px-3.5 py-2 text-sm bg-bg-3 border border-border-2 rounded-[10px] text-ink focus:outline-none focus:ring-2 focus:ring-accent/20 focus:border-accent transition-colors" />
            <div className="flex gap-2 pt-1">
              <button onClick={() => setResetTarget(null)} className="flex-1 py-2.5 text-sm rounded-xl border border-border text-ink-2 hover:bg-bg-3 transition-colors">Batal</button>
              <button onClick={handleReset} disabled={resetting || resetPw.length < 6}
                className="flex-1 py-2.5 text-sm rounded-xl bg-warning text-white font-medium hover:bg-warning/90 transition-colors disabled:opacity-50 flex items-center justify-center gap-2">
                {resetting && <span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />}
                Reset
              </button>
            </div>
          </div>
        </Lapisan>
      )}

      {deleteTarget && (
        <Lapisan className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40 backdrop-blur-sm">
          <div className="bg-bg w-full max-w-sm rounded-2xl border border-border p-6 space-y-4 shadow-2xl">
            <h3 className="font-medium text-ink">Hapus User?</h3>
            <p className="text-sm text-ink-2">User <strong>{deleteTarget.username}</strong> akan dihapus permanen.</p>
            <div className="flex gap-2 pt-1">
              <button onClick={() => setDeleteTarget(null)} className="flex-1 py-2.5 text-sm rounded-xl border border-border text-ink-2 hover:bg-bg-3 transition-colors">Batal</button>
              <button onClick={handleDelete} disabled={deleting}
                className="flex-1 py-2.5 text-sm rounded-xl bg-danger text-white font-medium hover:bg-danger/90 transition-colors disabled:opacity-50 flex items-center justify-center gap-2">
                {deleting && <span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />}
                Ya, Hapus
              </button>
            </div>
          </div>
        </Lapisan>
      )}
    </div>
  )
}
