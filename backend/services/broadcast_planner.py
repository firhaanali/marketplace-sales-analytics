"""
Perencana Broadcast TikTok — jadwal 7 hari + isi chat yang mengikuti promo aktif.

TikTok memberi 7 kuota program chat sekali-waktu per minggu, dan tiap grup
pembeli hanya boleh dikirimi sekali seminggu. Jadi rencana terbaik = 1 kirim
per hari dengan segmen yang berganti-ganti.

Jam kirim diturunkan dari waktu transaksi NYATA (clean_sales), bukan tebakan.
Pesan dikirim SEBELUM jam puncak — broadcast yang mendarat saat orang sudah
selesai belanja tidak ada gunanya.

Ketujuh templat "program sekali waktu" TikTok dipetakan satu per hari (lihat
SEGMEN_HARIAN) supaya tidak ada templat yang terlewat, dan namanya ditulis
persis seperti di Seller Center.

Judul & isi chat dirakit dari keadaan nyata toko (produk terlaris, produk yang
belum pernah laku, stok lama, flash sale terjadwal), sehingga berubah sendiri
tanpa perlu diedit manual.
"""
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import CleanSales
from services.merek import buang_merek
from config.profil import NAMA_TOKO

WIB = timezone(timedelta(hours=7))

HARI_ID = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]

# Batas keras TikTok Seller Center
MAKS_JUDUL = 70
MAKS_ISI = 500

# Kirim sekian jam SEBELUM jam puncak transaksi.
JEDA_SEBELUM_PUNCAK = 1

# Jendela kirim broadcast TikTok 10.00-20.00 WIB; jam kirim terakhir 19:00.
KIRIM_JAM_MULAI = 10
KIRIM_JAM_TERAKHIR = 19

# Tujuh templat "program sekali waktu" TikTok, dipetakan SATU per hari supaya
# ketujuh kuota mingguan terpakai dan tidak ada templat yang terlewat.
# Nama templat ditulis PERSIS seperti di Seller Center agar tinggal dicocokkan.
#
# Penempatan mengikuti keramaian transaksi (Selasa 328 > Jumat 309 > Kamis 279
# > Sabtu 266 > Minggu 217 > Rabu 229 > Senin 177): templat berkonversi tinggi
# ditaruh di hari teramai, yang tidak menjual (minta ulasan) di hari tersepi.
SEGMEN_HARIAN: dict[int, dict] = {
    1: {  # Senin — paling sepi, pakai untuk yang tidak menjual
        "key": "minta_ulasan",
        "template": "Minta ulasan dan testimoni",
        "segmen": "Pembeli selesai",
        "catatan": "Ulasan bagus menaikkan konversi dan menjaga rating toko.",
    },
    2: {  # Selasa — teramai, beri templat berkonversi tertinggi
        "key": "pembeli_lama",
        "template": "Dorong pembeli untuk membeli lagi",
        "segmen": "Pembeli aktif",
        "catatan": "TikTok menandai templat ini 'Konversi tinggi': pembelinya sudah percaya.",
    },
    3: {
        "key": "produk_baru",
        "template": "Umumkan peluncuran produk baru",
        "segmen": "Semua pembeli",
        "catatan": "Untuk produk yang belum pernah terjual. Perkenalkan, jangan didiskon.",
    },
    4: {
        "key": "win_back",
        "template": "Tarik minat pembeli yang sudah lama tidak berbelanja",
        "segmen": "Pembeli nonaktif",
        "catatan": "Butuh alasan untuk kembali. Voucher pelanggan lama disebut bila sedang aktif.",
    },
    5: {  # Jumat — ramai & dekat akhir pekan, cocok untuk promo
        "key": "flash_sale",
        "template": "Promosikan LIVE, penjualan, dan campaign",
        "segmen": "Semua pembeli",
        "catatan": "Sebut jam mulainya. Cocok juga untuk stok lama yang didiskon.",
    },
    6: {
        "key": "produk_terlaris",
        "template": "Bagikan info produk terlaris",
        "segmen": "Pengikut",
        "catatan": "Sebut yang paling banyak dipesan. Pembeli lebih percaya pilihan orang lain.",
    },
    7: {  # Minggu — puncak pagi, pembaca santai
        "key": "dorong_follower",
        "template": "Dorong pengikut untuk membeli",
        "segmen": "Pengikut belum belanja",
        "catatan": "Untuk pembelian pertama. Voucher pelanggan baru disebut bila sedang aktif.",
    },
}


async def _jam_per_hari(db: AsyncSession, hari_data: int = 180) -> dict:
    rows = (await db.execute(text("""
      select extract(isodow from paid_time at time zone 'Asia/Jakarta')::int hari,
             extract(hour  from paid_time at time zone 'Asia/Jakarta')::int jam,
             count(*) n
      from clean_sales
      where marketplace = 'tiktok'
        and coalesce(is_fake_order, false) = false
        and paid_time >= now() - make_interval(days => :hari)
      group by 1, 2
    """), {"hari": hari_data})).all()

    grid: dict[int, dict[int, int]] = {d: {j: 0 for j in range(24)} for d in range(1, 8)}
    for hari, jam, n in rows:
        grid[hari][jam] = n
    return grid


async def _produk_terlaris(db: AsyncSession, limit: int = 3) -> list[str]:
    rows = (await db.execute(
        select(CleanSales.product_name, func.sum(CleanSales.quantity).label("q"))
        .where(
            CleanSales.marketplace == "tiktok",
            CleanSales.is_fake_order.isnot(True),
            CleanSales.paid_time >= datetime.now(timezone.utc) - timedelta(days=30),
        )
        .group_by(CleanSales.product_name)
        .order_by(func.sum(CleanSales.quantity).desc())
        .limit(limit)
    )).all()
    return [_nama_pendek(r.product_name) for r in rows if r.product_name]


def _nama_pendek(nama: str | None) -> str:
    if not nama:
        return ""
    inti = buang_merek(nama)
    dalam_kutip = re.search(r'["“]([^"”]+)["”]', inti)
    if dalam_kutip:
        return dalam_kutip.group(1).strip()
    return inti.split("|")[0].strip() or nama[:20]


async def _flash_besok(db: AsyncSession) -> dict | None:
    besok = (datetime.now(WIB) + timedelta(days=1)).date()
    row = (await db.execute(text("""
      select nama, mulai_at, berakhir_at,
             jsonb_array_length(coalesce(synced_products, '[]'::jsonb)) n_produk
      from promotions
      where marketplace = 'tiktok'
        and (mulai_at at time zone 'Asia/Jakarta')::date = :besok
      order by mulai_at limit 1
    """), {"besok": besok})).first()
    if not row:
        return None
    return {
        "nama": row.nama,
        "tanggal": besok.isoformat(),
        "mulai": row.mulai_at.astimezone(WIB).strftime("%H:%M"),
        "n_produk": row.n_produk,
    }


async def _stok_lama(db: AsyncSession, limit: int = 2) -> list[str]:
    rows = (await db.execute(text("""
      select distinct t.product_name
      from tiktok_stock_snapshot t
      where t.status = 'ACTIVATE' and t.stock_qty > 0
        and exists (
          select 1 from clean_sales cs
          where cs.tiktok_product_id = t.tiktok_product_id
            and coalesce(cs.is_fake_order, false) = false)
        and not exists (
          select 1 from clean_sales cs
          where cs.tiktok_product_id = t.tiktok_product_id
            and cs.paid_time >= now() - interval '90 days'
            and coalesce(cs.is_fake_order, false) = false)
      limit :limit
    """), {"limit": limit})).all()
    return [_nama_pendek(r.product_name) for r in rows if r.product_name]


async def _produk_baru(db: AsyncSession, limit: int = 3) -> list[str]:
    """Aktif tapi BELUM PERNAH terjual — inilah yang layak 'diluncurkan'.

    Dibedakan dari stok lama: produk yang belum pernah laku butuh diperkenalkan,
    bukan didiskon. Mendiskon barang yang belum dikenal hanya membakar margin.
    """
    rows = (await db.execute(text("""
      select distinct t.product_name
      from tiktok_stock_snapshot t
      where t.status = 'ACTIVATE' and t.stock_qty > 0
        and not exists (
          select 1 from clean_sales cs
          where cs.tiktok_product_id = t.tiktok_product_id
            and coalesce(cs.is_fake_order, false) = false)
      limit :limit
    """), {"limit": limit})).all()
    return [_nama_pendek(r.product_name) for r in rows if r.product_name]


def _potong(teks: str, maks: int) -> str:
    teks = " ".join(teks.split())
    if len(teks) <= maks:
        return teks
    return teks[:maks].rsplit(" ", 1)[0].rstrip(",.–-") + "…"


def _rupiah(n: float) -> str:
    return f"Rp{int(n):,}".replace(",", ".")


def _voucher(konteks: dict, alat: str) -> str | None:
    """'voucher Rp4.000 (min. belanja Rp220.000)' for an active TikTok voucher of this kind on the send date.
    A broadcast never promises a voucher the shop does not have."""
    tgl = konteks.get("tanggal")
    for v in (konteks.get("voucher") or {}).get(alat) or []:
        if tgl and not (v["mulai"] <= tgl < v["sampai"]):
            continue
        potongan = _rupiah(v["nominal"]) if v.get("nominal") else f"{v['pct']:g}%" if v.get("pct") else None
        if potongan:
            return (f"voucher {potongan}" + (" untuk produk tertentu" if v.get("tertentu") else "")
                    + (f" (min. belanja {_rupiah(v['min'])})" if v.get("min") else ""))
    return None


# Buyer-facing text, written the way a shop admin types a chat: short sentences, no long dashes, no stacked
# "buruan/cek sekarang" calls, no claims the app has not counted (stock running out, fabric quality). Emoji ok.
def _rakit_isi(key: str, konteks: dict) -> tuple[str, str]:
    laris = konteks.get("terlaris") or []
    lama = konteks.get("stok_lama") or []
    baru = konteks.get("produk_baru") or []
    flash = konteks.get("flash")
    nama1 = laris[0] if laris else "koleksi favorit kami"
    daftar = ", ".join(laris[:3]) if laris else "koleksi terbaru kami"

    if key == "pembeli_lama":
        judul = f"{nama1} lagi banyak yang cari, Kak"
        isi = (f"Halo Kak, makasih sudah pernah belanja di {NAMA_TOKO} 🤍 "
               f"Bulan ini yang paling banyak dipesan: {daftar}. ")
        v = _voucher(konteks, "pembeli_berulang")
        isi += (f"Buat pelanggan lama ada {v}, bisa dipakai kalau mau belanja lagi." if v
                else "Kalau ada warna yang Kakak incar, bisa langsung dicek di halaman produknya.")

    elif key == "win_back":
        judul = "Kak, sudah lama nggak mampir 👋"
        isi = f"Halo Kak, apa kabar? 🤍 Di {NAMA_TOKO} sekarang yang lagi banyak dipesan: {daftar}. "
        v = _voucher(konteks, "pembeli_berulang")
        isi += (f"Kalau mau belanja lagi, ada {v} khusus pelanggan lama." if v
                else "Mampir lihat-lihat dulu ya, siapa tahu ada yang pas.")

    elif key == "produk_terlaris":
        judul = f"Paling laris bulan ini: {nama1} ⭐"
        isi = (f"Kak, ini yang paling banyak dipesan bulan ini: {daftar}. "
               "Ukuran dan warna yang masih ada bisa dicek di halaman produknya.")

    elif key == "flash_sale":
        # Hanya janjikan flash sale kalau jadwalnya memang sudah ada untuk hari itu. Flash sale dibuat scheduler
        # tiap malam untuk H+1, jadi hari yang lebih jauh belum diketahui: pakai kalimat umum, jangan mengarang.
        if flash and konteks.get("tanggal") == flash.get("tanggal"):
            judul = f"Flash sale hari ini jam {flash['mulai']} ⚡"
            isi = (f"Kak, hari ini jam {flash['mulai']} WIB ada flash sale untuk {flash['n_produk']} produk, "
                   f"termasuk {daftar}. Harganya cuma berlaku selama sesi flash sale, jadi pasang pengingat dulu "
                   "biar nggak kelewatan.")
        else:
            sorot = ", ".join(lama[:2]) if lama else daftar
            judul = "Ada harga spesial minggu ini ⚡"
            isi = f"Kak, minggu ini ada harga spesial untuk {sorot}. Harganya bisa dicek langsung di halaman produk ya."

    elif key == "dorong_follower":
        judul = f"Makasih sudah follow {NAMA_TOKO} 🎁"
        v = _voucher(konteks, "pelanggan_baru")
        isi = ("Halo Kak, makasih sudah follow 🤍 "
               + (f"Buat belanja pertama di {NAMA_TOKO} ada {v}. Yang paling banyak dipesan sekarang: {nama1}." if v
                  else f"Kalau bingung mulai dari mana, yang paling banyak dipesan sekarang: {daftar}."))

    elif key == "produk_baru":
        # Produk yang belum pernah laku: perkenalkan, jangan diskon. Mendiskon
        # barang yang belum dikenal hanya membakar margin tanpa alasan.
        if baru:
            judul = f"Baru masuk: {baru[0]} ✨"
            isi = (f"Kak, ada model baru di {NAMA_TOKO}: {', '.join(baru[:3])}. "
                   "Foto dan tabel ukurannya sudah ada di halaman produk, silakan dilihat dulu.")
        else:
            judul = f"Koleksi terbaru {NAMA_TOKO} ✨"
            isi = f"Kak, koleksi terbaru kami sudah bisa dibeli. Yang paling banyak dipesan bulan ini: {daftar}."

    else:
        judul = "Gimana pesanannya, Kak? 🤍"
        isi = ("Halo Kak, semoga pesanannya sudah sampai dan pas ya 🤍 "
               "Kalau berkenan, boleh minta ulasan dan foto di halaman produk? "
               "Itu sangat membantu pembeli lain yang masih ragu. Makasih banyak, Kak.")

    return _potong(judul, MAKS_JUDUL), _potong(isi, MAKS_ISI)


async def _voucher_aktif(db: AsyncSession) -> dict[str, list[dict]]:
    """Active TikTok vouchers by kind (voucher_rekomendasi.alat_voucher), with the dates they can be used."""
    from services.voucher_rekomendasi import alat_voucher
    rows = (await db.execute(text("""
      select nama, diskon_pct, diskon_nominal, min_belanja, mulai_at, berakhir_at,
             jsonb_array_length(coalesce(synced_products, '[]'::jsonb)) > 0 tertentu from promotions
      where tipe = 'voucher' and marketplace = 'tiktok' and is_active and berakhir_at > now()
      order by berakhir_at desc
    """))).all()
    hasil: dict[str, list[dict]] = {}
    for r in rows:
        if "_smar" in (r.nama or "").lower():
            continue
        hasil.setdefault(alat_voucher("tiktok", r.nama), []).append({
            "pct": float(r.diskon_pct) if r.diskon_pct else None,
            "nominal": float(r.diskon_nominal) if r.diskon_nominal else None,
            "min": float(r.min_belanja) if r.min_belanja else None,
            "tertentu": bool(r.tertentu),
            # Usable on a send date when it started by then and runs at least until the next day.
            "mulai": r.mulai_at.astimezone(WIB).date().isoformat(),
            "sampai": (r.berakhir_at.astimezone(WIB).date() - timedelta(days=1)).isoformat(),
        })
    return hasil


async def susun_rencana(db: AsyncSession, hari_data: int = 180) -> dict:
    grid = await _jam_per_hari(db, hari_data)
    konteks = {
        "terlaris": await _produk_terlaris(db),
        "stok_lama": await _stok_lama(db),
        "produk_baru": await _produk_baru(db),
        "flash": await _flash_besok(db),
        "voucher": await _voucher_aktif(db),
    }

    total_jam = {j: sum(grid[d][j] for d in range(1, 8)) for j in range(24)}
    total_hari = {d: sum(grid[d].values()) for d in range(1, 8)}

    sekarang = datetime.now(WIB)
    rencana = []
    for i in range(7):
        tgl = sekarang.date() + timedelta(days=i)
        dow = tgl.isoweekday()

        # Jam puncak hari itu; abaikan dini hari (00-05) yang volumenya kecil
        # tapi bisa menang karena kebetulan.
        jam_puncak = max(range(6, 24), key=lambda j: grid[dow][j])
        jam_kirim = min(KIRIM_JAM_TERAKHIR, max(KIRIM_JAM_MULAI, jam_puncak - JEDA_SEBELUM_PUNCAK))

        seg = SEGMEN_HARIAN[dow]
        judul, isi = _rakit_isi(seg["key"], {**konteks, "tanggal": tgl.isoformat()})
        rencana.append({
            "tanggal": tgl.isoformat(),
            "hari": HARI_ID[dow - 1],
            "jam_kirim": f"{jam_kirim:02d}:00",
            "jam_puncak": f"{jam_puncak:02d}:00",
            "order_hari_ini": total_hari[dow],
            **{k: seg[k] for k in ("key", "template", "segmen", "catatan")},
            "judul": judul,
            "isi": isi,
        })

    return {
        "rencana": rencana,
        "histogram_jam": [{"jam": j, "order": total_jam[j]} for j in range(24)],
        "histogram_hari": [
            {"hari": HARI_ID[d - 1], "order": total_hari[d]} for d in range(1, 8)
        ],
        "konteks": {
            "terlaris": konteks["terlaris"],
            "stok_lama": konteks["stok_lama"],
            "produk_baru": konteks["produk_baru"],
            "flash_besok": konteks["flash"],
        },
        "hari_data": hari_data,
    }
