"""Rekomendasi voucher per marketplace & per ALAT voucher di Seller Center, dari laba nyata —
baca-saja, tidak menulis ke toko.

Voucher TikTok tidak bisa diubah lewat API (hanya baca), jadi keluaran ini adalah
skema untuk diterapkan manual di Seller Center. Semua angka diturunkan dari
pesanan LUNAS 90 hari: harga laku, HPP, dan rasio uang masuk per produk.

    laba/unit di voucher v = harga × (1 − v) × rasio_cair − HPP
    v_maks                 = 1 − HPP / (harga × (rasio_cair − MARGIN_MIN))
                             → laba tetap ≥ MARGIN_MIN dari net sales setelah voucher

Harga laku sudah memuat diskon yang berjalan, jadi voucher ini tambahan di atasnya.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from statistics import median

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

MARGIN_MIN = 0.10          # laba minimum dari net sales setelah voucher
RIWAYAT_HARI = 90
MIN_UNIT = 8               # produk dengan penjualan lebih sedikit tidak dinilai
TIER_ATAS, TIER_BAWAH = 200_000, 100_000
LARIS_PER_30HARI, LAMBAT_PER_30HARI = 15, 5
ANGGARAN_MAKS_LABA = 0.15  # biaya voucher maksimum terhadap laba produk yang diikutkan
PEMAKAIAN = 0.5            # perkiraan porsi pembeli segmen yang benar-benar memakai voucher

# bagian dari v_maks yang dipakai per segmen: pembeli baru dibayar lebih besar
# (akuisisi, ada peluang beli ulang), voucher umum paling kecil (dinikmati semua)
SEGMEN = {
    "baru":     {"bagian": 0.70, "batas_per_pembeli": 1, "min_belanja_x": 1.00,
                 "keterangan": "Pembeli pertama kali di toko"},
    "berulang": {"bagian": 0.50, "batas_per_pembeli": 2, "min_belanja_x": 1.50,
                 "keterangan": "Pembeli yang sudah pernah beli, min. belanja lebih tinggi agar keranjang naik"},
    "umum":     {"bagian": 0.35, "batas_per_pembeli": 1, "min_belanja_x": 1.25,
                 "keterangan": "Semua pembeli (voucher toko)"},
}
# plafon % per tier harga — produk murah: nominal kecil sudah terasa, produk mahal: % kecil sudah besar
PLAFON = {
    "premium":  {"baru": 5.0, "berulang": 4.0, "umum": 3.0},
    "menengah": {"baru": 6.0, "berulang": 5.0, "umum": 4.0},
    "hemat":    {"baru": 5.0, "berulang": 4.0, "umum": 3.0},
}
# produk laris tidak butuh dorongan; yang lambat dan masih untung didorong penuh
FAKTOR_PERAN = {"laris": 0.5, "normal": 0.8, "lambat": 1.0, "rugi": 0.0, "habis": 0.0}
# Rasio uang cair cadangan bila marketplace belum punya pesanan lunas (≈ 1 − fee rata-rata).
RASIO_CADANGAN = {"tiktok": 0.79, "shopee": 0.88, "lazada": 0.83}
TIER_LABEL = {"premium": "Premium (≥ Rp200 rb)", "menengah": "Menengah (Rp100–199 rb)", "hemat": "Hemat (< Rp100 rb)"}

# Alat voucher yang ada di Seller Center tiap marketplace (nama seperti di layar).
# sasaran: baru / berulang / umum → angka per tier harga dari skema segmen itu;
# pemicu → satu angka aman untuk seluruh toko (voucher kecil untuk memicu aksi);
# platform → dibuat/diatur platform, hanya dipantau.
# kata: pencocok nama voucher aktif → alat (urutan penting, yang pertama cocok menang).
ALAT: dict[str, list[dict]] = {
    "tiktok": [
        {"kode": "pelanggan_baru", "nama": "Voucher pelanggan baru", "sasaran": "baru", "kata": ["baru"],
         "untuk": "Pembeli yang belum pernah membeli dari toko"},
        {"kode": "pembeli_berulang", "nama": "Voucher pembeli berulang", "sasaran": "berulang", "kata": ["berulang"],
         "untuk": "Pembeli yang sudah beberapa kali membeli"},
        {"kode": "ulasan", "nama": "Voucher ulasan", "sasaran": "pemicu", "kata": ["ulasan"],
         "untuk": "Imbalan untuk pembeli yang memberi ulasan"},
        {"kode": "chat", "nama": "Voucher chat", "sasaran": "pemicu", "kata": ["chat"],
         "untuk": "Dikirim lewat pesan chat ke pembeli yang ragu"},
        {"kode": "kode_promo", "nama": "Kode promo", "sasaran": "pemicu", "kata": ["kode"],
         "untuk": "Dibagikan di TikTok & media sosial"},
        {"kode": "live", "nama": "Voucher LIVE", "sasaran": "pemicu", "kata": ["live"],
         "untuk": "Penonton siaran LIVE"},
        {"kode": "kreator", "nama": "Voucher Eksklusif Kreator", "sasaran": "pemicu", "kata": ["kreator", "creator"],
         "untuk": "Diklaim lewat kreator afiliasi tertentu"},
        {"kode": "voucher", "nama": "Voucher", "sasaran": "umum", "kata": [],
         "untuk": "Semua pembeli: seluruh toko atau produk tertentu"},
        {"kode": "super_growth", "nama": "Program Super Growth Xtra", "sasaran": "platform", "kata": [],
         "untuk": "Voucher buatan AI platform (nama berakhiran _smart)"},
    ],
    "shopee": [
        {"kode": "ikuti", "nama": "Hadiah Ikuti Toko", "sasaran": "pemicu", "kata": ["ikuti", "follow"],
         "untuk": "Pembeli yang baru mengikuti toko"},
        {"kode": "live", "nama": "Voucher Live", "sasaran": "pemicu", "kata": ["live"],
         "untuk": "Penonton Shopee Live"},
        {"kode": "produk", "nama": "Voucher Produk", "sasaran": "umum", "kata": ["produk"],
         "untuk": "Produk tertentu: tidak tampil di halaman toko, dibagikan lewat chat"},
        {"kode": "toko", "nama": "Voucher Toko", "sasaran": "umum", "kata": [],
         "untuk": "Semua produk: tampil di halaman toko"},
    ],
    "lazada": [
        {"kode": "pengikut", "nama": "Voucher Pengikut Toko", "sasaran": "baru", "kata": ["pengikut", "follower"],
         "untuk": "Hanya untuk pengikut baru toko"},
        {"kode": "flexi", "nama": "Flexi Combo", "sasaran": "umum", "kata": ["flexi", "combo"],
         "untuk": "Beli lebih banyak, diskon lebih besar"},
        {"kode": "toko", "nama": "Voucher Toko", "sasaran": "umum", "kata": [],
         "untuk": "Voucher penjual: seluruh toko atau produk tertentu"},
    ],
}


def alat_voucher(marketplace: str, nama: str) -> str:
    n = (nama or "").lower()
    daftar = ALAT.get(marketplace, [])
    for a in daftar:
        if a["kata"] and any(k in n for k in a["kata"]):
            return a["kode"]
    # Tanpa kata kunci = alat umum yang memang tak punya kata pencocok (Voucher / Voucher Toko).
    return next((a["kode"] for a in daftar if a["sasaran"] == "umum" and not a["kata"]), "umum")


def per_alat(marketplace: str, skema: list[dict], aktif: list[dict],
             sekarang: datetime | None = None) -> list[dict]:
    umum = [x for x in skema if x["segmen"] == "umum" and x["pct"] > 0]
    pemicu = min(umum, key=lambda x: x["nominal"]) if umum else None
    hasil = []
    for a in ALAT.get(marketplace, []):
        if a["sasaran"] in SEGMEN:
            saran = [x for x in skema if x["segmen"] == a["sasaran"]]
        elif a["sasaran"] == "pemicu" and pemicu:
            # Seluruh toko: aman untuk semua produk yang lolos skema umum di tier mana pun
            # (persennya = yang terkecil); produk lain harus dikecualikan saat membuat voucher.
            ikut = [n for x in umum for n in x["diikutkan"]]
            keluar = [d for x in skema if x["segmen"] == "umum" for d in x["dikeluarkan"] if d["produk"] not in ikut]
            saran = [{**pemicu, "tier_label": "Seluruh toko", "diikutkan": ikut, "dikeluarkan": keluar,
                      "batas_per_pembeli": 1,
                      "kuota_30hari": min(pemicu["kuota_30hari"], 20),
                      "biaya_maks": round(min(pemicu["kuota_30hari"], 20) * pemicu["nominal"])}]
        else:
            saran = []
        milik = [v for v in aktif if v.get("alat") == a["kode"]
                 or (a["kode"] == "super_growth" and v.get("smart"))]
        # Dinilai terhadap saran alatnya sendiri; di kartu Super Growth voucher yang sama
        # tampil lagi dengan penilaian itu (saran platform kosong → tidak dinilai ulang).
        for v in milik:
            if v.get("alat") == a["kode"] or "penilaian" not in v:
                v.update(nilai_voucher(v, saran, sekarang))
        entri = {**{k: a[k] for k in ("kode", "nama", "sasaran", "untuk")}, "saran": saran, "aktif": milik}
        entri["status"] = status_alat(entri)
        hasil.append(entri)
    return hasil


def ringkas(alat: list[dict], aktif: list[dict]) -> dict:
    per = {"belum_ada": 0, "perlu_diganti": 0, "perlu_diperbaiki": 0, "sesuai": 0, "tidak_disarankan": 0}
    for a in alat:
        if a["status"] in per:
            per[a["status"]] += 1
    nilai = {"sesuai": 0, "bisa_ditingkatkan": 0, "perlu_diperbaiki": 0}
    for v in aktif:
        nilai[v.get("penilaian", "sesuai")] += 1
    return {"alat": per, "voucher": nilai}


BERAKHIR_SEGERA_HARI = 7
MIN_BELANJA_TOLERANSI = 0.8   # min. belanja < 80% saran = terlalu rendah


def nilai_voucher(v: dict, saran: list[dict], sekarang: datetime | None = None) -> dict:
    catatan: list[dict] = []

    def catat(kode: str, tingkat: str, pesan: str, **lain):
        catatan.append({"kode": kode, "tingkat": tingkat, "pesan": pesan, **lain})

    layak = [x for x in saran if x.get("pct", 0) > 0]
    pct, batas = v.get("pct_efektif"), v.get("batas_aman_pct")
    if v.get("status") == "terlalu_besar":
        catat("terlalu_besar", "perbaiki",
              f"Potongan {pct:g}% melewati batas aman {batas:g}%, laba tersisa di bawah {MARGIN_MIN * 100:g}%")
    if not v.get("smart"):
        if v.get("tanpa_batas"):
            catat("tanpa_kuota", "perbaiki", "Tanpa kuota: biaya voucher tidak terbatas")
        ikut = [n for x in layak for n in x.get("diikutkan", [])]
        keluar = {d["produk"]: d["alasan"] for x in saran for d in x.get("dikeluarkan", [])
                  if d["produk"] not in ikut}
        punya = v.get("produk") or []
        berisiko = sorted(n for n in keluar if not punya or n in punya)
        if berisiko and layak:
            # Daftar produk voucher hanya terbaca untuk sebagian voucher (TikTok, bila API
            # memberinya). Tanpa daftar, voucher DIANGGAP seluruh toko — itu dugaan, jadi
            # hanya saran; dengan daftar, produk berisikonya pasti ikut → wajib diperbaiki.
            rincian = [{"produk": n, "alasan": keluar[n]} for n in berisiko]
            if punya:
                catat("produk_berisiko", "perbaiki",
                      f"{len(berisiko)} produk di voucher ini sebaiknya dikeluarkan "
                      "(rugi, stok habis, atau batas amannya lebih kecil)", produk=rincian)
            else:
                catat("produk_berisiko", "saran",
                      f"Bila berlaku untuk seluruh toko: kecualikan {len(berisiko)} produk "
                      "(rugi, stok habis, atau batas amannya lebih kecil)", produk=rincian)
        belum = [n for n in dict.fromkeys(ikut) if punya and n not in punya]
        if belum:
            catat("belum_diikutkan", "saran", f"{len(belum)} produk aman belum diikutkan", produk=belum)
        min_saran = min((x["min_belanja"] for x in layak if x.get("min_belanja")), default=None)
        min_kini = v.get("min_belanja") or 0
        # Flexi Combo triggers on item count, not basket value: a minimum spend does not apply to it.
        if min_saran and v.get("alat") != "flexi" and min_kini < min_saran * MIN_BELANJA_TOLERANSI:
            catat("min_belanja_rendah", "saran",
                  f"Min. belanja Rp{min_kini:,.0f} di bawah saran Rp{min_saran:,.0f}".replace(",", "."))
        if sekarang and v.get("berakhir_at"):
            try:
                sisa = (datetime.fromisoformat(v["berakhir_at"]) - sekarang).days
            except (TypeError, ValueError):
                sisa = None
            if sisa is not None and sisa <= BERAKHIR_SEGERA_HARI:
                catat("segera_berakhir", "saran", f"Berakhir {max(sisa, 0)} hari lagi, siapkan penggantinya")
    tingkat = {c["tingkat"] for c in catatan}
    penilaian = "perlu_diperbaiki" if "perbaiki" in tingkat else "bisa_ditingkatkan" if tingkat else "sesuai"
    return {"penilaian": penilaian, "catatan": catatan}


def status_alat(a: dict) -> str:
    if a["sasaran"] == "platform":
        return "platform"
    layak = any(x.get("pct", 0) > 0 for x in a["saran"])
    if not a["aktif"]:
        return "belum_ada" if layak else "tidak_disarankan"
    if not any(v.get("status") == "ok" for v in a["aktif"]):
        return "perlu_diganti" if layak else "perlu_diperbaiki"
    if any(v.get("penilaian") == "perlu_diperbaiki" for v in a["aktif"]):
        return "perlu_diperbaiki"
    return "sesuai"


def tier_harga(harga: float) -> str:
    return "premium" if harga >= TIER_ATAS else "menengah" if harga >= TIER_BAWAH else "hemat"


def peran(kecepatan: float, laba_unit: float, stok: int | None) -> str:
    if laba_unit <= 0:
        return "rugi"
    if stok is not None and stok <= 0:
        return "habis"
    return "laris" if kecepatan >= LARIS_PER_30HARI else "lambat" if kecepatan < LAMBAT_PER_30HARI else "normal"


def v_maks(harga: float, hpp: float, rasio: float) -> float:
    """Voucher terbesar (pecahan) yang masih menyisakan MARGIN_MIN. 0 bila sudah tak mungkin."""
    if harga <= 0 or rasio <= MARGIN_MIN:
        return 0.0
    return max(0.0, 1 - hpp / (harga * (rasio - MARGIN_MIN)))


def _turun(x: float, kelipatan: float) -> float:
    return math.floor(x / kelipatan + 1e-9) * kelipatan


def _naik(x: float, kelipatan: float) -> float:
    return math.ceil(x / kelipatan - 1e-9) * kelipatan


def pct_produk(vm: float, tier: str, segmen: str, p: str) -> float:
    """Persen voucher untuk satu produk × segmen; 0 = jangan diikutkan (di bawah 1% tak berarti)."""
    mentah = min(vm * 100 * SEGMEN[segmen]["bagian"] * FAKTOR_PERAN[p], PLAFON[tier][segmen])
    pct = _turun(mentah, 0.5)
    return pct if pct >= 1.0 else 0.0


def sasaran_alat(marketplace: str, kode: str | None) -> str | None:
    return next((a["sasaran"] for a in ALAT.get(marketplace, []) if a["kode"] == kode), None)


def jenis_voucher(nama: str) -> str:
    n = (nama or "").lower()
    if "baru" in n:
        return "baru"
    if "berulang" in n:
        return "berulang"
    if any(k in n for k in ("ulasan", "chat", "ikuti", "follower")):
        return "pemicu"
    return "umum"


def susun(produk: list[dict], pelanggan: dict, voucher_aktif: list[dict]) -> dict:
    baris = []
    for d in produk:
        laba_unit = d["harga"] * d["rasio"] - d["hpp"]
        vm = v_maks(d["harga"], d["hpp"], d["rasio"])
        tier = tier_harga(d["harga"])
        p = peran(d["kecepatan"], laba_unit, d.get("stok"))
        per_segmen = {}
        for s in SEGMEN:
            pct = pct_produk(vm, tier, s, p)
            per_segmen[s] = {
                "pct": pct,
                "nominal": _turun(d["harga"] * pct / 100, 500) if pct else 0,
                "laba_sisa_unit": round(d["harga"] * (1 - pct / 100) * d["rasio"] - d["hpp"]),
            }
        baris.append({**d, "tier": tier, "peran": p, "laba_unit": round(laba_unit),
                      "v_maks_pct": round(vm * 100, 1), "segmen": per_segmen})

    skema = []
    for tier in ("premium", "menengah", "hemat"):
        anggota = [b for b in baris if b["tier"] == tier]
        for s, cfg in SEGMEN.items():
            layak = [b for b in anggota if b["segmen"][s]["pct"] > 0]
            tak_layak = [{"produk": b["produk"], "alasan": _alasan(b)} for b in anggota if b not in layak]
            if not layak:
                skema.append({"tier": tier, "tier_label": TIER_LABEL[tier], "segmen": s, "pct": 0,
                              "diikutkan": [], "dikeluarkan": tak_layak})
                continue
            daftar = sorted(b["segmen"][s]["pct"] for b in layak)
            pct = _turun(daftar[max(0, math.ceil(len(daftar) * 0.25) - 1)], 0.5)  # persentil-25: aman untuk mayoritas
            ikut = [b for b in layak if b["segmen"][s]["pct"] >= pct]
            tak_layak += [{"produk": b["produk"], "alasan": f"batas aman produk ini {b['segmen'][s]['pct']:g}% < skema {pct:g}%"}
                          for b in layak if b not in ikut]
            harga_med = median(b["harga"] for b in ikut)
            nominal = max(500.0, _turun(harga_med * pct / 100, 500))
            laba_30 = sum(b.get("kecepatan_mp", b["kecepatan"]) * b["laba_unit"] for b in ikut)
            porsi = pelanggan.get("porsi_" + s, 0.4)
            kuota = _naik(sum(b.get("kecepatan_mp", b["kecepatan"]) for b in ikut) * porsi * PEMAKAIAN, 10)
            batas_kuota = _turun(ANGGARAN_MAKS_LABA * laba_30 / nominal, 10) if nominal else kuota
            # Kuota terkecil yang bisa dipasang = 10. Bila anggaran 15% laba tidak cukup untuk itu
            # (penjualan di marketplace ini masih tipis), kuota 10 tetap disarankan tetapi DITANDAI:
            # tiap pemakaian masih menyisakan MARGIN_MIN, hanya total biayanya melewati anggaran.
            melebihi = batas_kuota < 10
            kuota = 10.0 if melebihi else max(10.0, min(kuota, batas_kuota))
            biaya = kuota * nominal
            skema.append({
                "tier": tier, "tier_label": TIER_LABEL[tier], "segmen": s,
                "keterangan": cfg["keterangan"], "pct": pct, "nominal": nominal,
                "min_belanja": _naik(harga_med * cfg["min_belanja_x"], 10_000),
                "batas_per_pembeli": cfg["batas_per_pembeli"],
                "kuota_30hari": int(kuota), "biaya_maks": round(biaya),
                "porsi_laba_dipakai_pct": round(100 * biaya / laba_30, 1) if laba_30 > 0 else None,
                "melebihi_anggaran": melebihi,
                "diikutkan": [b["produk"] for b in sorted(ikut, key=lambda x: -x["unit"])],
                "dikeluarkan": tak_layak,
            })

    harga_med_semua = median([b["harga"] for b in baris]) if baris else 0
    terbesar = {s: max((x["pct"] for x in skema if x["segmen"] == s), default=0) for s in SEGMEN}
    batas_umum = terbesar["umum"]
    aktif = []
    for v in voucher_aktif:
        # Segmen dari ALAT-nya bila dikenali — sama dengan yang dipakai saat
        # MENYARANKAN; menebak dari nama membuat "Voucher Pengikut" dinilai
        # sebagai voucher umum dan saran sistem sendiri tercap terlalu besar.
        sasaran = v.get("sasaran")
        jenis = sasaran if sasaran in ("baru", "berulang", "umum", "pemicu") else jenis_voucher(v["nama"])
        pct = v.get("diskon_pct") or (100 * (v.get("diskon_nominal") or 0) / harga_med_semua if harga_med_semua else 0)
        aman = [b["v_maks_pct"] for b in baris if b["produk"] in v.get("produk", [])] or [None]
        batas = min(x for x in aman if x is not None) if any(x is not None for x in aman) else None
        acuan = batas if batas is not None else (terbesar.get(jenis if jenis in SEGMEN else "umum") or batas_umum)
        status = "terlalu_besar" if acuan and pct > acuan * 1.25 else "ok"
        aktif.append({**{k: v.get(k) for k in ("id", "nama", "diskon_pct", "diskon_nominal", "min_belanja",
                                               "kuota_penggunaan", "batas_klaim_per_user", "berakhir_at", "produk",
                                               "alat", "smart")},
                      "jenis": jenis, "pct_efektif": round(pct, 1), "batas_aman_pct": acuan, "status": status,
                      "tanpa_batas": not v.get("kuota_penggunaan")})
    ada = {a["jenis"] for a in aktif}
    return {"produk": sorted(baris, key=lambda b: -b["unit"]), "skema": skema, "voucher_aktif": aktif,
            "belum_ada": [s for s in SEGMEN if s not in ada], "pelanggan": pelanggan,
            "asumsi": {"margin_min_pct": MARGIN_MIN * 100, "riwayat_hari": RIWAYAT_HARI, "min_unit": MIN_UNIT,
                       "anggaran_maks_laba_pct": ANGGARAN_MAKS_LABA * 100, "pemakaian_pct": PEMAKAIAN * 100}}


def _alasan(b: dict) -> str:
    return {"rugi": "sudah rugi/impas di harga laku", "habis": "stok habis"}.get(
        b["peran"], f"batas aman hanya {b['v_maks_pct']:g}%")


def _pengaturan(saran: list[dict]) -> list[dict]:
    return [{k: s.get(k) for k in ("tier_label", "pct", "nominal", "min_belanja", "batas_per_pembeli",
                                   "kuota_30hari", "biaya_maks", "melebihi_anggaran", "diikutkan", "dikeluarkan")}
            for s in saran if s.get("pct", 0) > 0]


def tindakan(alat: list[dict]) -> list[dict]:
    out: list[dict] = []
    semua = {v["id"]: v for a in alat for v in a["aktif"]}
    smart = [v for v in semua.values() if v["status"] == "terlalu_besar" and v.get("smart")]
    if smart:
        out.append({"jenis": "matikan_smart", "judul": f"Matikan {len(smart)} voucher Smart Growth",
                    "voucher": [{"nama": v["nama"], "pct": v["pct_efektif"], "batas": v["batas_aman_pct"]} for v in smart]})
    for v in semua.values():
        if v["status"] == "terlalu_besar" and not v.get("smart"):
            out.append({"jenis": "akhiri", "judul": f"Akhiri {v['nama']}",
                        "voucher": [{"nama": v["nama"], "pct": v["pct_efektif"], "batas": v["batas_aman_pct"]}]})
    for a in alat:
        if a["sasaran"] == "platform":
            continue
        for v in a["aktif"]:
            # Voucher Smart Growth diatur platform — kuotanya tak bisa diubah penjual.
            if v["status"] == "ok" and v["tanpa_batas"] and not v.get("smart"):
                kuota = next((s["kuota_30hari"] for s in a["saran"] if s["pct"] > 0), 20)
                # Pengaturan lengkap ikut dikirim: voucher yang sedang berjalan sering tidak bisa
                # diubah kuotanya, jadi jalannya adalah membuat pengganti dengan angka ini.
                out.append({"jenis": "kuota", "judul": f"Pasang kuota pada {v['nama']}", "kuota": kuota,
                            "kode": a["kode"],
                            "voucher": [{"nama": v["nama"], "pct": v["pct_efektif"], "batas": v["batas_aman_pct"]}],
                            "pengaturan": _pengaturan(a["saran"])})
        aman = [v for v in a["aktif"] if v["status"] == "ok"]
        saran = [s for s in a["saran"] if s["pct"] > 0]
        if not aman and saran:
            out.append({"jenis": "buat", "judul": f"Buat {a['nama']}", "alat": a["nama"], "kode": a["kode"],
                        "untuk": a["untuk"],
                        "ganti": bool(a["aktif"]),
                        "pengaturan": _pengaturan(saran)})
    urut = {"matikan_smart": 0, "akhiri": 1, "kuota": 2, "buat": 3}
    return sorted(out, key=lambda t: urut[t["jenis"]])


async def laporan(db: AsyncSession, marketplace: str = "tiktok") -> dict:
    from services.stok_efektif import muat

    # Ekonomi produk (HPP, kecepatan → peran) dari SEMUA marketplace; harga & rasio uang cair dari
    # marketplace yang dipilih. Penjualan di marketplace itu masih tipis → harga listing aktifnya
    # dan rasio rata-rata tokonya di marketplace itu. Dulu hanya data marketplace itu sendiri:
    # Shopee/Lazada tak pernah mencapai 8 unit per produk sehingga tidak ada saran sama sekali.
    rows = (await db.execute(text("""
        with hpp as (select distinct on (seller_sku) seller_sku, hpp::numeric h
                     from master_hpp_history order by seller_sku, berlaku_dari desc),
        b as (select split_part(c.seller_sku,'-',1) produk, c.marketplace mp, c.quantity q, c.net_sales ns,
                     c.settlement_amount st, h.h
              from clean_sales c join hpp h using (seller_sku)
              where c.is_fake_order=false and c.settlement_status='lunas'
                and c.net_sales>0 and c.settlement_amount>0 and c.quantity>0
                and coalesce(c.paid_time,c.created_at) > now() - make_interval(days => :h))
        select produk, sum(q)::int unit, sum(h*q)/sum(q) hpp,
               coalesce(sum(q) filter (where mp=:mp), 0)::int unit_mp,
               sum(ns) filter (where mp=:mp) / nullif(sum(q) filter (where mp=:mp), 0) harga_mp,
               sum(st) filter (where mp=:mp) / nullif(sum(ns) filter (where mp=:mp), 0) rasio_mp,
               sum(ns)/sum(q) harga_semua
        from b group by produk having sum(q) >= :m
    """), {"h": RIWAYAT_HARI, "m": MIN_UNIT, "mp": marketplace})).all()
    rasio_toko = (await db.execute(text("""
        select sum(settlement_amount)/nullif(sum(net_sales),0) from clean_sales
        where marketplace=:mp and is_fake_order=false and settlement_status='lunas'
          and net_sales>0 and settlement_amount>0
          and coalesce(paid_time,created_at) > now() - interval '180 days'
    """), {"mp": marketplace})).scalar()
    rasio_toko = float(rasio_toko) if rasio_toko else RASIO_CADANGAN.get(marketplace, 0.8)
    tabel, aktif_st = {"tiktok": ("tiktok_stock_snapshot", "ACTIVATE"), "shopee": ("shopee_stock_snapshot", "NORMAL"),
                       "lazada": ("lazada_stock_snapshot", "active")}[marketplace]
    harga_listing = {r.produk: float(r.harga) for r in (await db.execute(text(f"""
        select lower(split_part(seller_sku,'-',1)) produk,
               percentile_cont(0.5) within group (order by least(nullif(price,0), nullif(original_price,0))) harga
        from {tabel} where status=:st and seller_sku is not null and price > 0 group by 1
    """), {"st": aktif_st})).all()}

    stok_sku, _ = await muat(db)
    stok: dict[str, int] = {}
    for s in stok_sku.values():
        if s.stok is not None:
            k = (s.tampil or s.sku).split("-")[0].lower()
            stok[k] = stok.get(k, 0) + s.stok

    produk = []
    for r in rows:
        cukup = r.unit_mp >= 3
        harga = float(r.harga_mp) if cukup else harga_listing.get(r.produk.lower())
        if not harga:
            continue
        produk.append({"produk": r.produk, "unit": r.unit, "harga": round(harga), "hpp": round(float(r.hpp)),
                       "rasio": round(float(r.rasio_mp) if cukup and r.rasio_mp else rasio_toko, 4),
                       "kecepatan": round(r.unit / (RIWAYAT_HARI / 30), 1),
                       "kecepatan_mp": round(r.unit_mp / (RIWAYAT_HARI / 30), 1),
                       "stok": stok.get(r.produk.lower())})

    p = (await db.execute(text("""
        with o as (select coalesce(nullif(buyer_user_id,''), buyer_username) pembeli,
                          count(distinct order_id) n from clean_sales
                   where marketplace=:mp and is_fake_order=false and settlement_status='lunas'
                     and coalesce(nullif(buyer_user_id,''), buyer_username,'')<>''
                     and coalesce(paid_time,created_at) > now() - interval '180 days'
                   group by 1)
        select count(*) pembeli, coalesce(sum((n>=2)::int),0) berulang, coalesce(sum(n),0) pesanan from o
    """), {"mp": marketplace})).one()
    pembeli, pesanan = int(p.pembeli), int(p.pesanan)
    porsi_baru = pembeli / pesanan if pesanan else 0.6
    pelanggan = {"pembeli_180hari": pembeli, "pembeli_berulang": int(p.berulang),
                 "tingkat_berulang_pct": round(100 * p.berulang / pembeli, 1) if pembeli else 0,
                 "rata_pesanan_per_pembeli": round(pesanan / pembeli, 2) if pembeli else 0,
                 "porsi_baru": round(porsi_baru, 3), "porsi_berulang": round(1 - porsi_baru, 3), "porsi_umum": 0.4}

    vrows = (await db.execute(text("""
        select id, nama, diskon_pct, diskon_nominal, min_belanja, kuota_penggunaan, batas_klaim_per_user,
               berakhir_at, synced_products
        from promotions p where tipe='voucher' and marketplace=:mp and is_active and berakhir_at > now()
          -- catatan manual yang sama dengan voucher hasil sinkron API tidak dihitung dua kali
          and not (source='manual' and exists (select 1 from promotions q where q.source<>'manual'
                   and q.tipe='voucher' and q.marketplace=p.marketplace and q.nama=p.nama
                   and q.is_active and q.berakhir_at > now()))
        order by id
    """), {"mp": marketplace})).all()
    peta = {r.tiktok_product_id: r.produk for r in (await db.execute(text("""
        select tiktok_product_id, split_part(seller_sku,'-',1) produk from tiktok_stock_snapshot
        where seller_sku is not null"""))).all()}
    aktif = []
    for r in vrows:
        ids = {str(i.get("tiktok_product_id") or i.get("product_id") or "") for i in (r.synced_products or [])}
        aktif.append({"id": r.id, "nama": r.nama,
                      "diskon_pct": float(r.diskon_pct) if r.diskon_pct else None,
                      "diskon_nominal": float(r.diskon_nominal) if r.diskon_nominal else None,
                      "min_belanja": float(r.min_belanja) if r.min_belanja else None,
                      "kuota_penggunaan": r.kuota_penggunaan, "batas_klaim_per_user": r.batas_klaim_per_user,
                      "berakhir_at": r.berakhir_at.isoformat(),
                      "produk": sorted({peta[i] for i in ids if i in peta}),
                      "alat": alat_voucher(marketplace, r.nama),
                      "sasaran": sasaran_alat(marketplace, alat_voucher(marketplace, r.nama)),
                      "smart": "_smar" in (r.nama or "").lower()})
    hasil = susun(produk, pelanggan, aktif)
    hasil["marketplace"] = marketplace
    hasil["alat"] = per_alat(marketplace, hasil["skema"], hasil["voucher_aktif"],
                             sekarang=datetime.now(timezone.utc))
    hasil["tindakan"] = tindakan(hasil["alat"])
    hasil["ringkasan"] = ringkas(hasil["alat"], hasil["voucher_aktif"])
    return hasil
