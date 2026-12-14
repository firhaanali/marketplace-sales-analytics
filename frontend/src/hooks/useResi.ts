import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { batalCetakResi, cetakResi, getResiSiapCetak, type ResiItem } from '@/api'
import { useToast } from '@/components/ui'

export const kunciResi = (i: { marketplace: string; order_id: string }) => `${i.marketplace}:${i.order_id}`

async function pesanGalat(e: unknown, cadangan: string) {
  const data = (e as { response?: { data?: unknown } })?.response?.data
  try {
    const teks = data instanceof Blob ? await data.text() : JSON.stringify(data)
    return (JSON.parse(teks) as { detail?: string }).detail || cadangan
  } catch {
    return cadangan
  }
}

// Resi semua marketplace yang bisa dicetak sekarang + aksi cetaknya. Catatan "sudah dicetak"
// disimpan di server, jadi sama di semua perangkat dan staf.
export function useResi(aktif = true) {
  const toast = useToast()
  const qc = useQueryClient()
  const [sedang, setSedang] = useState<string | null>(null)

  const { data, isLoading, refetch, isFetching } = useQuery({
    queryKey: ['resi-siap-cetak'],
    queryFn: () => getResiSiapCetak(14).then((r) => r.data),
    staleTime: 60_000,
    enabled: aktif,
  })

  const daftar: ResiItem[] = data?.daftar ?? []
  const petaResi = new Map(daftar.map((d) => [kunciResi(d), d]))
  const petaBelumDiatur = new Map((data?.daftar_belum_diatur ?? []).map((d) => [kunciResi(d), d]))
  const dicetak = new Set(daftar.filter((d) => d.cetak && d.package_id).map((d) => d.package_id!))
  const belumDicetak = daftar.filter((d) => d.package_id && !d.cetak)

  // Semua paket digabung jadi satu PDF. Tab dibuka sebelum menunggu server supaya tidak
  // diblokir sebagai pop-up (terutama Safari HP).
  async function cetak(paket: ResiItem[]) {
    const isi = paket.filter((p) => p.package_id)
    if (!isi.length) return false
    const tab = window.open('', '_blank')
    setSedang(isi.length === 1 ? isi[0].package_id : 'massal')
    try {
      const r = await cetakResi(isi.map((p) => ({
        marketplace: p.marketplace, package_id: p.package_id!, shop_id: p.shop_id, order_id: p.order_id,
      })))
      const url = URL.createObjectURL(new Blob([r.data], { type: 'application/pdf' }))
      if (tab) tab.location.href = url
      else window.open(url, '_blank')
      setTimeout(() => URL.revokeObjectURL(url), 120_000)
      qc.invalidateQueries({ queryKey: ['resi-siap-cetak'] })
      return true
    } catch (e) {
      tab?.close()
      toast.error(await pesanGalat(e, 'Gagal mengambil resi.'))
      return false
    } finally {
      setSedang(null)
    }
  }

  async function batalCetak(p: ResiItem) {
    if (!p.package_id) return
    try {
      await batalCetakResi(p.marketplace, p.package_id)
      qc.invalidateQueries({ queryKey: ['resi-siap-cetak'] })
    } catch (e) {
      toast.error(await pesanGalat(e, 'Gagal mengubah status cetak.'))
    }
  }

  return {
    data, isLoading, isFetching, refetch,
    petaResi, petaBelumDiatur, belumDicetak, dicetak, sedang, cetak, batalCetak,
    tokoGagal: data?.toko_gagal ?? [],
  }
}
