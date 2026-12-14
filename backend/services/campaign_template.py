"""Isi template Excel campaign TikTok (diunduh dari Seller Center) jadi dua file, satu harga per PRODUK.

Patokan = harga NORMAL (Diskon Tetap / harga listing aktif, tanpa flash sale harian). Harga campaign hanya
berlaku selama campaign dan voucher campaign dibiayai TikTok, jadi:
  file 1 = harga normal + kenaikan kecil (bawaan Rp10.000, berakhiran 900) -> tambahan laba per pcs; produk
           yang rugi di harga itu dikosongkan (Melati 193.011 di bawah HPP pernah terjual rugi lewat file ini),
  file 2 = harga normal apa adanya (cadangan bila file 1 ditolak), produk yang rugi di harga ini tidak ikut.
Template mensyaratkan harga campaign < harga diskon toko; file 1 bisa ditolak karena itu, makanya ada file 2.
Kolom "Campaign Price Range" (batas TikTok per SKU) dihormati: SKU yang batasnya lebih rendah dikosongkan.
Hanya kolom harga yang diubah; struktur file dibiarkan supaya TikTok menerimanya kembali.
"""
from __future__ import annotations

import math
import re
import zipfile
from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from services.harga_efektif import harga_efektif_map
from services.campaign_optimizer import fetch_sku_pool

MAKS_BARIS = 5000
MAKS_SHEET = 10
MAKS_TERURAI = 50 * 1024 * 1024   # ukuran isi xlsx setelah diurai (cegah bom kompresi)
_ANGKA = re.compile(r"(<=|<|>=|>)\s*([\d.,]+)")


def batas_atas(teks) -> int | None:
    """'>=100 and <193012' -> 193011 (harga tertinggi yang boleh). Tanpa batas atas -> None."""
    if teks is None:
        return None
    hasil = None
    for op, angka in _ANGKA.findall(str(teks)):
        n = int(float(angka.replace(".", "").replace(",", "")))
        if op == "<":
            hasil = n - 1
        elif op == "<=":
            hasil = n
    return hasil


def _modus(nilai: list[int]) -> int:
    """Harga yang paling sering; seri -> yang lebih rendah (lebih banyak SKU muat di bawah batasnya)."""
    hitung: dict[int, int] = {}
    for v in nilai:
        hitung[v] = hitung.get(v, 0) + 1
    return min(hitung, key=lambda v: (-hitung[v], v))


def _harga_900(x: int) -> int:
    return math.ceil((x - 900) / 1000) * 1000 + 900


def laba_pcs(harga: int | None, hpp: float | None, potongan_pct: float) -> int | None:
    if not harga or not hpp:
        return None
    return round(harga * (1 - potongan_pct / 100) - hpp)


NAIK_PCT = 5
MIN_LAKU_30H = 1        # pcs terjual 30 hari (kolom "L30D sales" template); di bawahnya = jarang laku
CUCI_STOK = "rugi, cuci stok (jarang laku)"


def cuci_stok(laku_30h: int | None) -> bool:
    """Produk yang tidak laku 30 hari boleh ikut walau rugi per pcs: stok mati, yang dikejar uang kembali,
    bukan laba (keputusan pemilik, CLAUDE.md #14). Produk yang masih laku dan rugi tidak ikut (Melati 193.011)."""
    return laku_30h is not None and laku_30h < MIN_LAKU_30H


def harga_aman(hpp: float, potongan_pct: float) -> int:
    return _harga_900(math.ceil(hpp / (1 - potongan_pct / 100 - MIN_LABA_FLASH_PCT / 100)))


def kenaikan(normal: int, laku_30h: int | None, tanpa_naik: bool, naik_maks: int) -> tuple[int, str]:
    if tanpa_naik:
        return 0, "tetap (permintaan affiliator)"
    if laku_30h is None or laku_30h < MIN_LAKU_30H:
        return 0, "tetap (jarang laku)"
    tujuan = _harga_900(normal + min(naik_maks, round(normal * NAIK_PCT / 100)))
    return tujuan - normal, "naik"


def seragamkan(skus: list[dict], potongan_pct: float, naik_maks: int, tanpa_naik: bool = False) -> None:
    hpp = max((s["hpp"] for s in skus if s["hpp"]), default=None)
    normal = _modus([int(s["kini"]) for s in skus if s["kini"]]) if any(s["kini"] for s in skus) else None
    laku = sum(int(s.get("laku") or 0) for s in skus) if any(s.get("laku") is not None for s in skus) else None
    naik, alasan = kenaikan(normal, laku, tanpa_naik, naik_maks) if normal else (0, "")
    p1 = normal + naik if normal else None
    if p1 and naik:
        # Kenaikan dipotong ke batas TikTok terendah yang masih >= harga normal, supaya tidak dikosongkan.
        batas = [s["maks"] for s in skus if s["maks"] is not None and s["maks"] >= normal]
        if batas:
            p1 = min(p1, min(batas))
    p2 = normal
    cuci = cuci_stok(laku)
    if hpp and normal and not tanpa_naik and not cuci and laba_pcs(normal, hpp, potongan_pct) < 0:
        # Masih laku tapi rugi di harga normal: naikkan ke harga aman bila batas TikTok mengizinkan.
        aman = harga_aman(hpp, potongan_pct)
        batas_min = min((s["maks"] for s in skus if s["maks"] is not None), default=None)
        if batas_min is None or aman <= batas_min:
            p1 = p2 = aman
            alasan = "naik ke harga aman (rugi di harga normal)"

    def isi_harga(s: dict, harga: int | None, kunci: str, wajib_untung: bool) -> None:
        st = "status" + kunci[5:]
        if harga is not None and s["maks"] is not None and s["maks"] < harga:
            # TikTok menolak SELURUH produk bila satu SKU kosong; SKU berbatas ketat diisi tepat di batasnya.
            harga = s["maks"]
        laba = laba_pcs(harga, hpp, potongan_pct)
        if harga is None:
            s[kunci], s[st] = None, "tanpa harga normal"
        elif hpp is None:
            s[kunci], s[st] = (None if wajib_untung else harga), "HPP belum diisi"
        elif laba < 0 and cuci:
            s[kunci], s[st] = harga, CUCI_STOK
        elif wajib_untung and laba < 0:
            s[kunci], s[st] = None, "rugi, tidak ikut"
        else:
            s[kunci], s[st] = harga, "untung" if laba >= 0 else "rugi"
        s["laba" + kunci[5:]] = laba if s[kunci] is not None else None

    for s in skus:
        s["normal"], s["alasan"], s["laku_produk"] = normal, alasan, laku
        isi_harga(s, p1, "harga_semua", wajib_untung=True)
        isi_harga(s, p2, "harga", wajib_untung=True)

    # Semua SKU satu produk wajib terisi ("SKU gagal diunggah karena ada SKU yang salah dalam produk ini"):
    # bila ada yang kosong, seluruh produk dikosongkan.
    for kunci in ("harga_semua", "harga"):
        if any(s[kunci] is None for s in skus) and any(s[kunci] is not None for s in skus):
            for s in skus:
                if s[kunci] is not None:
                    s[kunci], s["laba" + kunci[5:]] = None, None
                    s["status" + kunci[5:]] = "produk tidak ikut (ada SKU yang tidak bisa)"


MIN_LABA_FLASH_PCT = 5   # laba/pcs minimal di harga flash; di bawahnya habis untuk iklan GMV (±3,6% omzet)


def harga_flash(skus: list[dict], potongan_pct: float, dikecualikan: str | None, ketat: bool = False) -> None:
    """Flash Sale campaign: harga per PRODUK = harga normal, dipotong ke batas "Campaign Price Range" template
    (TikTok sudah memasukkan harga diskon toko ke batas itu). Diskon tambahan campaign dibiayai TikTok, jadi laba
    dihitung dari harga ini; rugi atau laba < MIN_LABA_FLASH_PCT = tidak ikut.

    ketat=True juga mematuhi syarat di panel Seller Center (<= harga flash toko & <= harga terendah dibayar 30 hari);
    belum terbukti ditegakkan saat unggah, jadi bawaannya mati dan hanya jadi peringatan di keterangan.
    sku: {hpp, maks, kini (normal), terendah_kini (flash toko), terendah_30h}."""
    hpp = max((s["hpp"] for s in skus if s["hpp"]), default=None)
    laku = sum(int(s.get("laku") or 0) for s in skus) if any(s.get("laku") is not None for s in skus) else None
    kolom = ("kini", "terendah_kini", "terendah_30h") if ketat else ("kini",)
    kandidat = [s[k] for s in skus for k in kolom if s.get(k)]
    normal = _modus([int(s["kini"]) for s in skus if s["kini"]]) if any(s["kini"] for s in skus) else None
    harga = int(min(kandidat)) // 100 * 100 if kandidat else None
    if harga is not None:
        harga = min([harga, *[s["maks"] for s in skus if s["maks"] is not None]])
    terendah_30h = min((int(s["terendah_30h"]) for s in skus if s.get("terendah_30h")), default=None)
    if harga is None:
        dasar = ""
    elif ketat and harga < (normal or 0) and terendah_30h is not None and terendah_30h // 100 * 100 == harga:
        dasar = "terendah dibayar 30 hari"
    elif ketat and harga < (normal or 0):
        dasar = "harga flash toko"
    elif harga < (normal or 0):
        dasar = "batas TikTok"
    else:
        dasar = "harga normal"
    if not ketat and harga is not None and terendah_30h is not None and terendah_30h < harga:
        dasar += f" · bisa ditolak: pernah dibayar {terendah_30h:,} dalam 30 hari".replace(",", ".")
    laba = laba_pcs(harga, hpp, potongan_pct)
    if dikecualikan:
        status, harga = dikecualikan, None
    elif harga is None:
        status = "tanpa harga normal"
    elif hpp is None:
        status, harga = "HPP belum diisi", None
    elif laba < harga * MIN_LABA_FLASH_PCT / 100 and cuci_stok(laku):
        status = CUCI_STOK if laba < 0 else "laba tipis, cuci stok (jarang laku)"
    elif laba < 0:
        status, harga = "rugi, tidak ikut", None
    elif laba < harga * MIN_LABA_FLASH_PCT / 100:
        status, harga = f"laba < {MIN_LABA_FLASH_PCT}%, tidak ikut", None
    else:
        status = "untung"
    for s in skus:
        s["normal"], s["alasan"], s["laku_produk"] = normal, dikecualikan or dasar, laku
        s["harga"] = s["harga_semua"] = harga
        s["status"] = s["status_semua"] = status
        s["laba"] = s["laba_semua"] = laba if harga is not None else None


async def riwayat_30h(db: AsyncSession) -> tuple[dict[str, float], set[str]]:
    from sqlalchemy import Integer, cast, func, select
    from models.models import CleanSales
    from services.status_pesanan import STATUS_BUCKET
    po = (CleanSales.shipping_due_time - CleanSales.paid_time) > text("interval '7 days'")
    rows = (await db.execute(
        select(func.lower(CleanSales.seller_sku).label("sku"),
               func.min(CleanSales.net_sales / CleanSales.quantity).label("terendah"),
               func.sum(cast(po, Integer)).label("po"), func.count().label("n"))
        .where(CleanSales.marketplace == "tiktok", CleanSales.is_fake_order.is_not(True),
               CleanSales.net_sales > 0, CleanSales.quantity > 0, CleanSales.seller_sku.is_not(None),
               CleanSales.paid_time >= func.now() - text("interval '30 days'"),
               STATUS_BUCKET != "dibatalkan")
        .group_by(func.lower(CleanSales.seller_sku))
    )).all()
    return ({r.sku: float(r.terendah) for r in rows if r.terendah},
            {r.sku for r in rows if (r.po or 0) * 2 > r.n})


def _kolom(header: list, *nama: str) -> int | None:
    norm = [str(h or "").strip().lower() for h in header]
    for n in nama:
        if n in norm:
            return norm.index(n)
    return None


async def _harga_sekarang(db: AsyncSession) -> dict[str, tuple[float, float]]:
    """Per tiktok_sku_id: (harga normal, harga terendah berlaku). Snapshot `price` = harga CORET.
    Normal = Diskon Tetap bila ada (Freesia 169,9 rb; flash harian 157 rb diabaikan), selain itu flash/listing.
    Terendah = termasuk flash (Aster/Begonia 109,9 rb: harga yang dipakai affiliator). Voucher tidak ikut."""
    rows = (await db.execute(text(
        "SELECT tiktok_sku_id, seller_sku, price FROM tiktok_stock_snapshot WHERE price IS NOT NULL AND price > 0"))).all()
    tetap = await harga_efektif_map(db, "tiktok", termasuk_voucher=False, termasuk_flash=False)
    semua = await harga_efektif_map(db, "tiktok", termasuk_voucher=False, termasuk_flash=True)
    hasil: dict[str, tuple[float, float]] = {}
    for r in rows:
        harga = float(r.price)
        t = tetap.get(r.seller_sku) if r.seller_sku else None
        m = semua.get(r.seller_sku) if r.seller_sku else None
        terendah = min(harga, m) if m else harga
        hasil[str(r.tiktok_sku_id)] = (min(harga, t) if t else terendah, terendah)
    return hasil


KOMISI_AFILIASI_PCT = 12.5   # acuan pemilik: campuran affiliator 10% dan 15%
FEE_TIKTOK_CADANGAN_PCT = 22.0


async def fee_tiktok(db: AsyncSession) -> dict:
    """Fee TikTok di luar komisi affiliator (komisi platform, dinamis, cashback, proses, biaya lain) dari
    pesanan lunas: 30 hari terakhir vs 60 hari sebelumnya, supaya perubahan komisi diam-diam terlihat.
    Bukan settlement/net_sales (itu ikut subsidi TikTok)."""
    sql = text("""
        SELECT SUM(GREATEST(-total_fees, 0) - GREATEST(-affiliate_commission, 0)) AS fee,
               SUM(net_sales) AS ns, COUNT(DISTINCT order_id) AS n
        FROM clean_sales
        WHERE marketplace = 'tiktok' AND settlement_status = 'lunas' AND NOT is_fake_order AND net_sales > 0
          AND COALESCE(paid_time, created_at) >= now() - make_interval(days => :dari)
          AND COALESCE(paid_time, created_at) <  now() - make_interval(days => :sampai)
    """)
    hasil = {}
    for nama, dari, sampai in (("baru", 30, 0), ("lama", 90, 30)):
        r = (await db.execute(sql, {"dari": dari, "sampai": sampai})).one()
        hasil[nama] = round(float(r.fee) / float(r.ns) * 100, 1) if r.ns and r.n >= 20 else None
        hasil["n_" + nama] = int(r.n or 0)
    hasil["dipakai"] = hasil["baru"] or hasil["lama"] or FEE_TIKTOK_CADANGAN_PCT
    return hasil


def _angka_int(v) -> int | None:
    try:
        return int(float(str(v).replace(",", "")))
    except (TypeError, ValueError):
        return None


async def isi(db: AsyncSession, data: bytes, afiliasi_pct: float = KOMISI_AFILIASI_PCT, naik: int = 10000,
              tanpa_naik: list[str] | None = None, jenis: str = "voucher",
              kecualikan: list[str] | None = None, ketat: bool = False) -> tuple[bytes, bytes, list[dict], dict]:
    """(file 2 harga normal, file 1 harga campaign, baris, fee). Potongan = fee TikTok terbaru + affiliator.
    jenis="flash": kedua file berisi harga flash (lihat harga_flash); produk pre-order & `kecualikan` tidak ikut."""
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAKS_TERURAI:
                raise ValueError("isi template terlalu besar")
    except zipfile.BadZipFile as e:
        raise ValueError("bukan file xlsx") from e
    fee = await fee_tiktok(db)
    potongan_pct = round(fee["dipakai"] + afiliasi_pct, 1)
    fee["afiliasi"], fee["potongan"] = afiliasi_pct, potongan_pct
    pool = await fetch_sku_pool(db)
    sekarang = await _harga_sekarang(db)
    hpp_sku = {str(r["sku_id"]): r for r in pool}
    hpp_produk: dict[str, float] = {}
    for r in pool:
        if r["hpp"]:
            hpp_produk[str(r["product_id"])] = max(hpp_produk.get(str(r["product_id"]), 0), r["hpp"])

    wb = load_workbook(BytesIO(data))
    wb_semua = load_workbook(BytesIO(data))
    skus: list[dict] = []
    for ws, ws_semua in zip(wb.worksheets[:MAKS_SHEET], wb_semua.worksheets[:MAKS_SHEET]):
        for i, row in enumerate(ws.iter_rows(min_row=1, max_row=15, values_only=True), start=1):
            k_harga = _kolom(list(row), "campaign price", "harga campaign")
            k_sku = _kolom(list(row), "sku id", "id sku")
            k_produk = _kolom(list(row), "product id", "id produk")
            if k_harga is None or (k_sku is None and k_produk is None):
                continue
            k_range = _kolom(list(row), "campaign price range", "rentang harga campaign")
            k_nama = _kolom(list(row), "sku name", "nama sku", "product name", "nama produk")
            k_produk_nama = _kolom(list(row), "product name", "nama produk")
            k_laku = _kolom(list(row), "l30d sales", "penjualan l30d")
            kosong = 0
            for r, nilai in enumerate(ws.iter_rows(min_row=i + 1, max_row=min(ws.max_row, i + MAKS_BARIS),
                                                   values_only=True), start=i + 1):
                sel = lambda k: nilai[k] if k is not None and k < len(nilai) else None  # noqa: E731
                sku_id, produk_id = sel(k_sku), sel(k_produk)
                if not sku_id and not produk_id:
                    kosong += 1
                    if kosong >= 50:
                        break
                    continue
                kosong = 0
                info = hpp_sku.get(str(sku_id).strip()) if sku_id else None
                skus.append({
                    "_sel": (ws, ws_semua, r, k_harga),
                    "produk": str(produk_id or (info or {}).get("product_id") or sku_id).strip(),
                    "sku": (info or {}).get("seller_sku") or sel(k_nama) or str(sku_id or produk_id),
                    "hpp": (info or {}).get("hpp") or hpp_produk.get(str(produk_id).strip()),
                    "maks": batas_atas(sel(k_range)),
                    "harga_kini": sekarang.get(str(sku_id).strip()) if sku_id else None,
                    "laku": _angka_int(sel(k_laku)) if k_laku is not None else None,
                    "nama_produk": str(sel(k_produk_nama) or ""),
                })
            break

    per_produk: dict[str, list[dict]] = {}
    for s in skus:
        per_produk.setdefault(s["produk"], []).append(s)
    kecuali = [n.strip().lower() for n in (tanpa_naik or []) if n.strip()]
    keluar = [n.strip().lower() for n in (kecualikan or []) if n.strip()]
    terendah_30h, pre_order = await riwayat_30h(db) if jenis == "flash" else ({}, set())
    for grup in per_produk.values():
        nama = " ".join(s["nama_produk"] + " " + s["sku"] for s in grup).lower()
        if jenis == "flash":
            for s in grup:
                s["kini"] = s["harga_kini"][0] if s["harga_kini"] else None
                s["terendah_kini"] = s["harga_kini"][1] if s["harga_kini"] else None
                s["terendah_30h"] = terendah_30h.get(str(s["sku"]).lower())
                s["potongan_pct"] = potongan_pct
            if any(str(s["sku"]).lower() in pre_order for s in grup):
                alasan = "pre-order, tidak boleh ikut"
            elif any(re.search(rf"\b{re.escape(k)}\b", nama) for k in keluar):
                alasan = "dikecualikan"
            else:
                alasan = None
            harga_flash(grup, potongan_pct, alasan, ketat)
            continue
        affiliator = any(re.search(rf"\b{re.escape(k)}\b", nama) for k in kecuali)
        for s in grup:
            # Produk affiliator dipatok ke harga terendah yang dipakai affiliator (flash), lainnya harga normal.
            s["kini"] = (s["harga_kini"][1] if affiliator else s["harga_kini"][0]) if s["harga_kini"] else None
        for s in grup:
            s["potongan_pct"] = potongan_pct
        seragamkan(grup, potongan_pct, naik, tanpa_naik=affiliator)

    baris: list[dict] = []
    for s in skus:
        ws, ws_semua, r, k_harga = s["_sel"]
        ws.cell(row=r, column=k_harga + 1).value = s["harga"]
        ws_semua.cell(row=r, column=k_harga + 1).value = s["harga_semua"]
        baris.append({"sku": s["sku"], "hpp": s["hpp"], "batas_tiktok": s["maks"], "harga_normal": s["normal"],
                      "harga": s["harga"], "status": s["status"], "laba": s["laba"],
                      "harga_semua": s["harga_semua"], "status_semua": s["status_semua"],
                      "laba_semua": s["laba_semua"], "alasan": s["alasan"], "laku_30h": s["laku_produk"], "laku_sku": s.get("laku"),
                      "potongan_pct": s["potongan_pct"]})
    out, out_semua = BytesIO(), BytesIO()
    wb.save(out)
    wb_semua.save(out_semua)
    return out.getvalue(), out_semua.getvalue(), baris, fee
