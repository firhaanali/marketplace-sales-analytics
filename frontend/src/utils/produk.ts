import { ALIAS_NAMA_PRODUK, POLA_MEREK } from '@/config/merek'

/** Identitas produk = awalan SKU (freesia, audi), bukan judul listing: judul berganti-ganti
 *  tiap listing dioptimasi, sedangkan awalan SKU tetap. SKU yang bukan nama produk
 *  (angka murni, shopee_…, kosong) jatuh ke nama produk supaya tidak menyatu jadi satu. */
export function kunciProduk(sku: string | null | undefined, nama?: string | null): string {
  const awal = (sku ?? '').trim().split(/[-\s]/)[0].replace(/\d+$/, '').toLowerCase()
  if (awal && !/^\d+$/.test(awal) && !awal.startsWith('shopee_')) return awal
  return 'n:' + (nama ?? sku ?? '').toLowerCase().trim()
}

const KATA_UMUM = new Set(['dress', 'gamis', 'blouse', 'kemeja', 'setelan', 'set', 'one', 'mukena', 'premium', 'wanita',
  'rok', 'atasan', 'tunik', 'outer', 'celana', 'pants', 'kaftan', 'linen', 'katun', 'polos', 'muslimah'])

function rapikanHuruf(n: string): string {
  return n.split(' ').map(w => (w.length >= 3 && w === w.toUpperCase() && /[A-Z]/.test(w)) ? w[0] + w.slice(1).toLowerCase() : w).join(' ')
}

/** Nama pendek untuk tampilan tabel: "TOKO CONTOH Freesia | Dress Polos…" → "Freesia",
 *  "[CUCI GUDANG] TOKO CONTOH Cempaka x Rosella | Setelan…" → "Cempaka x Rosella", "ALAMANDA DRESS Gamis Mewah Muslimah" → "Alamanda".
 *  Judul listing panjang (untuk SEO) tetap utuh di tooltip. */
export function namaPendek(judul: string | null | undefined): string {
  const j = (judul ?? '').trim()
  if (!j) return '—'
  const kutip = j.match(/["“”„]\s*([^"“”„]{2,30}?)\s*["“”]/)
  let n = kutip ? kutip[1] : j.replace(/^\[[^\]]*\]\s*/, '').split('|')[0].replace(POLA_MEREK, '').trim()
  if (!n) return j
  if (n.length > 24) {
    const kata = n.split(/\s+/)
    const i = kata.findIndex((w, k) => k > 0 && KATA_UMUM.has(w.toLowerCase()))
    if (i > 0) n = kata.slice(0, i).join(' ')
  }
  for (const [pola, alias] of ALIAS_NAMA_PRODUK) if (pola.test(n)) return alias
  return rapikanHuruf(n)
}

export function kunciNama(sku: string | null | undefined, nama?: string | null): string {
  const n = namaPendek(nama)
  return n === '—' ? kunciProduk(sku, nama) : n.toLowerCase()
}

export function labelProduk(nama: (string | null | undefined)[]): string {
  const hitung = new Map<string, number>()
  for (const n of nama) { const v = (n ?? '').trim(); if (v) hitung.set(v, (hitung.get(v) ?? 0) + 1) }
  const terbanyak = [...hitung.entries()].sort((a, b) => b[1] - a[1])[0]?.[0]
  return terbanyak ? namaPendek(terbanyak) : '—'
}
