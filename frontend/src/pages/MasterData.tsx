import { ChevronRight as IkonChevronRight } from 'lucide-react'
import { LABEL_MP_PENDEK } from '@/config/marketplace'
import { AlertTriangle, Calculator, Check, ChevronRight, Pencil, RefreshCw, Search, Trash2, X, Zap } from 'lucide-react'
import { kunciNama, labelProduk } from '@/utils/produk'
import React from 'react'
import { useState, useMemo, useRef, useEffect } from 'react'
import Pagination from '@/components/Pagination'
import { usePagination } from '@/hooks/usePagination'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import {
  getSKUList, getHPPList,
  upsertSKU, upsertHPP, editSKU,
  deleteSKU, deleteHPP,
  batchUpdateHPP, batchUpdateSKU,
  uploadHPP, uploadSKU,
  downloadTemplateHPP, downloadTemplateSKU,
  exportSKU, exportHPP,
  getSKUFromSales,
  getFakeAccounts, upsertFakeAccount, toggleFakeAccount, deleteFakeAccount, rescanFakeOrders,
  rehashKeys,
} from '@/api'
import { Button, Input, Card, CardHeader, CardBody, useToast } from '@/components/ui'
import { fmtRp } from '@/utils/formatters'
import { MARKETPLACES, DEFAULT_MARKETPLACE } from '@/config/marketplace'
import type { HPPRow, SKURow, FakeAccountRow } from '@/types'
import { getSyncOverview } from '@/api'
import PriceUpdateModal from '@/components/PriceUpdateModal'
import SKUAliasPanel from '@/components/SKUAliasPanel'
import { useBatasHP } from '@/hooks/useBatasHP'
import MuatLagi from '@/components/MuatLagi'
import Lapisan from '@/components/ui/Lapisan'

type Msg = { ok: boolean; text: string }
type ConfirmState =
  | { type: 'sku'; seller_sku: string }
  | { type: 'hpp'; seller_sku: string; berlaku_dari: string }
  | { type: 'fake'; id: number; pola: string }
  | null

// The API caps a page at 500 rows; master data has more than that.
async function semuaHalaman<T>(ambil: (p: { limit: number; offset: number }) => Promise<{ data: { items: T[] } }>): Promise<T[]> {
  const hasil: T[] = []
  for (let offset = 0; ; offset += 500) {
    const items = (await ambil({ limit: 500, offset })).data.items
    hasil.push(...items)
    if (items.length < 500) return hasil
  }
}

export default function MasterData() {
  const qc = useQueryClient()
  const toast = useToast()
  const [searchParams, setSearchParams] = useSearchParams()
  const initialTab = (searchParams.get('tab') as 'hpp' | 'sku' | 'alias' | 'fake' | null)
  const [formBuka, setFormBuka] = useState(false)
  const [tab, setTabState] = useState<'hpp' | 'sku' | 'alias' | 'fake'>(
    initialTab && ['hpp', 'sku', 'alias', 'fake'].includes(initialTab) ? initialTab : 'hpp'
  )
  const setTab = (next: 'hpp' | 'sku' | 'alias' | 'fake') => {
    setTabState(next)
    const sp = new URLSearchParams(searchParams)
    sp.set('tab', next)
    setSearchParams(sp, { replace: true })
  }

  const { data: skus = [], isLoading: skuLoading } = useQuery({ queryKey: ['skus'], queryFn: () => semuaHalaman(getSKUList) })
  const { data: hpps = [], isLoading: hppLoading } = useQuery({ queryKey: ['hpps'], queryFn: () => semuaHalaman(getHPPList) })
  const { data: fakes = [], isLoading: fakeLoading } = useQuery({ queryKey: ['fakes'], queryFn: () => getFakeAccounts().then(r => r.data) })

  const [hppForm, setHppForm]       = useState({ seller_sku: '', hpp: '', berlaku_dari: '', catatan: '' })
  const [hppErrors, setHppErrors]   = useState<Record<string, string>>({})
  const [hppSaving, setHppSaving]   = useState(false)
  const [hppMsg, setHppMsg]         = useState<Msg | null>(null)
  const [hppFile, setHppFile]       = useState<File | null>(null)
  const [hppUploading, setHppUploading] = useState(false)
  const [hppUploadMsg, setHppUploadMsg] = useState<Msg | null>(null)
  const [hppSearch, setHppSearch]   = useState('')
  const [hppExpanded, setHppExpanded] = useState<Set<string>>(new Set())
  const [hppEdit, setHppEdit]       = useState<{ seller_sku: string; berlaku_dari: string } | null>(null)
  const hppFormRef = useRef<HTMLDivElement>(null)

  const [skuForm, setSkuForm]       = useState({ seller_sku: '', nama_produk: '', kategori: '', marketplace: '' })
  const [skuErrors, setSkuErrors]   = useState<Record<string, string>>({})
  const [skuSaving, setSkuSaving]   = useState(false)
  const [skuMsg, setSkuMsg]         = useState<Msg | null>(null)
  const [skuFile, setSkuFile]       = useState<File | null>(null)
  const [skuUploading, setSkuUploading] = useState(false)
  const [skuUploadMsg, setSkuUploadMsg] = useState<Msg | null>(null)
  const [skuSearch, setSkuSearch]   = useState('')
  const [skuExpanded, setSkuExpanded] = useState<Set<string>>(new Set())
  const [tampilStatus, setTampilStatus] = useState<'aktif' | 'nonaktif'>('aktif')
  const [editingSku, setEditingSku] = useState<SKURow | null>(null)

  const [hppSel, setHppSel] = useState<Set<string>>(new Set())
  const [skuSel, setSkuSel] = useState<Set<string>>(new Set())
  const [priceModalOpen, setPriceModalOpen] = useState(false)

  const { data: syncOverview } = useQuery({
    queryKey: ['sync-overview-md'],
    queryFn:  () => getSyncOverview().then(r => r.data),
    staleTime: 5 * 60 * 1000,
  })
  const tiktokShopId = syncOverview?.shops.find(s => s.marketplace === 'tiktok')?.shop_id ?? null
  const [hppBatchOpen, setHppBatchOpen] = useState(false)
  const [skuBatchOpen, setSkuBatchOpen] = useState(false)
  const [batchSaving, setBatchSaving] = useState(false)
  const hppKey = (h: HPPRow) => `${h.seller_sku}__${h.berlaku_dari}`
  const toggleInSet = (
    setFn: React.Dispatch<React.SetStateAction<Set<string>>>, keys: string[], on?: boolean,
  ) => setFn(prev => {
    const n = new Set(prev)
    const turnOn = on ?? !keys.every(k => n.has(k))
    keys.forEach(k => (turnOn ? n.add(k) : n.delete(k)))
    return n
  })

  const [fakeForm, setFakeForm]     = useState({ pola_username: '', keterangan: '', marketplace: DEFAULT_MARKETPLACE })
  const [fakeSaving, setFakeSaving] = useState(false)
  const [fakeMsg, setFakeMsg]       = useState<Msg | null>(null)
  const [rescanResult, setRescanResult] = useState<{ marked: number; patterns: number } | null>(null)
  const [rescanning, setRescanning]     = useState(false)

  const [rehashing, setRehashing]   = useState(false)
  const [rehashMsg, setRehashMsg]   = useState<Msg | null>(null)

  const [fakeSearch, setFakeSearch]   = useState('')

  const [confirm, setConfirm]   = useState<ConfirmState>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteMsg, setDeleteMsg] = useState<Msg | null>(null)

  const skuSemua = useMemo(() => {
    const q = skuSearch.toLowerCase().trim()
    const filtered = q ? skus.filter((s: SKURow) =>
      s.seller_sku.toLowerCase().includes(q) || s.nama_produk.toLowerCase().includes(q) ||
      (s.kategori ?? '').toLowerCase().includes(q)) : skus
    const map = new Map<string, SKURow[]>()
    for (const s of filtered) {
      const key = kunciNama(s.seller_sku, s.nama_produk)
      if (!map.has(key)) map.set(key, [])
      map.get(key)!.push(s)
    }
    return Array.from(map.entries())
      .map(([name, rows]) => ({ name, aktif: rows.some(r => r.status_aktif), label: labelProduk(rows.map(r => r.nama_produk)), full: rows.map(r => r.nama_produk).filter((v, i, a) => v && a.indexOf(v) === i).join('\n'), rows: rows.sort((a, b) => a.seller_sku.localeCompare(b.seller_sku)), kategori: rows[0]?.kategori ?? null }))
      .sort((a, b) => a.label.localeCompare(b.label))
  }, [skus, skuSearch])
  const skuAktif = useMemo(() => new Map(skus.map((s: SKURow) => [s.seller_sku, s.status_aktif])), [skus])

  const hppSemua = useMemo(() => {
    const q = hppSearch.toLowerCase().trim()
    const filtered = q ? hpps.filter((h: HPPRow) =>
      h.seller_sku.toLowerCase().includes(q) || (h.nama_produk ?? '').toLowerCase().includes(q) || (h.catatan ?? '').toLowerCase().includes(q)) : hpps
    const map = new Map<string, HPPRow[]>()
    for (const h of filtered) {
      const key = kunciNama(h.seller_sku, h.nama_produk)
      if (!map.has(key)) map.set(key, [])
      map.get(key)!.push(h)
    }
    return Array.from(map.entries())
      .map(([name, rows]) => ({ name, aktif: rows.some(r => skuAktif.get(r.seller_sku) ?? true), label: labelProduk(rows.map(r => r.nama_produk)), full: rows.map(r => r.nama_produk).filter((v, i, a) => v && a.indexOf(v) === i).join('\n'), rows: rows.sort((a, b) => a.seller_sku.localeCompare(b.seller_sku) || b.berlaku_dari.localeCompare(a.berlaku_dari)) }))
      .sort((a, b) => a.label.localeCompare(b.label))
  }, [hpps, hppSearch, skuAktif])
  const hppGroups = useMemo(() => hppSemua.filter(g => g.aktif === (tampilStatus === 'aktif')), [hppSemua, tampilStatus])
  const skuGroups = useMemo(() => skuSemua.filter(g => g.aktif === (tampilStatus === 'aktif')), [skuSemua, tampilStatus])

  const lihatHpp = useBatasHP(hppGroups, 15, hppSearch)
  const lihatSkuG = useBatasHP(skuGroups, 15, skuSearch)
  const hppTotalFiltered = hppGroups.reduce((n, g) => n + g.rows.length, 0)
  const skuTotalFiltered = skuGroups.reduce((n, g) => n + g.rows.length, 0)

  const hppAllKeys    = hppGroups.flatMap(g => g.rows.map(hppKey))
  const skuAllKeys    = skuGroups.flatMap(g => g.rows.map(r => r.seller_sku))
  const hppAllChecked = hppAllKeys.length > 0 && hppAllKeys.every(k => hppSel.has(k))
  const skuAllChecked = skuAllKeys.length > 0 && skuAllKeys.every(k => skuSel.has(k))

  const toggleExpanded = (setFn: React.Dispatch<React.SetStateAction<Set<string>>>, name: string) => {
    setFn(prev => { const next = new Set(prev); next.has(name) ? next.delete(name) : next.add(name); return next })
  }

  const filteredFakes = useMemo(() => {
    const q = fakeSearch.toLowerCase().trim()
    if (!q) return fakes
    return fakes.filter((f: FakeAccountRow) =>
      f.pola_username.toLowerCase().includes(q) ||
      (f.keterangan ?? '').toLowerCase().includes(q) ||
      f.marketplace.toLowerCase().includes(q),
    )
  }, [fakes, fakeSearch])

  const fakePagination = usePagination(filteredFakes)

  const cancelHppEdit = () => {
    setHppEdit(null)
    setHppForm({ seller_sku: '', hpp: '', berlaku_dari: '', catatan: '' })
    setHppMsg(null)
    setHppErrors({})
  }

  const startHppEdit = (h: HPPRow) => {
    setHppEdit({ seller_sku: h.seller_sku, berlaku_dari: h.berlaku_dari })
    setHppForm({ seller_sku: h.seller_sku, hpp: String(h.hpp), berlaku_dari: h.berlaku_dari, catatan: h.catatan ?? '' })
    setHppMsg(null)
    setHppErrors({})
    setTimeout(() => hppFormRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50)
  }

  const saveHPP = async () => {
    const errs: Record<string, string> = {}
    if (!hppForm.seller_sku.trim()) errs.seller_sku = 'Seller SKU wajib diisi'
    const hppVal = parseFloat(hppForm.hpp)
    if (!hppForm.hpp || isNaN(hppVal) || hppVal <= 0) errs.hpp = 'HPP harus lebih dari 0'
    if (!hppForm.berlaku_dari) errs.berlaku_dari = 'Tanggal berlaku wajib diisi'
    if (Object.keys(errs).length) { setHppErrors(errs); return }
    setHppErrors({})
    setHppSaving(true); setHppMsg(null)
    try {
      // Edit mode dengan tanggal berubah: insert dulu baris baru lewat upsert,
      // baru hapus baris lama. Urutan ini mencegah data loss kalau upsert gagal
      // (delete dulu kemudian upsert gagal = baris lama hilang permanen).
      await upsertHPP({ ...hppForm, hpp: hppVal })
      if (hppEdit && hppEdit.berlaku_dari !== hppForm.berlaku_dari) {
        try {
          await deleteHPP(hppEdit.seller_sku, hppEdit.berlaku_dari)
        } catch (delErr) {
          // Upsert sukses tapi delete baris lama gagal — bukan data loss,
          // hanya duplikat. Toast info supaya user tahu untuk cleanup manual.
          toast.warning(
            `HPP baru tersimpan, tapi baris lama (${hppEdit.berlaku_dari}) gagal dihapus. Silakan hapus manual.`,
          )
          throw delErr
        }
      }
      const isEdit = !!hppEdit
      setHppMsg({ ok: true, text: isEdit ? 'HPP berhasil diperbarui' : 'HPP disimpan' })
      toast.success(isEdit ? `HPP ${hppForm.seller_sku} berhasil diperbarui` : `HPP ${hppForm.seller_sku} berhasil disimpan`)
      setHppForm({ seller_sku: '', hpp: '', berlaku_dari: '', catatan: '' })
      setHppEdit(null)
      qc.invalidateQueries({ queryKey: ['hpps'] })
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Gagal menyimpan HPP'
      setHppMsg({ ok: false, text: msg })
      toast.error(msg)
    } finally { setHppSaving(false) }
  }

  const saveSKU = async () => {
    const errs: Record<string, string> = {}
    if (!skuForm.seller_sku.trim()) errs.seller_sku = 'Seller SKU wajib diisi'
    if (!skuForm.nama_produk.trim()) errs.nama_produk = 'Nama produk wajib diisi'
    if (Object.keys(errs).length) { setSkuErrors(errs); return }
    setSkuErrors({})
    setSkuSaving(true); setSkuMsg(null)
    try {
      await upsertSKU(skuForm)
      setSkuMsg({ ok: true, text: 'SKU disimpan' })
      toast.success(`SKU ${skuForm.seller_sku} berhasil disimpan`)
      setSkuForm({ seller_sku: '', nama_produk: '', kategori: '', marketplace: '' })
      qc.invalidateQueries({ queryKey: ['skus'] })
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Gagal menyimpan SKU'
      setSkuMsg({ ok: false, text: msg })
      toast.error(msg)
    } finally { setSkuSaving(false) }
  }

  const submitHppBatch = async (set: { berlaku_dari?: string; hpp?: number; catatan?: string | null }) => {
    const items = hpps
      .filter((h: HPPRow) => hppSel.has(hppKey(h)))
      .map((h: HPPRow) => ({ seller_sku: h.seller_sku, berlaku_dari: h.berlaku_dari }))
    if (!items.length) return
    setBatchSaving(true)
    try {
      const { data } = await batchUpdateHPP(items, set)
      const summary = `${data.updated} HPP diperbarui${data.errors.length ? `, ${data.errors.length} dilewati` : ''}`
      if (data.updated === 0 && data.errors.length > 0) {
        toast.warning(summary)
      } else {
        toast.success(summary)
      }
      if (data.errors.length) toast.error(data.errors.slice(0, 3).join(' · '))
      setHppSel(new Set()); setHppBatchOpen(false)
      qc.invalidateQueries({ queryKey: ['hpps'] })
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : 'Gagal update massal HPP')
    } finally { setBatchSaving(false) }
  }

  const submitSkuBatch = async (set: { kategori?: string | null; marketplace?: string | null; status_aktif?: boolean }) => {
    const seller_skus = skus.filter((s: SKURow) => skuSel.has(s.seller_sku)).map((s: SKURow) => s.seller_sku)
    if (!seller_skus.length) return
    setBatchSaving(true)
    try {
      const { data } = await batchUpdateSKU(seller_skus, set)
      toast.success(`${data.updated} SKU diperbarui`)
      setSkuSel(new Set()); setSkuBatchOpen(false)
      qc.invalidateQueries({ queryKey: ['skus'] })
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : 'Gagal update massal SKU')
    } finally { setBatchSaving(false) }
  }

  const saveFake = async () => {
    if (!fakeForm.pola_username.trim()) return
    setFakeSaving(true); setFakeMsg(null); setRescanResult(null)
    try {
      const res = await upsertFakeAccount(fakeForm)
      const rescan = res.data?.rescan
      const marked = rescan?.marked ?? 0
      setFakeMsg({ ok: true, text: `Akun fake disimpan, ${marked} order ditandai ulang` })
      setRescanResult({ marked, patterns: rescan?.patterns_applied ?? 0 })
      setFakeForm({ pola_username: '', keterangan: '', marketplace: DEFAULT_MARKETPLACE })
      qc.invalidateQueries({ queryKey: ['fakes'] })
      qc.invalidateQueries({ queryKey: ['fake-orders-list'] })
      qc.invalidateQueries({ queryKey: ['fake-order-summary'] })
    } catch (e: unknown) {
      setFakeMsg({ ok: false, text: e instanceof Error ? e.message : 'Gagal' })
    } finally { setFakeSaving(false) }
  }

  const handleManualRescan = async () => {
    setRescanning(true); setRescanResult(null); setFakeMsg(null)
    try {
      const res = await rescanFakeOrders()
      const { orders_marked_fake, patterns_applied } = res.data
      setRescanResult({ marked: orders_marked_fake, patterns: patterns_applied })
      setFakeMsg({ ok: true, text: `Rescan selesai, ${orders_marked_fake} order ditandai dari ${patterns_applied} pola aktif` })
      qc.invalidateQueries({ queryKey: ['fakes'] })
      qc.invalidateQueries({ queryKey: ['fake-orders-list'] })
      qc.invalidateQueries({ queryKey: ['fake-order-summary'] })
    } catch (e: unknown) {
      const axiosErr = e as { response?: { data?: { detail?: unknown } }; message?: string }
      const backendDetail = axiosErr?.response?.data?.detail
      const detailStr = backendDetail
        ? Array.isArray(backendDetail) ? backendDetail.join('; ') : String(backendDetail)
        : null
      const msg = detailStr || axiosErr?.message || 'Rescan gagal'
      setFakeMsg({ ok: false, text: msg })
    } finally { setRescanning(false) }
  }

  const handleRehashKeys = async () => {
    setRehashing(true); setRehashMsg(null)
    try {
      const res = await rehashKeys()
      const { scanned, updated, message } = res.data
      setRehashMsg({
        ok: true,
        text: message
          ? message
          : `Selesai, ${updated}/${scanned} baris di-hash ulang. COD risk feature siap correlate buyer/alamat lintas sumber data.`,
      })
      qc.invalidateQueries({ queryKey: ['cod-risk'] })
    } catch (e: unknown) {
      setRehashMsg({
        ok: false,
        text: e instanceof Error ? e.message : 'Rehash gagal',
      })
    } finally { setRehashing(false) }
  }

  const handleHPPUpload = async () => {
    if (!hppFile) return
    setHppUploading(true); setHppUploadMsg(null)
    try {
      const res = await uploadHPP(hppFile)
      const d = res.data as { inserted: number; errors: string[] }
      setHppUploadMsg({ ok: true, text: `${d.inserted} baris berhasil${d.errors.length ? `, ${d.errors.length} error` : ''}` })
      setHppFile(null); qc.invalidateQueries({ queryKey: ['hpps'] })
    } catch (e: unknown) {
      setHppUploadMsg({ ok: false, text: e instanceof Error ? e.message : 'Gagal' })
    } finally { setHppUploading(false) }
  }

  const handleSKUUpload = async () => {
    if (!skuFile) return
    setSkuUploading(true); setSkuUploadMsg(null)
    try {
      const res = await uploadSKU(skuFile)
      const d = res.data as { inserted: number; errors: string[] }
      setSkuUploadMsg({ ok: true, text: `${d.inserted} SKU berhasil${d.errors.length ? `, ${d.errors.length} error` : ''}` })
      setSkuFile(null); qc.invalidateQueries({ queryKey: ['skus'] })
    } catch (e: unknown) {
      setSkuUploadMsg({ ok: false, text: e instanceof Error ? e.message : 'Gagal' })
    } finally { setSkuUploading(false) }
  }

  const handleToggleFake = async (id: number) => {
    try {
      const res = await toggleFakeAccount(id)
      const rescan = res.data?.rescan
      qc.invalidateQueries({ queryKey: ['fakes'] })
      qc.invalidateQueries({ queryKey: ['fake-orders-list'] })
      qc.invalidateQueries({ queryKey: ['fake-order-summary'] })
      if (rescan) {
        setRescanResult({ marked: rescan.marked, patterns: rescan.patterns_applied })
        setFakeMsg({ ok: true, text: `Status diubah, ${rescan.marked} order ditandai ulang` })
      }
    } catch {
      toast.error('Gagal mengubah status akun fake')
    }
  }

  const confirmDelete = (state: ConfirmState) => { setConfirm(state); setDeleteMsg(null) }

  const handleDelete = async () => {
    if (!confirm) return
    setDeleting(true); setDeleteMsg(null)
    try {
      if (confirm.type === 'sku') { await deleteSKU(confirm.seller_sku); qc.invalidateQueries({ queryKey: ['skus'] }) }
      else if (confirm.type === 'hpp') { await deleteHPP(confirm.seller_sku, confirm.berlaku_dari); qc.invalidateQueries({ queryKey: ['hpps'] }) }
      else if (confirm.type === 'fake') {
        await deleteFakeAccount(confirm.id)
        qc.invalidateQueries({ queryKey: ['fakes'] })
        qc.invalidateQueries({ queryKey: ['fake-orders-list'] })
        qc.invalidateQueries({ queryKey: ['fake-order-summary'] })
      }
      toast.success('Data berhasil dihapus')
      setConfirm(null)
    } catch (e: unknown) {
      const axiosErr = e as { response?: { data?: { detail?: { message?: string } | string } } }
      const detail   = axiosErr?.response?.data?.detail
      const errText  = typeof detail === 'object' ? detail?.message : typeof detail === 'string' ? detail : (e instanceof Error ? e.message : 'Gagal menghapus')
      setDeleteMsg({ ok: false, text: errText ?? 'Gagal menghapus' })
      toast.error(errText ?? 'Gagal menghapus data')
    } finally { setDeleting(false) }
  }

  const tabs: ['hpp' | 'sku' | 'alias' | 'fake', string][] = [
    ['hpp', 'Master HPP'],
    ['sku', 'Master SKU'],
    ['alias', 'Mapping SKU'],
    ['fake', 'Fake Orders'],
  ]

  return (
    <div className="w-full px-4 py-4 sm:px-6 sm:py-6 lg:px-8 space-y-4 sm:space-y-5">
      <div className="fade-up">
        <h1 className="font-display text-3xl text-ink">Master Data</h1>
      </div>

      <div className="tabbar border-b border-border fade-up-1">
        {tabs.map(([key, label]) => (
          <button key={key} onClick={() => setTab(key)}
            className={`px-4 py-2.5 text-sm transition-colors -mb-px border-b-2 ${
              tab === key ? 'text-accent border-accent font-medium' : 'text-ink-2 border-transparent hover:text-ink'
            }`}>
            {label}
          </button>
        ))}
      </div>

      {tab === 'hpp' && (
        <div className="space-y-4 fade-up">
          <button onClick={() => setFormBuka(x => !x)} aria-expanded={formBuka || !!hppEdit}
            className="flex w-full items-center justify-between rounded-[12px] border border-border bg-bg-2 px-4 py-2.5 text-sm text-ink-2 md:hidden">
            <span>＋ Tambah / impor HPP</span>
            <IkonChevronRight size={14} strokeWidth={1.5} className={`text-ink-3 transition-transform ${formBuka || hppEdit ? '-rotate-90' : 'rotate-90'}`} />
          </button>
          <div className={`${formBuka || hppEdit ? 'grid' : 'hidden'} md:grid grid-cols-1 xl:grid-cols-2 gap-4`}>
            <div ref={hppFormRef}>
            <Card className={hppEdit ? 'ring-2 ring-accent/40' : ''}>
              <CardHeader>
                <div className="flex items-center justify-between w-full">
                  <div>
                    <span className="text-sm font-medium text-ink">
                      {hppEdit ? 'Edit HPP' : 'Tambah / Update HPP'}
                    </span>
                    {hppEdit && (
                      <p className="text-[11px] text-ink-3 mt-0.5 font-mono">
                        {hppEdit.seller_sku} · berlaku dari {hppEdit.berlaku_dari}
                      </p>
                    )}
                  </div>
                  {hppEdit && (
                    <span className="text-[11px] px-2 py-0.5 rounded-[6px] bg-accent/10 text-accent font-medium">Mode Edit</span>
                  )}
                </div>
              </CardHeader>
              <CardBody className="space-y-3.5">
                <div>
                  <Input
                    label="Seller SKU *"
                    placeholder="Ketik / pilih SKU, cth: Ixora-Brown-All Size"
                    list="hpp-sku-options"
                    value={hppForm.seller_sku}
                    readOnly={!!hppEdit}
                    onChange={e => { if (!hppEdit) { setHppForm(f => ({ ...f, seller_sku: e.target.value })); setHppErrors(p => ({ ...p, seller_sku: '' })) } }}
                    className={`${hppErrors.seller_sku ? 'border-danger ring-1 ring-danger' : ''} ${hppEdit ? 'opacity-60 cursor-not-allowed' : ''}`}
                  />
                  <datalist id="hpp-sku-options">
                    {skus.map((s: SKURow) => (
                      <option key={s.seller_sku} value={s.seller_sku}>{s.nama_produk}</option>
                    ))}
                  </datalist>
                  {hppErrors.seller_sku && <p className="text-xs text-danger mt-1">{hppErrors.seller_sku}</p>}
                  {hppForm.seller_sku && !hppEdit && (() => {
                    const m = skus.find((s: SKURow) => s.seller_sku === hppForm.seller_sku)
                    return m
                      ? <p className="text-[11px] text-accent mt-1">Produk: <strong>{m.nama_produk}</strong>{m.kategori ? ` · ${m.kategori}` : ''}</p>
                      : <p className="text-[11px] text-warning mt-1">SKU belum terdaftar di Master SKU, daftarkan dulu di tab SKU agar HPP tersimpan</p>
                  })()}
                  {hppEdit && <p className="text-[11px] text-ink-3 mt-1">SKU tidak dapat diubah saat edit. Hapus dan buat ulang jika perlu.</p>}
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <Input label="HPP per unit (Rp) *" type="number" placeholder="85000" value={hppForm.hpp}
                      onChange={e => { setHppForm(f => ({ ...f, hpp: e.target.value })); setHppErrors(p => ({ ...p, hpp: '' })) }}
                      className={hppErrors.hpp ? 'border-danger ring-1 ring-danger' : ''} />
                    {hppErrors.hpp && <p className="text-xs text-danger mt-1">{hppErrors.hpp}</p>}
                  </div>
                  <div>
                    <Input label="Berlaku dari *" type="date" value={hppForm.berlaku_dari}
                      onChange={e => { setHppForm(f => ({ ...f, berlaku_dari: e.target.value })); setHppErrors(p => ({ ...p, berlaku_dari: '' })) }}
                      className={hppErrors.berlaku_dari ? 'border-danger ring-1 ring-danger' : ''} />
                    {hppErrors.berlaku_dari && <p className="text-xs text-danger mt-1">{hppErrors.berlaku_dari}</p>}
                  </div>
                </div>
                <Input label="Catatan" placeholder="opsional" value={hppForm.catatan} onChange={e => setHppForm(f => ({ ...f, catatan: e.target.value }))} />
                <div className="flex gap-2">
                  <Button size="lg" loading={hppSaving} onClick={saveHPP} className="flex-1">
                    {hppEdit ? 'Simpan Perubahan' : 'Simpan'}
                  </Button>
                  {hppEdit && (
                    <Button size="lg" variant="outline" onClick={cancelHppEdit} disabled={hppSaving} className="flex-1">
                      Batal
                    </Button>
                  )}
                </div>
                {hppMsg && <FeedbackMsg msg={hppMsg} />}
              </CardBody>
            </Card>
            </div>
            <Card>
              <CardHeader><span className="text-sm font-medium text-ink">Upload Template HPP</span></CardHeader>
              <CardBody className="space-y-4">
                <div className="flex gap-2">
                  <Button variant="outline" size="lg" onClick={downloadTemplateHPP}>↓ Template xlsx</Button>
                  <Button variant="outline" size="lg" onClick={exportHPP}>↓ Export Data HPP</Button>
                </div>
                <div className="border-t border-border pt-4 space-y-2.5">
                  <label className="text-[11px] font-medium text-ink-3 block">Upload file yang sudah diisi</label>
                  <FileUploadArea file={hppFile} onFile={setHppFile} />
                  <Button size="lg" loading={hppUploading} disabled={!hppFile} onClick={handleHPPUpload}>Import HPP</Button>
                  {hppUploadMsg && <FeedbackMsg msg={hppUploadMsg} />}
                </div>
              </CardBody>
            </Card>
          </div>

          <Card>
            <CardHeader>
              <div className="flex flex-col sm:flex-row sm:items-center gap-3 w-full">
                <span className="text-sm font-medium text-ink shrink-0">Daftar HPP <span className="text-ink-3 font-normal">({hppTotalFiltered} entri · {hppGroups.length} produk)</span></span>
                <div className="sm:ml-auto flex flex-wrap items-center gap-2">
<StatusToggle nilai={tampilStatus} onChange={v => { setTampilStatus(v); setHppExpanded(new Set()) }} jumlah={[hppSemua.filter(g => g.aktif).length, hppSemua.filter(g => !g.aktif).length]} />
                  {!hppLoading && hppGroups.length > 0 && <>
                    <ToggleAllBtn onClick={() => setHppExpanded(new Set(hppGroups.map(g => g.name)))} label="Buka semua" />
                    <ToggleAllBtn onClick={() => setHppExpanded(new Set())} label="Tutup semua" />
                  </>}
                  <button
                    onClick={() => { setHppSearch(hppSearch === 'Perkiraan' ? '' : 'Perkiraan'); setHppExpanded(new Set()) }}
                    className={`rounded-[6px] border px-3 py-1 text-xs ${hppSearch === 'Perkiraan' ? 'border-warning/40 bg-warning-bg text-warning' : 'border-border text-ink-3 hover:text-ink'}`}
                    title="Tampilkan hanya HPP perkiraan (belum ada HPP asli)"
                  >
                    Hanya perkiraan
                  </button>
                  <div className="w-full sm:w-60"><SearchInput placeholder="Cari" value={hppSearch} onChange={v => { setHppSearch(v); setHppExpanded(new Set()) }} /></div>
                </div>
              </div>
            </CardHeader>
            {hppSel.size > 0 && (
              <div className="flex items-center gap-3 px-4 py-2.5 bg-accent/5 border-b border-accent/20">
                <span className="text-xs font-medium text-ink">{hppSel.size} baris dipilih</span>
                <button onClick={() => setHppBatchOpen(true)} className="text-xs font-medium text-white bg-accent px-3 py-1.5 rounded-[8px] hover:opacity-90 transition-opacity">Ubah massal</button>
                <button onClick={() => setHppSel(new Set())} className="text-xs text-ink-3 hover:text-ink">Batalkan</button>
              </div>
            )}
            <div className="overflow-x-auto">
              {hppLoading ? <table className="w-full text-sm"><tbody><SkeletonRows cols={5} rows={5} /></tbody></table>
              : hppGroups.length === 0 ? <p className="py-10 text-center text-sm text-ink-3">{hppSearch ? `Tidak ada hasil untuk "${hppSearch}"` : 'Belum ada data HPP'}</p>
              : (
                <table className="w-full min-w-[700px] text-sm border-collapse">
                  <thead><tr>
                    <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 border-b border-border">
                      <div className="flex items-center gap-2.5">
                        <input
                          type="checkbox"
                          className="accent-accent w-3.5 h-3.5"
                          checked={hppAllChecked}
                          onChange={() => toggleInSet(setHppSel, hppAllKeys)}
                          title="Pilih / lepas semua yang terlihat"
                        />
                        <span>Seller SKU</span>
                      </div>
                    </th>
                    <th className="px-4 py-2.5 text-right text-[11px] font-medium text-ink-3 border-b border-border">HPP per unit</th>
                    <th className="px-4 py-2.5 text-center text-[11px] font-medium text-ink-3 border-b border-border">Berlaku dari</th>
                    <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 border-b border-border">Catatan</th>
                    <th className="w-12 px-4 py-2.5 border-b border-border"></th>
                  </tr></thead>
                  <tbody>
                    {lihatHpp.tampil.map(group => {
                      const isOpen = hppExpanded.has(group.name)
                      const hppValues = group.rows.map(r => r.hpp).filter(Boolean)
                      const hppMin = hppValues.length ? Math.min(...hppValues) : null
                      const hppMax = hppValues.length ? Math.max(...hppValues) : null
                      const hppSummary = hppMin === null ? null
                        : hppMin === hppMax ? fmtRp(hppMin)
                        : `${fmtRp(hppMin)} – ${fmtRp(hppMax)}`

                      return (
                        <React.Fragment key={`g-${group.name}`}>
                          <tr
                            onClick={() => toggleExpanded(setHppExpanded, group.name)}
                            className="bg-bg-2 cursor-pointer hover:bg-bg-3 transition-colors select-none"
                          >
                            <td className="px-4 py-2.5 border-b border-border">
                              <div className="flex items-center gap-2">
                                <input
                                  type="checkbox"
                                  className="accent-accent w-3.5 h-3.5 shrink-0"
                                  onClick={e => e.stopPropagation()}
                                  checked={group.rows.length > 0 && group.rows.every(r => hppSel.has(hppKey(r)))}
                                  onChange={() => toggleInSet(setHppSel, group.rows.map(hppKey))}
                                  title="Pilih semua varian"
                                />
                                <ChevronRight size={14} strokeWidth={1.5} className={`text-ink-3 transition-transform duration-150 ${isOpen ? 'rotate-90' : ''}`} />
                                <span className="font-medium text-sm text-ink" title={group.full}>{group.label}</span>
                                <span className="text-[11px] text-ink-3">{group.rows.length} varian</span>
                              </div>
                            </td>
                            <td className="px-4 py-2.5 border-b border-border text-right">
                              {!isOpen && hppSummary && (
                                <span className="text-sm font-medium text-accent">{hppSummary}</span>
                              )}
                            </td>
                            <td colSpan={3} className="border-b border-border" />
                          </tr>

                          {isOpen &&
                            group.rows.map((h: HPPRow, i: number) => (
                              <tr
                                key={`${group.name}-${h.seller_sku}-${h.berlaku_dari}-${i}`}
                                className={`border-b border-border group ${i % 2 ? 'bg-bg/50' : ''}`}
                              >
                                <td className="px-4 py-3 pl-9 font-medium text-ink">
                                  <div className="flex items-center gap-2.5">
                                    <input
                                      type="checkbox"
                                      className="accent-accent w-3.5 h-3.5 shrink-0"
                                      checked={hppSel.has(hppKey(h))}
                                      onChange={() => toggleInSet(setHppSel, [hppKey(h)])}
                                    />
                                    <HighlightText text={h.seller_sku} query={hppSearch} />
                                  </div>
                                </td>
                                <td className="px-4 py-3 text-accent font-medium text-right whitespace-nowrap">
                                  {fmtRp(h.hpp)}
                                  {(h.catatan ?? '').startsWith('Perkiraan') && (
                                    <span className="ml-2 rounded-[6px] bg-warning-bg px-1.5 py-0.5 text-[11px] font-normal text-warning">perkiraan</span>
                                  )}
                                </td>
                                <td className="px-4 py-3 text-ink-2 text-center whitespace-nowrap">
                                  {h.berlaku_dari}
                                </td>
                                <td className="px-4 py-3 text-ink-3">
                                  {h.catatan ? <HighlightText text={h.catatan} query={hppSearch} /> : '—'}
                                </td>
                                <td className="px-3 py-3 text-center">
                                  <div className="flex items-center justify-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                                    <button
                                      onClick={() => startHppEdit(h)}
                                      className="text-ink-3 hover:text-accent p-1 rounded"
                                      title="Edit HPP"
                                    ><Pencil size={14} strokeWidth={1.5} /></button>
                                    <button
                                      onClick={() =>
                                        confirmDelete({
                                          type: 'hpp',
                                          seller_sku: h.seller_sku,
                                          berlaku_dari: h.berlaku_dari,
                                        })
                                      }
                                      className="text-ink-3 hover:text-danger p-1 rounded"
                                      title="Hapus HPP"
                                    ><Trash2 size={14} strokeWidth={1.5} /></button>
                                  </div>
                                </td>
                              </tr>
                            ))}
                        </React.Fragment>
                      )
                    })}
                  </tbody>
                </table>
              )}
            </div>
          <div className="p-3 md:hidden"><MuatLagi sisa={lihatHpp.sisa} onClick={lihatHpp.lagi} /></div>
          </Card>
        </div>
      )}

      {tab === 'sku' && (
        <div className="space-y-4 fade-up">
          <button onClick={() => setFormBuka(x => !x)} aria-expanded={formBuka}
            className="flex w-full items-center justify-between rounded-[12px] border border-border bg-bg-2 px-4 py-2.5 text-sm text-ink-2 md:hidden">
            <span>＋ Tambah / impor SKU</span>
            <IkonChevronRight size={14} strokeWidth={1.5} className={`text-ink-3 transition-transform ${formBuka ? '-rotate-90' : 'rotate-90'}`} />
          </button>
          <div className={`${formBuka ? 'grid' : 'hidden'} md:grid grid-cols-1 xl:grid-cols-2 gap-4`}>
            <Card>
              <CardHeader><span className="text-sm font-medium text-ink">Tambah / Update SKU</span></CardHeader>
              <CardBody className="space-y-3.5">
                <div>
                  <Input label="Seller SKU *" placeholder="Ixora-Brown-All Size" value={skuForm.seller_sku}
                    onChange={e => { setSkuForm(f => ({ ...f, seller_sku: e.target.value })); setSkuErrors(p => ({ ...p, seller_sku: '' })) }}
                    className={skuErrors.seller_sku ? 'border-danger ring-1 ring-danger' : ''} />
                  {skuErrors.seller_sku && <p className="text-xs text-danger mt-1">{skuErrors.seller_sku}</p>}
                </div>
                <div>
                  <Input label="Nama Produk *" placeholder="Pilih produk yg ada / ketik baru, cth: Ixora" value={skuForm.nama_produk}
                    list="sku-produk-options"
                    onChange={e => { setSkuForm(f => ({ ...f, nama_produk: e.target.value })); setSkuErrors(p => ({ ...p, nama_produk: '' })) }}
                    className={skuErrors.nama_produk ? 'border-danger ring-1 ring-danger' : ''} />
                  <datalist id="sku-produk-options">
                    {Array.from(new Set(skus.map((s: SKURow) => s.nama_produk).filter(Boolean))).sort().map((nm) => (
                      <option key={nm as string} value={nm as string} />
                    ))}
                  </datalist>
                  {skuErrors.nama_produk && <p className="text-xs text-danger mt-1">{skuErrors.nama_produk}</p>}
                  <p className="text-[11px] text-ink-3 mt-1">Pilih nama produk yg sudah ada agar varian terkumpul (hindari duplikat spt "Gardenia" vs "GARDENIA")</p>
                </div>
                <Input label="Kategori" placeholder="Kardigan, Rok, dll" value={skuForm.kategori} onChange={e => setSkuForm(f => ({ ...f, kategori: e.target.value }))} />
                <Button size="lg" loading={skuSaving} onClick={saveSKU}>Simpan</Button>
                {skuMsg && <FeedbackMsg msg={skuMsg} />}
              </CardBody>
            </Card>
            <Card>
              <CardHeader><span className="text-sm font-medium text-ink">Import SKU Massal</span></CardHeader>
              <CardBody className="space-y-4">
                <p className="text-xs text-ink-3 leading-relaxed">Download template, isi kolom <strong>seller_sku</strong>, <strong>nama_produk</strong>, dan <strong>kategori</strong> (opsional).</p>
                <div className="flex gap-2">
                  <Button variant="outline" size="lg" onClick={downloadTemplateSKU}>↓ Template SKU xlsx</Button>
                  <Button variant="outline" size="lg" onClick={exportSKU}>↓ Export Data SKU</Button>
                </div>
                <div className="border-t border-border pt-4 space-y-2.5">
                  <label className="text-[11px] font-medium text-ink-3 block">Upload file yang sudah diisi</label>
                  <FileUploadArea file={skuFile} onFile={setSkuFile} />
                  <Button size="lg" loading={skuUploading} disabled={!skuFile} onClick={handleSKUUpload}>Import SKU</Button>
                  {skuUploadMsg && <FeedbackMsg msg={skuUploadMsg} />}
                </div>
              </CardBody>
            </Card>
          </div>

          <Card>
            <CardHeader>
              <div className="flex flex-col sm:flex-row sm:items-center gap-3 w-full">
                <span className="text-sm font-medium text-ink shrink-0">Daftar SKU <span className="text-ink-3 font-normal">({skuTotalFiltered} · {skuGroups.length} produk)</span></span>
                <div className="sm:ml-auto flex flex-wrap items-center gap-2">
<StatusToggle nilai={tampilStatus} onChange={v => { setTampilStatus(v); setSkuExpanded(new Set()) }} jumlah={[skuSemua.filter(g => g.aktif).length, skuSemua.filter(g => !g.aktif).length]} />
                  {!skuLoading && skuGroups.length > 0 && <>
                    <ToggleAllBtn onClick={() => setSkuExpanded(new Set(skuGroups.map(g => g.name)))} label="Buka semua" />
                    <ToggleAllBtn onClick={() => setSkuExpanded(new Set())} label="Tutup semua" />
                  </>}
                  <div className="w-60"><SearchInput placeholder="Cari" value={skuSearch} onChange={v => { setSkuSearch(v); setSkuExpanded(new Set()) }} /></div>
                </div>
              </div>
            </CardHeader>
            {skuSel.size > 0 && (
              <div className="flex flex-wrap items-center gap-3 px-4 py-2.5 bg-accent/5 border-b border-accent/20">
                <span className="text-xs font-medium text-ink">{skuSel.size} SKU dipilih</span>
                <button onClick={() => setSkuBatchOpen(true)} className="text-xs font-medium text-white bg-accent px-3 py-1.5 rounded-[8px] hover:opacity-90 transition-opacity">Ubah massal (lokal)</button>
                {tiktokShopId && (
                  <button
                    onClick={() => setPriceModalOpen(true)}
                    disabled={skuSel.size > 10}
                    className="inline-flex items-center gap-1.5 text-xs font-medium text-white bg-danger px-3 py-1.5 rounded-[8px] hover:opacity-90 transition-opacity disabled:opacity-40 disabled:cursor-not-allowed"
                    title={skuSel.size > 10 ? 'Max 10 SKU per batch' : 'Update harga real di TikTok Shop'}
                  >
                    <Zap size={14} strokeWidth={1.5} /> Push harga ke TikTok
                  </button>
                )}
                <button onClick={() => setSkuSel(new Set())} className="text-xs text-ink-3 hover:text-ink">Batalkan</button>
              </div>
            )}
            {priceModalOpen && tiktokShopId && (
              <PriceUpdateModal
                shopId={tiktokShopId}
                initialChanges={
                  Array.from(skuSel).map(sku => {
                    const row = skus.find((s: SKURow) => s.seller_sku === sku)
                    return {
                      seller_sku: sku,
                      nama_produk: row?.nama_produk ?? null,
                      current_price: null,
                    }
                  })
                }
                onClose={() => setPriceModalOpen(false)}
                onSuccess={() => setSkuSel(new Set())}
              />
            )}
            <div className="overflow-x-auto max-h-[560px] overflow-y-auto">
              {skuLoading ? <table className="w-full text-sm"><tbody><SkeletonRows cols={5} rows={5} /></tbody></table>
              : skuGroups.length === 0 ? <p className="py-10 text-center text-sm text-ink-3">{skuSearch ? `Tidak ada hasil untuk "${skuSearch}"` : 'Belum ada data SKU'}</p>
              : (
                <table className="w-full min-w-[820px] text-sm border-collapse">
                  <thead className="sticky top-0 bg-bg-2 z-10"><tr>
                    <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 border-b border-border">
                      <div className="flex items-center gap-2.5">
                        <input
                          type="checkbox"
                          className="accent-accent w-3.5 h-3.5"
                          checked={skuAllChecked}
                          onChange={() => toggleInSet(setSkuSel, skuAllKeys)}
                          title="Pilih / lepas semua yang terlihat"
                        />
                        <span>Seller SKU</span>
                      </div>
                    </th>
                    <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 border-b border-border">Nama produk</th>
                    <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 border-b border-border">Kategori</th>
                    <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 border-b border-border">Marketplace</th>
                    <th className="px-4 py-2.5 text-left text-[11px] font-medium text-ink-3 border-b border-border">Status</th>
                    <th className="w-20 px-4 py-2.5 border-b border-border"></th>
                  </tr></thead>
                  <tbody>
                    {lihatSkuG.tampil.map(group => {
                      const isOpen = skuExpanded.has(group.name)
                      return (<>
                        <tr key={`g-${group.name}`} onClick={() => toggleExpanded(setSkuExpanded, group.name)} className="bg-bg-2 cursor-pointer hover:bg-bg-3 transition-colors select-none">
                          <td colSpan={6} className="px-4 py-2.5 border-b border-border">
                            <div className="flex items-center gap-2">
                              <input
                                type="checkbox"
                                className="accent-accent w-3.5 h-3.5 shrink-0"
                                onClick={e => e.stopPropagation()}
                                checked={group.rows.length > 0 && group.rows.every(r => skuSel.has(r.seller_sku))}
                                onChange={() => toggleInSet(setSkuSel, group.rows.map(r => r.seller_sku))}
                                title="Pilih semua varian"
                              />
                              <ChevronRight size={14} strokeWidth={1.5} className={`text-ink-3 transition-transform duration-150 ${isOpen ? 'rotate-90' : ''}`} />
                              <span className="font-medium text-sm text-ink" title={group.full}>{group.label}</span>
                              {group.kategori && <span className="text-[11px] px-2 py-0.5 rounded-[6px] bg-accent/10 text-accent">{group.kategori}</span>}
                              <span className="text-[11px] text-ink-3">{group.rows.length} varian</span>
                            </div>
                          </td>
                        </tr>
                        {isOpen && group.rows.map((s: SKURow, i: number) => (
                          <tr key={s.seller_sku} className={`border-b border-border group ${i%2?'bg-bg/50':''}`}>
                            <td className="px-4 py-3 pl-9 font-medium text-ink">
                              <div className="flex items-center gap-2.5">
                                <input
                                  type="checkbox"
                                  className="accent-accent w-3.5 h-3.5 shrink-0"
                                  checked={skuSel.has(s.seller_sku)}
                                  onChange={() => toggleInSet(setSkuSel, [s.seller_sku])}
                                />
                                <HighlightText text={s.seller_sku} query={skuSearch} />
                              </div>
                            </td>
                            <td className="px-4 py-3 text-ink-2"><HighlightText text={s.nama_produk} query={skuSearch} /></td>
                            <td className="px-4 py-3 text-ink-3">{s.kategori ? <HighlightText text={s.kategori} query={skuSearch} /> : '—'}</td>
                            <td className="px-4 py-3">
                              {s.marketplace
                                ? <span className="text-[11px] px-2 py-0.5 rounded-[6px] bg-bg-3 text-ink-2">{LABEL_MP_PENDEK[s.marketplace] ?? s.marketplace}</span>
                                : <span className="text-[11px] text-ink-3">Semua</span>}
                            </td>
                            <td className="px-4 py-3 whitespace-nowrap">
                              <span className={`text-[11px] font-medium px-2 py-0.5 rounded-[6px] ${s.status_aktif ? 'bg-success-bg text-success' : 'bg-danger-bg text-danger'}`}>
                                {s.status_aktif ? 'Aktif' : 'Nonaktif'}
                              </span>
                            </td>
                            <td className="px-3 py-3">
                              <div className="flex items-center justify-end gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                                <button
                                  onClick={() => setEditingSku(s)}
                                  className="text-ink-3 hover:text-accent p-1 rounded"
                                  title="Edit SKU"
                                ><Pencil size={14} strokeWidth={1.5} /></button>
                                <button
                                  onClick={() => confirmDelete({ type: 'sku', seller_sku: s.seller_sku })}
                                  className="text-ink-3 hover:text-danger p-1 rounded"
                                  title="Hapus SKU"
                                ><Trash2 size={14} strokeWidth={1.5} /></button>
                              </div>
                            </td>
                          </tr>
                        ))}
                      </>)
                    })}
                  </tbody>
                </table>
              )}
            </div>
          <div className="p-3 md:hidden"><MuatLagi sisa={lihatSkuG.sisa} onClick={lihatSkuG.lagi} /></div>
          </Card>
        </div>
      )}

      {tab === 'alias' && <SKUAliasPanel />}

      {tab === 'fake' && (
        <div className="space-y-4 fade-up">
          <button onClick={() => setFormBuka(x => !x)} aria-expanded={formBuka}
            className="flex w-full items-center justify-between rounded-[12px] border border-border bg-bg-2 px-4 py-2.5 text-sm text-ink-2 md:hidden">
            <span>＋ Tambah akun fake order</span>
            <IkonChevronRight size={14} strokeWidth={1.5} className={`text-ink-3 transition-transform ${formBuka ? '-rotate-90' : 'rotate-90'}`} />
          </button>
          <div className={`${formBuka ? 'grid' : 'hidden'} md:grid grid-cols-1 xl:grid-cols-2 gap-4`}>
            <Card>
              <CardHeader><span className="text-sm font-medium text-ink">Tambah Akun Fake Order</span></CardHeader>
              <CardBody className="space-y-3.5">
                <div className="p-3 bg-accent/5 border border-accent/20 rounded-lg text-xs text-ink-2 leading-relaxed space-y-1">
                  <p><strong>Cara dapat pola username TikTok:</strong></p>
                  <p>Buka file pesanan CSV → kolom <strong>Buyer Username</strong> → salin nilai persis apa adanya, misal <code className="bg-bg-3 px-1 rounded">n***ayluns</code></p>
                  <p>Untuk Shopee: gunakan username atau nomor HP lengkap.</p>
                </div>
                <Input label="Pola Username *" placeholder="n***ayluns" value={fakeForm.pola_username}
                  onChange={e => setFakeForm(f => ({ ...f, pola_username: e.target.value }))} />
                <Input label="Keterangan" placeholder="Istri Admin, Karyawan Andi, dll" value={fakeForm.keterangan}
                  onChange={e => setFakeForm(f => ({ ...f, keterangan: e.target.value }))} />
                <div>
                  <label className="text-[11px] font-medium text-ink-3 block mb-1.5">Marketplace</label>
                  <select value={fakeForm.marketplace} onChange={e => setFakeForm(f => ({ ...f, marketplace: e.target.value }))}
                    className="w-full px-3 py-2 text-sm bg-bg-3 border border-border-2 text-ink rounded-[10px]">
                    {MARKETPLACES.map(m => (
                      <option key={m.value} value={m.value}>{m.label}</option>
                    ))}
                    <option value="all">Semua Marketplace</option>
                  </select>
                </div>
                <Button size="lg" loading={fakeSaving} onClick={saveFake}>Simpan & Scan Data</Button>
                {fakeMsg && <FeedbackMsg msg={fakeMsg} />}
                {rescanResult && (
                  <div className="rounded-[10px] border border-accent/30 bg-accent/5 p-3 text-xs text-ink-2">
                    <span className="font-medium text-accent">{rescanResult.marked} order</span> ditandai sebagai fake
                    {' '}dari <span className="font-medium">{rescanResult.patterns}</span> pola aktif.
                    Data dashboard sudah diperbarui otomatis.
                  </div>
                )}
              </CardBody>
            </Card>

            <Card>
              <CardHeader><span className="text-sm font-medium text-ink">Cara Kerja & Rescan Manual</span></CardHeader>
              <CardBody className="space-y-3 text-sm text-ink-2 leading-relaxed">
                <p>Saat Anda <strong>tambah, nonaktifkan, atau hapus</strong> pola akun fake, sistem langsung melakukan rescan otomatis ke seluruh data yang sudah ada di database, tanpa perlu upload ulang file.</p>
                <p>Order yang cocok dengan pola aktif akan ditandai <code className="bg-bg-3 px-1.5 py-0.5 rounded text-xs">is_fake_order = true</code>, dan langsung hilang dari perhitungan profit.</p>
                <p>Di dashboard ada toggle <strong>"Tampilkan dengan fake order"</strong> untuk melihat angka gross vs profit bersih.</p>
                <div className="pt-1 border-t border-border">
                  <p className="text-xs text-ink-3 mb-2">Jika data terasa tidak sinkron, klik tombol di bawah untuk rescan ulang manual:</p>
                  <Button
                    size="sm"
                    variant="outline"
                    loading={rescanning}
                    onClick={handleManualRescan}
                  >
                    <RefreshCw size={14} strokeWidth={1.5} /> Rescan seluruh data
                  </Button>
                </div>
                <div className="pt-3 border-t border-border">
                  <p className="text-xs text-ink-3 mb-2">
                    Rehash fingerprint <strong>COD risk</strong> (address / phone / recipient) pakai algoritma kanonikal terbaru.
                    Idempotent, aman dijalankan berulang. Hanya perlu sekali setelah update sistem.
                  </p>
                  <Button
                    size="sm"
                    variant="outline"
                    loading={rehashing}
                    onClick={handleRehashKeys}
                  >
                    <Calculator size={14} strokeWidth={1.5} /> Rehash COD risk keys
                  </Button>
                  {rehashMsg && (
                    <p className={`mt-2 text-xs ${rehashMsg.ok ? 'text-success' : 'text-danger'}`}>
                      {rehashMsg.text}
                    </p>
                  )}
                </div>
              </CardBody>
            </Card>
          </div>

          <Card>
            <CardHeader>
              <div className="flex flex-col sm:flex-row sm:items-center gap-3 w-full">
                <span className="text-sm font-medium text-ink shrink-0">
                  Daftar Akun Fake
                  <span className="ml-1.5 text-ink-3 font-normal">
                    ({filteredFakes.length}{filteredFakes.length !== fakes.length ? ` dari ${fakes.length}` : ''} akun)
                  </span>
                </span>
                <div className="sm:ml-auto w-60">
                  <SearchInput
                    placeholder="Cari"
                    value={fakeSearch}
                    onChange={v => { setFakeSearch(v); fakePagination.goTo(1) }}
                  />
                </div>
              </div>
            </CardHeader>
            <div className="overflow-x-auto">
              {fakeLoading ? (
                <table className="w-full text-sm"><tbody><SkeletonRows cols={5} rows={3} /></tbody></table>
              ) : fakes.length === 0 ? (
                <p className="py-10 text-center text-sm text-ink-3">Belum ada akun fake yang didaftarkan</p>
              ) : filteredFakes.length === 0 ? (
                <p className="py-10 text-center text-sm text-ink-3">Tidak ada hasil untuk "{fakeSearch}"</p>
              ) : (
                <table className="w-full min-w-[600px] text-sm border-collapse">
                  <thead><tr>
                    {['Pola Username','Keterangan','Marketplace','Status',''].map((h, idx) => (
                      <th key={idx} className={`px-4 py-2.5 text-[11px] font-medium text-ink-3 border-b border-border ${idx===4?'w-24':'text-left'}`}>{h}</th>
                    ))}
                  </tr></thead>
                  <tbody>
                    {fakePagination.paged.map((f: FakeAccountRow, i: number) => (
                      <tr key={f.id} className={`border-b border-border group ${i%2?'bg-bg/50':''}`}>
                        <td className="px-4 py-3 font-mono text-sm text-ink">{f.pola_username}</td>
                        <td className="px-4 py-3 text-ink-2">{f.keterangan ?? '—'}</td>
                        <td className="px-4 py-3">
                          <span className="text-[11px] px-2 py-0.5 rounded-[6px] bg-bg-3 text-ink-2">{LABEL_MP_PENDEK[f.marketplace] ?? f.marketplace}</span>
                        </td>
                        <td className="px-4 py-3">
                          <button onClick={() => handleToggleFake(f.id)}
                            className={`text-[11px] font-medium px-2.5 py-1 rounded-[6px] transition-colors ${
                              f.aktif ? 'bg-success-bg text-success hover:bg-danger-bg hover:text-danger' : 'bg-danger-bg text-danger hover:bg-success-bg hover:text-success'
                            }`}>
                            {f.aktif ? 'Aktif' : 'Nonaktif'}
                          </button>
                        </td>
                        <td className="px-3 py-3 text-center">
                          <button onClick={() => confirmDelete({ type: 'fake', id: f.id, pola: f.pola_username })}
                            className="opacity-0 group-hover:opacity-100 transition-opacity text-ink-3 hover:text-danger p-1 rounded"><Trash2 size={14} strokeWidth={1.5} /></button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
            <Pagination
              page={fakePagination.page}
              totalPages={fakePagination.totalPages}
              pageSize={fakePagination.pageSize}
              totalItems={fakePagination.totalItems}
              startIdx={fakePagination.startIdx}
              endIdx={fakePagination.endIdx}
              onPageChange={fakePagination.goTo}
              onPageSizeChange={fakePagination.changePageSize}
            />
          </Card>
        </div>
      )}

      {editingSku && (
        <EditSKUModal
          sku={editingSku}
          onClose={() => setEditingSku(null)}
          onSaved={() => {
            setEditingSku(null)
            qc.invalidateQueries({ queryKey: ['skus'] })
            qc.invalidateQueries({ queryKey: ['hpps'] })
          }}
        />
      )}

      {hppBatchOpen && (
        <HppBatchModal
          count={hppSel.size}
          saving={batchSaving}
          onClose={() => setHppBatchOpen(false)}
          onSubmit={submitHppBatch}
        />
      )}
      {skuBatchOpen && (
        <SkuBatchModal
          count={skuSel.size}
          saving={batchSaving}
          onClose={() => setSkuBatchOpen(false)}
          onSubmit={submitSkuBatch}
        />
      )}

      {confirm && (
        <Lapisan className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40 backdrop-blur-sm">
          <div className="bg-bg w-full max-w-md rounded-2xl shadow-2xl border border-border p-6 space-y-4">
            <div className="flex items-start gap-3">
              <AlertTriangle size={20} strokeWidth={1.5} className="mt-0.5 shrink-0 text-warning" />
              <div>
                <p className="font-medium text-ink text-base">
                  {confirm.type === 'sku' ? 'Hapus SKU?' : confirm.type === 'hpp' ? 'Hapus data HPP?' : 'Hapus akun fake?'}
                </p>
                <p className="text-sm text-ink-2 mt-1 break-all">
                  {confirm.type === 'sku' && <><strong>{confirm.seller_sku}</strong> akan dihapus permanen.</>}
                  {confirm.type === 'hpp' && <>HPP <strong>{confirm.seller_sku}</strong> berlaku <strong>{confirm.berlaku_dari}</strong> akan dihapus.</>}
                  {confirm.type === 'fake' && <>Akun <strong>{confirm.pola}</strong> akan dihapus dari daftar.</>}
                </p>
              </div>
            </div>
            {confirm.type === 'sku' && (
              <div className="bg-warning-bg border border-warning/30 rounded-lg px-3 py-2.5 text-xs text-warning leading-relaxed">
                <strong>Pastikan semua HPP untuk SKU ini sudah dihapus lebih dulu.</strong>
              </div>
            )}
            {deleteMsg && !deleteMsg.ok && <FeedbackMsg msg={deleteMsg} />}
            <div className="flex gap-2 pt-1">
              <button onClick={() => { setConfirm(null); setDeleteMsg(null) }} disabled={deleting}
                className="flex-1 px-4 py-2.5 text-sm rounded-xl border border-border text-ink-2 hover:bg-bg-3 transition-colors disabled:opacity-50">Batal</button>
              <button onClick={handleDelete} disabled={deleting}
                className="flex-1 px-4 py-2.5 text-sm rounded-xl bg-danger text-white font-medium hover:bg-danger/90 transition-colors disabled:opacity-60 flex items-center justify-center gap-2">
                {deleting && <span className="w-4 h-4 border-2 border-white/40 border-t-white rounded-full animate-spin" />}
                {deleting ? 'Menghapus…' : 'Ya, Hapus'}
              </button>
            </div>
          </div>
        </Lapisan>
      )}
    </div>
  )
}

function EditSKUModal({
  sku,
  onClose,
  onSaved,
}: {
  sku: SKURow
  onClose: () => void
  onSaved: () => void
}) {
  const toast = useToast()
  const [form, setForm] = useState({
    new_seller_sku: sku.seller_sku,
    nama_produk:    sku.nama_produk,
    kategori:       sku.kategori ?? '',
    marketplace:    sku.marketplace ?? '',
  })
  const [errors, setErrors]   = useState<Record<string, string>>({})
  const [saving, setSaving]   = useState(false)
  const [skuQuery, setSkuQuery] = useState(sku.seller_sku)
  const [suggestions, setSuggestions] = useState<{ seller_sku: string; marketplace: string }[]>([])
  const [showSuggestions, setShowSuggestions] = useState(false)
  const [skuValid, setSkuValid] = useState<boolean | null>(null)   // null=unchecked, true=valid, false=not found
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const suggestionRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current)
    if (!skuQuery.trim()) { setSuggestions([]); setSkuValid(null); return }
    debounceRef.current = setTimeout(async () => {
      try {
        const res = await getSKUFromSales({ q: skuQuery, limit: 15 })
        const items = res.data.items
        setSuggestions(items)
        const exact = items.some(s => s.seller_sku === skuQuery.trim())
        setSkuValid(exact || skuQuery === sku.seller_sku)
      } catch { setSuggestions([]) }
    }, 300)
  }, [skuQuery, sku.seller_sku])

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (suggestionRef.current && !suggestionRef.current.contains(e.target as Node)) {
        setShowSuggestions(false)
      }
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  const handleSave = async () => {
    const errs: Record<string, string> = {}
    if (!form.new_seller_sku.trim()) errs.new_seller_sku = 'SKU wajib diisi'
    if (!form.nama_produk.trim()) errs.nama_produk = 'Nama produk wajib diisi'
    if (Object.keys(errs).length) { setErrors(errs); return }

    setSaving(true)
    try {
      const res = await editSKU(sku.seller_sku, {
        new_seller_sku: form.new_seller_sku.trim(),
        nama_produk:    form.nama_produk.trim(),
        kategori:       form.kategori.trim() || null,
        marketplace:    form.marketplace || null,
      })
      const d = res.data as { renamed?: boolean; hpp_moved?: number }
      if (d.renamed) {
        toast.success(`SKU berhasil diganti → ${form.new_seller_sku.trim()} (${d.hpp_moved ?? 0} HPP ikut dipindah)`)
      } else {
        toast.success(`SKU ${form.new_seller_sku.trim()} berhasil diperbarui`)
      }
      onSaved()
    } catch (e: unknown) {
      const axiosErr = e as { response?: { data?: { detail?: string } } }
      const msg = axiosErr?.response?.data?.detail ?? (e instanceof Error ? e.message : 'Gagal menyimpan')
      setErrors({ _global: typeof msg === 'string' ? msg : JSON.stringify(msg) })
    } finally {
      setSaving(false)
    }
  }

  const skuChanged = form.new_seller_sku.trim() !== sku.seller_sku

  return (
    <Lapisan className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-sm">
      <div className="bg-bg w-full max-w-lg rounded-2xl shadow-2xl border border-border">
        <div className="flex items-center justify-between border-b border-border px-5 py-4">
          <div>
            <h3 className="text-base font-medium text-ink">Edit SKU</h3>
            <p className="mt-0.5 font-mono text-xs text-ink-3">{sku.seller_sku}</p>
          </div>
          <button onClick={onClose} className="rounded-lg border border-border px-3 py-1.5 text-xs text-ink-2 hover:bg-bg-3">Tutup</button>
        </div>

        <div className="p-5 space-y-4">
          <div>
            <label className="text-[11px] font-medium text-ink-3 block mb-1.5">
              Seller SKU *
            </label>
            <div className="relative" ref={suggestionRef}>
              <input
                value={form.new_seller_sku}
                onChange={e => {
                  const v = e.target.value
                  setForm(f => ({ ...f, new_seller_sku: v }))
                  setSkuQuery(v)
                  setShowSuggestions(true)
                  setErrors(p => ({ ...p, new_seller_sku: '' }))
                }}
                onFocus={() => setShowSuggestions(true)}
                placeholder="Ketik SKU persis seperti di data penjualan"
                className={`w-full px-3.5 py-2 text-sm bg-bg-3 border rounded-[10px] text-ink focus:outline-none focus:ring-2 transition-colors ${
                  errors.new_seller_sku
                    ? 'border-danger ring-1 ring-danger'
                    : skuValid === false
                    ? 'border-warning/60 focus:ring-warning/20'
                    : skuValid === true
                    ? 'border-success/60 focus:ring-success/20'
                    : 'border-border-2 focus:ring-accent/20 focus:border-accent'
                }`}
              />
              {skuValid === true && (
                <Check size={16} strokeWidth={1.5} className="absolute right-3 top-1/2 -translate-y-1/2 text-success" />
              )}
              {skuValid === false && (
                <span className="absolute right-3 top-1/2 -translate-y-1/2 text-warning" title="SKU tidak ditemukan di data penjualan"><AlertTriangle size={16} strokeWidth={1.5} /></span>
              )}
              {showSuggestions && suggestions.length > 0 && (
                <div className="absolute z-50 top-full mt-1 w-full max-h-52 overflow-y-auto rounded-xl border border-border bg-bg shadow-lg">
                  {suggestions.map(s => (
                    <button
                      key={`${s.seller_sku}-${s.marketplace}`}
                      type="button"
                      onMouseDown={() => {
                        setForm(f => ({ ...f, new_seller_sku: s.seller_sku }))
                        setSkuQuery(s.seller_sku)
                        setSkuValid(true)
                        setShowSuggestions(false)
                      }}
                      className="flex w-full items-center justify-between px-3.5 py-2.5 text-left text-sm hover:bg-bg-3 transition-colors"
                    >
                      <span className="font-mono text-ink">{s.seller_sku}</span>
                      <span className="ml-2 text-[11px] text-ink-3 shrink-0">{LABEL_MP_PENDEK[s.marketplace] ?? s.marketplace}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
            {errors.new_seller_sku && <p className="text-xs text-danger mt-1">{errors.new_seller_sku}</p>}
            {skuValid === false && !errors.new_seller_sku && (
              <p className="text-xs text-warning mt-1">
                SKU ini tidak ditemukan di data penjualan. Pastikan ejaannya persis sama dengan file pesanan.
              </p>
            )}
            {skuChanged && (
              <p className="text-xs text-accent mt-1">
                SKU berubah, semua data HPP akan otomatis dipindah ke SKU baru.
              </p>
            )}
          </div>

          <div>
            <label className="text-[11px] font-medium text-ink-3 block mb-1.5">Nama produk *</label>
            <input
              value={form.nama_produk}
              onChange={e => { setForm(f => ({ ...f, nama_produk: e.target.value })); setErrors(p => ({ ...p, nama_produk: '' })) }}
              placeholder="Nama produk seperti di listing"
              className={`w-full px-3.5 py-2 text-sm bg-bg-3 border rounded-[10px] text-ink focus:outline-none focus:ring-2 focus:ring-accent/20 focus:border-accent transition-colors ${errors.nama_produk ? 'border-danger ring-1 ring-danger' : 'border-border-2'}`}
            />
            {errors.nama_produk && <p className="text-xs text-danger mt-1">{errors.nama_produk}</p>}
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-[11px] font-medium text-ink-3 block mb-1.5">Kategori</label>
              <input
                value={form.kategori}
                onChange={e => setForm(f => ({ ...f, kategori: e.target.value }))}
                placeholder="Kardigan, Rok, dll"
                className="w-full px-3.5 py-2 text-sm bg-bg-3 border border-border-2 rounded-[10px] text-ink focus:outline-none focus:ring-2 focus:ring-accent/20 focus:border-accent transition-colors"
              />
            </div>
            <div>
              <label className="text-[11px] font-medium text-ink-3 block mb-1.5">Marketplace</label>
              <select
                value={form.marketplace}
                onChange={e => setForm(f => ({ ...f, marketplace: e.target.value }))}
                className="w-full px-3.5 py-2 text-sm bg-bg-3 border border-border-2 rounded-[10px] text-ink focus:outline-none focus:ring-2 focus:ring-accent/20 focus:border-accent transition-colors"
              >
                <option value="">Semua Marketplace</option>
                {MARKETPLACES.map(m => (
                  <option key={m.value} value={m.value}>{m.label}</option>
                ))}
              </select>
            </div>
          </div>

          {errors._global && (
            <div className="rounded-lg bg-danger-bg border border-danger/30 px-3 py-2 text-xs text-danger">{errors._global}</div>
          )}

          <div className="flex gap-2 pt-1">
            <button onClick={onClose} className="flex-1 px-4 py-2.5 text-sm rounded-xl border border-border text-ink-2 hover:bg-bg-3 transition-colors">Batal</button>
            <button
              onClick={handleSave}
              disabled={saving}
              className="flex-1 px-4 py-2.5 text-sm rounded-xl bg-accent text-white font-medium hover:bg-accent/90 transition-colors disabled:opacity-60 flex items-center justify-center gap-2"
            >
              {saving && <span className="w-4 h-4 border-2 border-white/40 border-t-white rounded-full animate-spin" />}
              {saving ? 'Menyimpan…' : 'Simpan Perubahan'}
            </button>
          </div>
        </div>
      </div>
    </Lapisan>
  )
}

function HppBatchModal({
  count, saving, onClose, onSubmit,
}: {
  count: number
  saving: boolean
  onClose: () => void
  onSubmit: (set: { berlaku_dari?: string; hpp?: number; catatan?: string | null }) => void
}) {
  const [useDate, setUseDate] = useState(true)
  const [useHpp,  setUseHpp]  = useState(false)
  const [useNote, setUseNote] = useState(false)
  const [berlakuDari, setBerlakuDari] = useState('')
  const [hppVal, setHppVal] = useState('')
  const [catatan, setCatatan] = useState('')
  const [err, setErr] = useState<string | null>(null)

  const submit = () => {
    setErr(null)
    const set: { berlaku_dari?: string; hpp?: number; catatan?: string | null } = {}
    if (useDate) {
      if (!berlakuDari) { setErr('Tanggal berlaku wajib diisi'); return }
      set.berlaku_dari = berlakuDari
    }
    if (useHpp) {
      const v = parseFloat(hppVal)
      if (!hppVal || isNaN(v) || v <= 0) { setErr('HPP harus angka > 0'); return }
      set.hpp = v
    }
    if (useNote) set.catatan = catatan.trim() || null
    if (Object.keys(set).length === 0) { setErr('Pilih minimal satu kolom untuk diubah'); return }
    onSubmit(set)
  }

  return (
    <Lapisan className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50">
      <div className="w-full max-w-md bg-bg-2 border border-border rounded-[12px] shadow-xl overflow-hidden">
        <div className="px-5 py-4 border-b border-border">
          <div className="text-sm font-medium text-ink">Ubah massal HPP</div>
          <div className="text-xs text-ink-3 mt-0.5">{count} baris akan diperbarui. Pilih kolom yang ingin diubah, yang tidak dicentang akan dibiarkan.</div>
        </div>

        <div className="px-5 py-4 space-y-3.5">
          <div>
            <label className="flex items-center gap-2 text-xs font-medium text-ink mb-1.5">
              <input type="checkbox" className="accent-accent" checked={useDate} onChange={e => setUseDate(e.target.checked)} />
              Tanggal berlaku dari
            </label>
            <input type="date" disabled={!useDate} value={berlakuDari} onChange={e => setBerlakuDari(e.target.value)}
              className="w-full px-3 py-2 rounded-[10px] border border-border bg-bg text-sm text-ink disabled:opacity-40" />
          </div>
          <div>
            <label className="flex items-center gap-2 text-xs font-medium text-ink mb-1.5">
              <input type="checkbox" className="accent-accent" checked={useHpp} onChange={e => setUseHpp(e.target.checked)} />
              HPP per unit (Rp)
            </label>
            <input type="number" min="0" step="any" disabled={!useHpp} value={hppVal} onChange={e => setHppVal(e.target.value)}
              placeholder="contoh: 150000"
              className="w-full px-3 py-2 rounded-[10px] border border-border bg-bg text-sm text-ink disabled:opacity-40" />
          </div>
          <div>
            <label className="flex items-center gap-2 text-xs font-medium text-ink mb-1.5">
              <input type="checkbox" className="accent-accent" checked={useNote} onChange={e => setUseNote(e.target.checked)} />
              Catatan
            </label>
            <input type="text" disabled={!useNote} value={catatan} onChange={e => setCatatan(e.target.value)}
              placeholder="(kosongkan untuk hapus catatan)"
              className="w-full px-3 py-2 rounded-[10px] border border-border bg-bg text-sm text-ink disabled:opacity-40" />
          </div>
          {err && <div className="text-xs text-danger bg-danger-bg border border-danger/30 rounded-lg px-3 py-2">{err}</div>}
          <div className="text-[11px] text-ink-3 leading-relaxed">
            Baris yang bentrok constraint unik (mis. tanggal sama sudah ada untuk SKU itu) akan dilewati & dilaporkan.
          </div>
        </div>

        <div className="flex gap-2 px-5 py-3 border-t border-border">
          <button onClick={onClose} disabled={saving} className="flex-1 px-4 py-2 text-xs font-medium text-ink-2 rounded-[10px] border border-border hover:bg-bg-3 transition-colors disabled:opacity-60">Batal</button>
          <button onClick={submit} disabled={saving} className="flex-1 flex items-center justify-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-accent rounded-[10px] hover:opacity-90 transition-opacity disabled:opacity-60">
            {saving && <span className="w-3.5 h-3.5 border-2 border-white/40 border-t-white rounded-full animate-spin" />}
            {saving ? 'Memproses…' : `Terapkan ke ${count} baris`}
          </button>
        </div>
      </div>
    </Lapisan>
  )
}

function SkuBatchModal({
  count, saving, onClose, onSubmit,
}: {
  count: number
  saving: boolean
  onClose: () => void
  onSubmit: (set: { kategori?: string | null; marketplace?: string | null; status_aktif?: boolean }) => void
}) {
  const [useKat, setUseKat] = useState(false)
  const [useMkt, setUseMkt] = useState(false)
  const [useStatus, setUseStatus] = useState(false)
  const [kategori, setKategori] = useState('')
  const [marketplace, setMarketplace] = useState('')   // '' = semua, 'tiktok', 'shopee'
  const [statusAktif, setStatusAktif] = useState(true)
  const [err, setErr] = useState<string | null>(null)

  const submit = () => {
    setErr(null)
    const set: { kategori?: string | null; marketplace?: string | null; status_aktif?: boolean } = {}
    if (useKat) set.kategori = kategori.trim() || null
    if (useMkt) set.marketplace = marketplace || null
    if (useStatus) set.status_aktif = statusAktif
    if (Object.keys(set).length === 0) { setErr('Pilih minimal satu kolom untuk diubah'); return }
    onSubmit(set)
  }

  return (
    <Lapisan className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50">
      <div className="w-full max-w-md bg-bg-2 border border-border rounded-[12px] shadow-xl overflow-hidden">
        <div className="px-5 py-4 border-b border-border">
          <div className="text-sm font-medium text-ink">Ubah massal SKU</div>
          <div className="text-xs text-ink-3 mt-0.5">{count} SKU akan diperbarui. Pilih kolom yang ingin diubah.</div>
        </div>

        <div className="px-5 py-4 space-y-3.5">
          <div>
            <label className="flex items-center gap-2 text-xs font-medium text-ink mb-1.5">
              <input type="checkbox" className="accent-accent" checked={useKat} onChange={e => setUseKat(e.target.checked)} />
              Kategori
            </label>
            <input type="text" disabled={!useKat} value={kategori} onChange={e => setKategori(e.target.value)}
              placeholder="contoh: Kardigan (kosongkan untuk hapus)"
              className="w-full px-3 py-2 rounded-[10px] border border-border bg-bg text-sm text-ink disabled:opacity-40" />
          </div>
          <div>
            <label className="flex items-center gap-2 text-xs font-medium text-ink mb-1.5">
              <input type="checkbox" className="accent-accent" checked={useMkt} onChange={e => setUseMkt(e.target.checked)} />
              Marketplace
            </label>
            <select disabled={!useMkt} value={marketplace} onChange={e => setMarketplace(e.target.value)}
              className="w-full px-3 py-2 rounded-[10px] border border-border bg-bg text-sm text-ink disabled:opacity-40">
              <option value="">Semua marketplace</option>
              <option value="tiktok">TikTok</option>
              <option value="shopee">Shopee</option>
            </select>
          </div>
          <div>
            <label className="flex items-center gap-2 text-xs font-medium text-ink mb-1.5">
              <input type="checkbox" className="accent-accent" checked={useStatus} onChange={e => setUseStatus(e.target.checked)} />
              Status
            </label>
            <select disabled={!useStatus} value={statusAktif ? '1' : '0'} onChange={e => setStatusAktif(e.target.value === '1')}
              className="w-full px-3 py-2 rounded-[10px] border border-border bg-bg text-sm text-ink disabled:opacity-40">
              <option value="1">Aktif</option>
              <option value="0">Nonaktif</option>
            </select>
          </div>
          {err && <div className="text-xs text-danger bg-danger-bg border border-danger/30 rounded-lg px-3 py-2">{err}</div>}
        </div>

        <div className="flex gap-2 px-5 py-3 border-t border-border">
          <button onClick={onClose} disabled={saving} className="flex-1 px-4 py-2 text-xs font-medium text-ink-2 rounded-[10px] border border-border hover:bg-bg-3 transition-colors disabled:opacity-60">Batal</button>
          <button onClick={submit} disabled={saving} className="flex-1 flex items-center justify-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-accent rounded-[10px] hover:opacity-90 transition-opacity disabled:opacity-60">
            {saving && <span className="w-3.5 h-3.5 border-2 border-white/40 border-t-white rounded-full animate-spin" />}
            {saving ? 'Memproses…' : `Terapkan ke ${count} SKU`}
          </button>
        </div>
      </div>
    </Lapisan>
  )
}

function FeedbackMsg({ msg }: { msg: Msg }) {
  return <div className={`text-xs px-3 py-2 rounded-lg ${msg.ok ? 'bg-success-bg text-success' : 'bg-danger-bg text-danger'}`}>{msg.text}</div>
}

function FileUploadArea({ file, onFile }: { file: File | null; onFile: (f: File) => void }) {
  return (
    <label className={`block p-5 text-center border-[1.5px] border-dashed rounded-[10px] cursor-pointer transition-colors ${
      file ? 'border-success bg-success-bg text-success' : 'border-border-2 bg-bg-3 text-ink-3 hover:border-accent/60'
    }`}>
      <input type="file" accept=".xlsx,.xls" className="hidden" onChange={e => { const f = e.target.files?.[0]; if (f) onFile(f) }} />
      <span className="text-sm break-all">{file ? file.name : 'Pilih file xlsx'}</span>
    </label>
  )
}

function ToggleAllBtn({ onClick, label }: { onClick: () => void; label: string }) {
  return <button onClick={onClick} className="text-[11px] px-2.5 py-1.5 rounded-lg border border-border text-ink-3 hover:text-ink hover:bg-bg-3 transition-colors whitespace-nowrap">{label}</button>
}

function StatusToggle({ nilai, onChange, jumlah }: { nilai: 'aktif' | 'nonaktif'; onChange: (v: 'aktif' | 'nonaktif') => void; jumlah: [number, number] }) {
  return (
    <div className="inline-flex rounded-[8px] border border-border p-0.5 text-xs">
      {(['aktif', 'nonaktif'] as const).map((v, i) => (
        <button key={v} onClick={() => onChange(v)}
          className={`rounded-[6px] px-2.5 py-1 ${nilai === v ? 'bg-bg-3 text-ink font-medium' : 'text-ink-3 hover:text-ink'}`}>
          {v === 'aktif' ? 'Aktif' : 'Tidak aktif'} <span className="text-ink-3">{jumlah[i]}</span>
        </button>
      ))}
    </div>
  )
}

function SearchInput({ placeholder, value, onChange }: { placeholder: string; value: string; onChange: (v: string) => void }) {
  return (
    <div className="relative">
      <Search size={16} strokeWidth={1.5} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-3 pointer-events-none" />
      <input type="text" placeholder={placeholder} value={value} onChange={e => onChange(e.target.value)}
        className="w-full pl-8 pr-8 py-2 text-sm bg-bg-3 border border-border rounded-lg text-ink placeholder:text-ink-3 focus:outline-none focus:ring-2 focus:ring-accent/30 focus:border-accent transition-colors" />
      {value && <button onClick={() => onChange('')} className="absolute right-2.5 top-1/2 -translate-y-1/2 text-ink-3 hover:text-ink transition-colors"><X size={14} strokeWidth={1.5} /></button>}
    </div>
  )
}

function HighlightText({ text, query }: { text: string; query: string }) {
  if (!query.trim()) return <>{text}</>
  const regex = new RegExp(`(${query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})`, 'gi')
  return <>{text.split(regex).map((part, i) => regex.test(part) ? <mark key={i} className="bg-accent/20 text-accent rounded-sm px-0.5">{part}</mark> : <span key={i}>{part}</span>)}</>
}

function SkeletonRows({ cols, rows }: { cols: number; rows: number }) {
  return <>{Array.from({ length: rows }).map((_, i) => (
    <tr key={i} className="border-b border-border">{Array.from({ length: cols }).map((__, j) => (
      <td key={j} className="px-4 py-3"><div className="h-3 bg-bg-3 rounded animate-pulse w-3/4" /></td>
    ))}</tr>
  ))}</>
}
