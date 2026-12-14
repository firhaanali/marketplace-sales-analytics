/** Everything that makes the frontend one particular shop's (a sample shop in this public version) (backend copy: backend/config/profil.py).
 *  Static files carry the brand too and change with it: index.html, public/manifest.webmanifest, public/sw.js and
 *  the images in public/ (logo-mark.png, icons). */
export const NAMA_TOKO = "Toko Contoh"
export const SUBJUDUL = 'Marketplace Sales Analytics'

/** Brand word at the start of listing titles: "TOKO CONTOH Freesia | Dress" -> "Freesia". */
export const POLA_MEREK = /^toko\s*contoh\s*/i

/** Listing titles that do not start with the model name, mapped to the name the shop uses. */
export const ALIAS_NAMA_PRODUK: [RegExp, string][] = [
  [/^special set/i, 'Teratai'], [/^hana midi/i, 'Hosta Midi'], [/^3 in 1 highwaist kulot/i, 'Kulot 3in1'],
  [/^tunik armey/i, 'Tunik Armey'], [/^kemeja cewek lengan kriwul/i, 'Kemeja Kriwul'], [/^kulot wanita crinkle/i, 'Kulot Crinkle'],
  [/^!\s*calla, daisy, erica/i, 'Calla Daisy Erica'], [/^rok bluebell/i, 'Rok Bluebell'],
]
