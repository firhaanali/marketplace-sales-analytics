"""Asisten dashboard: tanya jawab yang membaca (tahap 1) + usulan aksi yang dijalankan setelah disetujui (tahap 2).

Kode memilih topik dari kata kunci pertanyaan, mengumpulkan fakta agregat dari fungsi yang sudah
ada (tanpa data pembeli), lalu LLM merangkum fakta itu. Angka dihitung kode, bukan model; asisten
tidak punya alat untuk menulis ke toko atau DB.

Tahap 2: usulan aksi DIHITUNG KODE (produsen usulan yang sama dengan jalur Telegram), bukan dipilih LLM.
Setujui = superadmin mengonfirmasi angka persis di layar (sidik payload); eksekutor menghitung ulang
semua gerbang (HPP, data basi, promo) sebelum menulis ke toko lalu membaca ulang hasilnya.
"""
from __future__ import annotations

import json
import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from services import llm
from config import profil

SISTEM = (
    f"Anda asisten bisnis {profil.JENIS_TOKO} {profil.NAMA_TOKO} (TikTok Shop, Shopee, Lazada). Jawab dalam Bahasa Indonesia, "
    "singkat dan langsung. Gunakan HANYA angka di FAKTA; jangan menghitung ulang atau mengarang. Jika fakta "
    "tidak memuat jawabannya, katakan belum ada datanya dan sebut halaman dashboard yang relevan. Anda hanya "
    "membaca: jangan mengaku sudah mengubah harga, stok, atau data apa pun. Untuk stok, 'kanal_dikurangi_gudang' "
    "bernilai negatif bila kanal menampilkan stok LEBIH SEDIKIT dari hitungan gudang, positif bila lebih banyak; "
    "jelaskan arti angka itu dalam jawaban. Untuk laba, pakai 'arti_kolom' untuk memberi nama angka dengan benar "
    "(mis. 'omzet' = Net Sales di dashboard) dan sebut bila datanya masih sementara karena pesanan menunggu dana. "
    "Tulis jawaban sebagai teks sederhana: paragraf pendek, daftar bila perlu, tabel hanya untuk perbandingan. "
    "Jangan memakai tanda pisah panjang (— atau –), garis horizontal (---), atau emoji; pakai koma, titik dua, atau kalimat baru.")

TOPIK = {
    "laba": ("laba", "untung", "rugi", "omzet", "penjualan", "margin", "profit", "pendapatan"),
    "stok": ("stok", "gudang", "timpang", "oversell", "habis", "restock", "kanal", "sku"),
    "restock": ("restock", "beli lagi", "kulakan", "produksi", "cepat habis", "laris", "terlaris", "paling laku"),
    "retur": ("retur", "kembali", "refund", "pengembalian", "kerugian retur"),
    "iklan": ("iklan", "ads", "gmv max", "biaya iklan", "roas", "promosi berbayar"),
    "aksi": ("usul", "aksi", "harus saya lakukan", "apa yang perlu", "naikkan harga", "harga rugi", "jual rugi",
             "di bawah impas", "saran"),
    "bayangan": ("bayangan", "akurasi", "bigseller", "selisih", "siap", "migrasi", "peralihan"),
    "agenda": ("agenda", "prioritas", "dikerjakan", "ngapain", "kerjakan apa", "hari ini apa", "harus apa"),
    "hasil": ("hasil aksi", "berhasil", "efek", "dampak", "ngaruh", "pengaruh", "hasilnya", "evaluasi"),
}


def bersihkan(teks: str) -> str:
    """Hilangkan pemisah bergaya mesin: tanda pisah panjang/sedang dan garis horizontal. Tanda hubung di
    nama SKU dan garis pemisah tabel tidak disentuh."""
    teks = re.sub(r"^\s*-{3,}\s*$\n?", "", teks, flags=re.M)
    teks = re.sub(r"\s+[—–]\s+", ", ", teks)
    return teks.replace("—", ", ").replace("–", "-").strip()


def pilih_topik(pertanyaan: str) -> list[str]:
    q = pertanyaan.lower()
    dipilih = [t for t, kata in TOPIK.items() if any(k in q for k in kata)]
    # "aksi", "hasil" and "agenda" call marketplace APIs (slower); only when asked for, never as a catch-all.
    return dipilih or [t for t in TOPIK if t not in ("aksi", "hasil", "agenda")]


def _skalar(d: dict) -> dict:
    return {k: v for k, v in d.items() if isinstance(v, (int, float, str, bool)) or v is None}


ARTI_LABA = {
    "omzet": "total penjualan semua pesanan sah bulan itu; di dashboard dan Laporan Profit disebut 'Net Sales'",
    "total_net_sales": "penjualan HANYA pesanan yang sudah cair (lebih kecil dari omzet selama banyak yang menunggu dana)",
    "total_laba_bersih": "laba bersih per SKU dari pesanan yang sudah cair, setelah fee dan HPP",
    "total_hpp": "modal barang dari pesanan cair",
    "total_pending": "jumlah pesanan yang masih menunggu dana",
    "total_order": "jumlah pesanan cair",
    "margin_avg": "margin rata-rata laba bersih per SKU (persen)",
    "total_expense": "pengeluaran operasional (gaji, dll) yang sudah jatuh tempo",
}


def _bulan_ini() -> str:
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) + timedelta(hours=7)).strftime("%Y-%m")


async def _laba(db: AsyncSession) -> dict:
    from api.report_profit import get_profit_summary
    bulan = _bulan_ini()

    async def ringkas(bulan_, mp):
        return _skalar(await get_profit_summary(bulan=bulan_, marketplace=mp, include_fake=False, db=db))

    hasil = {"bulan_ini": bulan, "total_bulan_ini": await ringkas(bulan, None), "per_marketplace_bulan_ini": {}}
    for mp in ("tiktok", "shopee", "lazada"):
        hasil["per_marketplace_bulan_ini"][mp] = await ringkas(bulan, mp)
    hasil["seluruh_riwayat"] = await ringkas(None, None)
    hasil["arti_kolom"] = ARTI_LABA
    return hasil


async def _restock(db: AsyncSession) -> dict:
    from services.restock_engine import compute_restock
    h = await compute_restock(db, include_all=False)
    kolom = ("canonical_sku", "product_name", "stock", "qty_mo", "days_left", "reorder_qty", "urgency")
    return {"jumlah_perlu_restock": h.get("total"), "per_urgensi": h.get("by_urgency"),
            "teratas": [{k: r.get(k) for k in kolom} for r in h.get("items", [])[:15]],
            "catatan": "qty_mo = terjual per 30 hari; days_left = sisa hari stok; urut paling mendesak"}


async def _stok(db: AsyncSession) -> dict:
    from services.stok_gudang import muat_produk
    h = await muat_produk(db, None, "beda_kanal", 1, 50)
    sku = []
    for p in h.get("produk", []):
        for s in p.get("sku", []):
            if s.get("beda_kanal"):
                sku.append({"sku": s["seller_sku"], "tersedia_gudang": s["gudang"].get("tersedia"),
                            "kanal_dikurangi_gudang": s["beda_kanal"]})
    return {"ringkasan": h.get("ringkasan"), "sku_beda_kanal": sku[:20]}


async def _retur(db: AsyncSession) -> dict:
    per = (await db.execute(text("""
        SELECT bulan, marketplace, COUNT(*) AS jumlah, ROUND(SUM(kerugian_total)) AS kerugian
        FROM return_losses GROUP BY bulan, marketplace
        ORDER BY bulan DESC, marketplace LIMIT 18"""))).all()
    sku = (await db.execute(text("""
        SELECT seller_sku, COUNT(*) AS jumlah, ROUND(SUM(kerugian_total)) AS kerugian
        FROM return_losses
        WHERE bulan >= to_char((now() AT TIME ZONE 'Asia/Jakarta') - interval '2 months', 'YYYY-MM')
        GROUP BY seller_sku ORDER BY SUM(kerugian_total) DESC LIMIT 10"""))).all()
    return {"per_bulan_marketplace": [{"bulan": r.bulan, "marketplace": r.marketplace, "jumlah_retur": r.jumlah,
                                       "kerugian_rp": int(r.kerugian or 0)} for r in per],
            "sku_kerugian_terbesar_3_bulan": [{"sku": r.seller_sku, "jumlah_retur": r.jumlah,
                                               "kerugian_rp": int(r.kerugian or 0)} for r in sku],
            "catatan": "kerugian_rp = refund + fee yang tidak dikembalikan marketplace; data retur sering terlambat satu bulan settlement"}


async def _iklan(db: AsyncSession) -> dict:
    rows = (await db.execute(text("""
        SELECT bulan, marketplace, tipe, SUM(jumlah) AS n, ROUND(ABS(SUM(total_amount))) AS biaya
        FROM ads_cost GROUP BY bulan, marketplace, tipe
        ORDER BY bulan DESC, marketplace LIMIT 24"""))).all()
    return {"biaya_iklan": [{"bulan": r.bulan, "marketplace": r.marketplace, "tipe": r.tipe,
                             "transaksi": int(r.n or 0), "biaya_rp": int(r.biaya or 0)} for r in rows],
            "catatan": "baru mencakup biaya iklan yang tercatat dari settlement (mis. GMV Max TikTok); iklan di luar settlement belum ada"}


async def _bayangan(db: AsyncSession) -> dict:
    from services.stok_bayangan import ringkasan
    try:
        return await ringkasan(db, 14)
    except Exception:  # noqa: BLE001 — migrasi 064 belum terpasang
        return {"catatan": "mode bayangan belum ada datanya"}


async def usulan_aksi(db: AsyncSession) -> dict:
    from services import aksi_harga_shopee
    h = await aksi_harga_shopee.usulkan_dari_peluang(db, maks=3, pratinjau=True)
    usulan = [{"marketplace": "shopee", "jenis": aksi_harga_shopee.JENIS, "seller_sku": u["seller_sku"],
               "nama": u.get("nama"), "ringkasan": u["ringkasan"], "sidik": u["sidik"],
               "model": [{k: m[k] for k in ("seller_sku", "dari", "ke", "hpp")} for m in u["payload"]["models"]]}
              for u in h.get("dibuat", [])]
    return {"usulan": usulan, "dilewati": h.get("dilewati", [])[:10]}


def _fakta_aksi(h: dict) -> dict:
    return {"usulan_siap_disetujui": [u["ringkasan"] for u in h["usulan"]],
            "tidak_diusulkan": h["dilewati"],
            "catatan": "usulan hanya berjalan bila pemilik menekan Setujui di bawah jawaban; jangan bilang sudah diubah"}


async def setujui(db: AsyncSession, marketplace: str, seller_sku: str, sidik: str, oleh: str) -> dict:
    """Jalankan SATU usulan yang dilihat pemilik. Ditolak bila angka sekarang beda dari yang di layar."""
    from services import aksi_harga_shopee
    from services import aksi_usulan as au
    if marketplace != "shopee":
        return {"status": "ditolak", "pesan": "Marketplace ini belum punya usulan aksi."}
    h = await aksi_harga_shopee.usulkan_dari_peluang(db, maks=1, pratinjau=True, hanya_sku=seller_sku)
    u = next((x for x in h.get("dibuat", []) if x["seller_sku"] == seller_sku), None)
    if u is None:
        alasan = next((d["alasan"] for d in h.get("dilewati", []) if d.get("seller_sku") == seller_sku), None)
        return {"status": "ditolak", "pesan": f"Usulan tidak lagi berlaku{': ' + alasan if alasan else ''}."}
    if u["sidik"] != sidik:
        return {"status": "berubah", "pesan": "Angka sudah berubah sejak ditampilkan. Tanya ulang untuk usulan terbaru."}
    uid = await au.buat_usulan(db, jenis=aksi_harga_shopee.JENIS, payload=u["payload"], ringkasan=u["ringkasan"],
                               marketplace="shopee", shop_id=u["payload"]["shop_id"], ttl_menit=10)
    if uid is None:
        return {"status": "ditolak", "pesan": "Usulan yang sama sedang menunggu keputusan di Telegram."}
    diputuskan = await au.putuskan(db, uid, True, oleh)
    if diputuskan is None:
        return {"status": "ditolak", "pesan": "Usulan sudah diputuskan."}
    hasil = await au.jalankan(db, diputuskan)
    return {"status": hasil["status"], "usulan_id": uid, "hasil": hasil["hasil"]}


async def _hasil(db: AsyncSession) -> dict:
    from services.hasil_aksi import LABEL, muat
    h = await muat(db)
    ringkas = []
    for a in h["aksi"][:25]:
        x = {"jenis": a["jenis"], "marketplace": a["marketplace"], "tanggal": a["waktu"][:10],
             "hasil": "belum 14 hari" if a["jenis"] == "undangan" and a["verdict"] == "menunggu"
             else LABEL.get(a["verdict"], a["verdict"])}
        if a["jenis"] == "harga":
            x.update(produk=a["produk"], harga_dari=a.get("harga_dari"), harga_ke=a.get("harga_ke"),
                     pcs_sebelum=a["sebelum"]["pcs"], pcs_sesudah=a["sesudah"]["pcs"],
                     hari_sesudah=a["hari_sesudah"], lift_vs_toko=a.get("lift"))
        elif a["jenis"] == "undangan":
            x.update(kreator=a["kreator"], pcs_sesudah_diundang=a["sesudah"]["pcs"], hari_sesudah=a["hari_sesudah"])
        else:
            x.update(nama=a.get("nama"), produk=a.get("produk"), pcs_sebelum=(a.get("sebelum") or {}).get("pcs"),
                     pcs_sesudah=a["sesudah"]["pcs"], hari_sesudah=a["hari_sesudah"], lift_vs_toko=a.get("lift"))
        ringkas.append(x)
    return {"ringkasan_per_jenis": h["ringkasan"], "aksi_terbaru": ringkas,
            "catatan": "harga: pcs 14 hari sebelum vs sesudah perubahan, lift_vs_toko > 1,25 = naik melebihi tren toko, "
                       "< 0,8 = turun; undangan: pcs terjual kreator setelah diundang. Detail di Peluang > Hasil aksi."}


async def _agenda(db: AsyncSession) -> dict:
    from services.agenda_harian import LABEL_JENIS, susun
    a = await susun(db, fokus=False)
    return {"usulan_menunggu_persetujuan": [u["ringkasan"] for u in a["menunggu"]],
            "restock_mendesak": a["restock"],
            "usulan_pilihan_hari_ini": [{"usulan": p["ringkasan"], "rekam_jejak_jenis_ini": p["rekam"]} for p in a["dipilih"]],
            "jenis_ditahan": [{"jenis": LABEL_JENIS.get(d["jenis"], d["jenis"]), "berhasil": d["berhasil"], "gagal": d["gagal"]}
                              for d in a["ditahan"]],
            "hasil_baru_dinilai": a["baru_dinilai"], "kreator_undangan_menjual": a["undangan"]["menjual"],
            "catatan": "usulan pilihan dikirim ke Telegram pukul 08.00 WIB dengan tombol Setujui/Tolak; "
                       "jenis yang hasil sebelumnya buruk ditahan. Detail di Peluang > Agenda."}


_PENGUMPUL = {"agenda": _agenda, "hasil": _hasil, "laba": _laba, "stok": _stok, "restock": _restock, "retur": _retur, "iklan": _iklan,
              "bayangan": _bayangan}


SAPAAN = {"halo", "hai", "hi", "hello", "tes", "test", "p", "pagi", "siang", "sore", "malam"}
BANTUAN = ("Saya bisa menjawab dari data laba, stok, restock, retur, iklan, mode bayangan, hasil aksi, dan agenda "
           "hari ini, serta mengusulkan aksi yang bisa Anda setujui. Contoh: \"apa prioritas hari ini?\", "
           "\"ada usulan aksi?\", \"aksi mana yang berhasil?\", "
           "\"berapa laba TikTok bulan ini?\", \"produk apa yang perlu restock?\", \"apakah mode bayangan sudah siap?\"")


async def tanya(db: AsyncSession, pertanyaan: str) -> dict:
    if pertanyaan.lower().strip(" !.?,") in SAPAAN:
        return {"jawaban": BANTUAN, "topik": []}
    topik = pilih_topik(pertanyaan)
    fakta: dict = {}
    usulan = None
    for t in topik:
        try:
            if t == "aksi":
                h = await usulan_aksi(db)
                usulan, fakta[t] = h["usulan"], _fakta_aksi(h)
            else:
                fakta[t] = await _PENGUMPUL[t](db)
        except Exception as e:  # noqa: BLE001 — satu topik gagal tidak menggagalkan jawaban
            fakta[t] = {"galat": type(e).__name__}
    isi = f"PERTANYAAN: {pertanyaan}\n\nFAKTA (JSON):\n{json.dumps(fakta, ensure_ascii=False, default=str)[:12000]}"
    jawab = await llm.ringkas(SISTEM, isi, 900)
    if jawab is None:
        return {"jawaban": None, "topik": topik, "fakta": fakta, "usulan": usulan,
                "pesan": "Model bahasa belum tersedia (cek OPENROUTER_API_KEY). Fakta mentah ditampilkan."}
    return {"jawaban": bersihkan(jawab), "topik": topik, "usulan": usulan}
