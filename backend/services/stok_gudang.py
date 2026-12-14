"""
Stok gudang (stok induk) — sumber kebenaran stok fisik per SKU.

Kenapa perlu: tiap marketplace hanya mengurangi stoknya SENDIRI saat ada
pesanan. "Stok tertinggi antar kanal" (saran Sinkron Stok selama ini) cocok
untuk menyelaraskan sekali, tetapi tidak untuk penyelarasan terus-menerus:
pesanan 2 di TikTok membuat TikTok 8 sementara Shopee masih 10 — saran 10
mengembalikan TikTok ke 10 dan barang yang sudah terjual dijual lagi
(oversell). BigSeller menghindarinya dengan stok gudang; modul ini juga.

    fisik    = hitungan opname terakhir
               + mutasi manual sesudahnya (masuk, keluar, retur_masuk)
               − barang pesanan yang KELUAR gudang sesudahnya
    dipesan  = pesanan terbuka (belum bayar / diproses) yang belum dikirim
    tersedia = fisik − dipesan   (angka yang nanti dicerminkan ke semua kanal)

Penjualan TIDAK disalin ke buku mutasi — dibaca langsung dari clean_sales
setiap kali dihitung. Sinkron ulang pesanan (tiap SYNC_PESANAN_MENIT, bawaan 20) karena
itu tidak pernah memotong stok dua kali, dan perubahan status pesanan
(dikirim → batal) otomatis ikut terhitung.

MODUL INI TIDAK MENULIS KE MARKETPLACE. Selama BigSeller masih aktif ia
berjalan sebagai bayangan: angkanya dibandingkan dengan stok kanal (yang
diisi BigSeller) untuk membuktikan perhitungannya sebelum dipakai.

Batasan diketahui: API Lazada tidak memberi waktu kirim. Waktu kirim/sampai
Lazada diperkirakan dari updated_at item saat status shipped/delivered
PERTAMA terlihat (services/lazada_sync.py), jadi bisa terlambat sampai satu
jeda sinkron pesanan. Pesanan yang sudah diretur/hilang sebelum pernah
terlihat dikirim memakai waktu pesanan sebagai waktu keluar.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, insert, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings
from models.models import CleanSales, ReturnRequest, StokGudangMutasi
from services.status_pesanan import STATUS_BUCKET
from services.stock_sync import (AMBANG_SELISIH, LABEL_MP, _kunci, _peta_alias,
                                 _urut_kanal, kumpulkan_stok, kunci_produk)

logger = get_logger(__name__)

JENIS_MANUAL = ("opname", "masuk", "keluar")
TERBUKA = frozenset({"belum_bayar", "diproses"})
TERKIRIM = frozenset({"dikirim", "selesai"})
KEMBALI = frozenset({"dibatalkan", "retur"})

# Pesanan terbuka yang lebih tua dari ini hampir pasti data basi —
# marketplace membatalkan sendiri pesanan yang tidak dikirim dalam beberapa
# hari. Tidak dihitung sebagai dipesan (akan mengunci stok selamanya), tetapi
# dilaporkan.
BATAS_TERBUKA = timedelta(days=30)
# Retur yang belum diterima dicari sejauh ini ke belakang.
BATAS_RETUR = timedelta(days=60)
# Barang dikirim paling lambat sekian lama setelah pesanan dibayar. Dipakai
# sebagai batas bawah pemuatan pesanan relatif ke opname tertua.
JEDA_KIRIM_MAKS = timedelta(days=30)

MAKS_QTY = 1_000_000


class MutasiTidakValid(ValueError):
    pass


class ReturSudahDiterima(ValueError):
    pass


@dataclass(frozen=True)
class BarisPesanan:
    marketplace: str
    order_id: str
    sku: str
    qty: int
    bucket: str
    waktu: datetime | None      # dibayar; masuk DB bila belum dibayar
    keluar: datetime | None     # meninggalkan gudang; None = belum/tidak pernah
    batal: datetime | None
    resi: str | None = None
    nama: str | None = None
    sumber: str = ""            # "pembeli" = retur yang diajukan pembeli (pesanan tetap selesai)
    resi_retur: str | None = None


def waktu_keluar(bucket: str, dikirim: datetime | None, sampai: datetime | None,
                 waktu: datetime | None) -> datetime | None:
    """Kapan barang sebuah pesanan meninggalkan gudang; None = belum pernah.

    Waktu diambil kurir paling tepat. Pesanan yang statusnya sudah dikirim,
    selesai, atau retur tetapi tanpa waktu kirim (Lazada, sebagian upload)
    memakai waktu sampai, lalu waktu pesanan — retur hanya terjadi setelah
    barang sampai. Pesanan batal tanpa waktu kirim maupun sampai tidak pernah
    keluar (dibatalkan sebelum dikemas/dijemput).
    """
    if dikirim:
        return dikirim
    if bucket in TERKIRIM or bucket == "retur":
        return sampai or waktu
    return sampai


def ref_retur(marketplace: str, order_id: str) -> str:
    return f"{marketplace}:{order_id}"


@dataclass(frozen=True)
class ReturPembeli:
    dibuat: datetime | None
    resi: str
    sku: frozenset[str] | None     # SKU yang diretur; None = tak diketahui → semua barang pesanan


def rangkum_pesanan(baris: list[BarisPesanan], t0: dict[str, datetime],
                    sekarang: datetime, diterima: set[tuple[str, str]],
                    retur_pembeli: dict[tuple[str, str], ReturPembeli] | None = None,
                    ) -> tuple[dict[str, dict], list[BarisPesanan]]:
    per: dict[str, dict] = {}
    retur: list[BarisPesanan] = []
    batas_terbuka = sekarang - BATAS_TERBUKA
    batas_retur = sekarang - BATAS_RETUR
    for b in baris:
        r = per.setdefault(b.sku, {"terjual": 0, "dipesan": 0, "basi": 0})
        if b.keluar is not None:
            mulai = t0.get(b.sku)
            if mulai is not None and b.keluar > mulai:
                r["terjual"] += b.qty
            rp = (retur_pembeli or {}).get((b.marketplace, b.order_id))
            if rp is not None and (rp.sku is not None and b.sku not in rp.sku):
                rp = None
            kembali = b.bucket in KEMBALI or rp is not None
            if kembali:
                if rp is not None and b.bucket not in KEMBALI:
                    b = replace(b, batal=rp.dibuat, sumber="pembeli", resi_retur=rp.resi)
                # Barang yang keluar SEBELUM hitung fisik terakhir SKU itu tidak ditunggu lagi: kalau sudah
                # kembali, ia ikut terhitung di opname; menandainya diterima = stok dobel. Paket yang masih di
                # jalan saat dihitung membuat stok sedikit KURANG, arah yang aman (tidak oversell).
                sesudah_opname = mulai is None or b.keluar > mulai
                if (sesudah_opname and (b.batal or b.keluar) >= batas_retur
                        and (ref_retur(b.marketplace, b.order_id), b.sku) not in diterima):
                    retur.append(b)
        elif b.bucket in TERBUKA:
            if b.waktu is not None and b.waktu < batas_terbuka:
                r["basi"] += b.qty
            else:
                r["dipesan"] += b.qty
    return per, retur


def hitung_sku(opname: dict | None, mutasi: dict[str, int], pesanan: dict) -> dict:
    dipesan = pesanan.get("dipesan", 0)
    dasar = {"dipesan": dipesan, "basi": pesanan.get("basi", 0)}
    if opname is None:
        return {"dihitung": False, "fisik": None, "tersedia": None, "minus": False,
                **dasar}
    masuk = mutasi.get("masuk", 0)
    keluar = mutasi.get("keluar", 0)
    retur = mutasi.get("retur_masuk", 0)
    terjual = pesanan.get("terjual", 0)
    fisik = opname["qty"] + masuk + keluar + retur - terjual
    bersih = fisik - dipesan
    return {
        "dihitung": True, "fisik": fisik, "tersedia": max(0, bersih),
        # Fisik < dipesan: ada pesanan yang tidak bisa dipenuhi, atau ada
        # gerakan barang yang belum dicatat. Perlu dihitung ulang.
        "minus": bersih < 0,
        **dasar,
        "opname": opname["qty"], "opname_at": opname["at"], "opname_oleh": opname.get("oleh"),
        "masuk": masuk, "keluar": -keluar, "retur_masuk": retur, "terjual": terjual,
    }


_SQL_OPNAME = """
    SELECT DISTINCT ON (seller_sku) seller_sku, id, qty, dibuat_at, dibuat_oleh
    FROM stok_gudang_mutasi
    WHERE jenis = 'opname'
    ORDER BY seller_sku, dibuat_at DESC, id DESC
"""


async def _muat_buku(db: AsyncSession) -> tuple[dict[str, dict], dict[str, dict[str, int]]]:
    opname = {
        r.seller_sku: {"qty": r.qty, "at": r.dibuat_at, "oleh": r.dibuat_oleh, "id": r.id}
        for r in (await db.execute(text(_SQL_OPNAME))).all()
    }
    rows = (await db.execute(text(f"""
        WITH o AS ({_SQL_OPNAME})
        SELECT m.seller_sku, m.jenis, SUM(m.qty) AS qty
        FROM stok_gudang_mutasi m
        JOIN o ON o.seller_sku = m.seller_sku
        WHERE m.jenis <> 'opname' AND (m.dibuat_at, m.id) > (o.dibuat_at, o.id)
        GROUP BY m.seller_sku, m.jenis
    """))).all()
    sesudah: dict[str, dict[str, int]] = {}
    for r in rows:
        sesudah.setdefault(r.seller_sku, {})[r.jenis] = int(r.qty)
    return opname, sesudah


async def _retur_diterima(db: AsyncSession, sejak: datetime) -> set[tuple[str, str]]:
    rows = (await db.execute(
        select(StokGudangMutasi.ref, StokGudangMutasi.seller_sku)
        .where(StokGudangMutasi.jenis == "retur_masuk",
               StokGudangMutasi.dibuat_at >= sejak)
    )).all()
    return {(r.ref, r.seller_sku) for r in rows}


def resi_retur(raw: dict | None) -> str:
    raw = raw or {}
    return str(raw.get("return_tracking_number") or raw.get("tracking_number") or "").strip()


def sku_retur(raw: dict | None) -> list[str]:
    raw = raw or {}
    sku = [(li or {}).get("seller_sku") for li in raw.get("return_line_items") or []]
    sku += [(it or {}).get("variation_sku") or (it or {}).get("item_sku") for it in raw.get("item") or []]
    return [s for s in sku if s]


async def _muat_retur_pembeli(db: AsyncSession, sejak: datetime, alias: dict,
                              order_id: str | None = None) -> dict[tuple[str, str], ReturPembeli]:
    """Retur yang diajukan pembeli DAN dikirim balik (ada nomor resi retur) — pesanannya tetap
    'selesai', jadi tidak terbaca sebagai batal/retur. Retur hanya-refund tak punya resi retur
    sehingga tidak masuk (barangnya memang tidak kembali). TikTok & Shopee memberi resi retur;
    status batal/ditolak dikeluarkan."""
    q = select(ReturnRequest.marketplace, ReturnRequest.order_id, ReturnRequest.status,
               ReturnRequest.create_time, ReturnRequest.raw).where(
        ReturnRequest.marketplace.in_(("tiktok", "shopee")), ReturnRequest.create_time >= sejak)
    if order_id:
        q = q.where(ReturnRequest.order_id == order_id)
    hasil: dict[tuple[str, str], ReturPembeli] = {}
    for r in (await db.execute(q)).all():
        st = (r.status or "").upper()
        raw = r.raw or {}
        resi = resi_retur(raw)
        if not resi or "CANCEL" in st or "REJECT" in st:
            continue
        skus = set()
        for s in sku_retur(raw):
            k = _kunci(s)
            if k:
                skus.add(alias.get((r.marketplace, k), k))
        hasil[(r.marketplace, str(r.order_id))] = ReturPembeli(
            dibuat=r.create_time, resi=resi, sku=frozenset(skus) if skus else None)
    return hasil


def _baris(r, alias: dict) -> BarisPesanan | None:
    k = _kunci(r.seller_sku)
    if not k:
        return None
    k = alias.get((r.marketplace, k), k)
    return BarisPesanan(
        marketplace=r.marketplace, order_id=r.order_id, sku=k,
        qty=int(r.quantity or 0), bucket=r.bucket, waktu=r.waktu,
        keluar=waktu_keluar(r.bucket, r.shipped_time, r.delivered_time, r.waktu),
        batal=r.cancelled_time, resi=r.tracking_id, nama=r.product_name,
    )


def _kolom_pesanan():
    waktu = func.coalesce(CleanSales.paid_time, CleanSales.created_at)
    return waktu, (
        CleanSales.marketplace, CleanSales.order_id, CleanSales.seller_sku,
        CleanSales.quantity, STATUS_BUCKET.label("bucket"), waktu.label("waktu"),
        CleanSales.shipped_time, CleanSales.delivered_time, CleanSales.cancelled_time,
        CleanSales.tracking_id, CleanSales.product_name,
    )


async def _muat_pesanan(db: AsyncSession, sejak: datetime, alias: dict) -> list[BarisPesanan]:
    waktu, kolom = _kolom_pesanan()
    rows = (await db.execute(select(*kolom).where(waktu >= sejak))).all()
    return [b for r in rows if (b := _baris(r, alias)) is not None]


_TABEL_GUDANG = ("stok_gudang_mutasi", "clean_sales", "return_requests", "sku_alias")


async def hitung_gudang(db: AsyncSession, segar: bool = False) -> tuple[dict[str, dict], list[BarisPesanan]]:
    """Cached until the ledger, orders, returns, or aliases change, at most 10 minutes (services/cache_tabel.py).
    Paths that write stock to a store pass segar=True."""
    from services import cache_tabel
    return await cache_tabel.ambil(db, "hitung_gudang", _TABEL_GUDANG, lambda: _hitung_gudang(db), segar=segar)


async def _hitung_gudang(db: AsyncSession) -> tuple[dict[str, dict], list[BarisPesanan]]:
    sekarang = datetime.now(timezone.utc)
    alias = await _peta_alias(db)
    opname, sesudah = await _muat_buku(db)
    t0 = {k: o["at"] for k, o in opname.items()}
    sejak = sekarang - BATAS_RETUR
    if t0:
        sejak = min(sejak, min(t0.values()) - JEDA_KIRIM_MAKS)
    baris = await _muat_pesanan(db, sejak, alias)
    diterima = await _retur_diterima(db, sekarang - BATAS_RETUR - JEDA_KIRIM_MAKS)
    rp = await _muat_retur_pembeli(db, sekarang - BATAS_RETUR - JEDA_KIRIM_MAKS, alias)
    per_pesanan, retur = rangkum_pesanan(baris, t0, sekarang, diterima, rp)
    hasil = {k: hitung_sku(opname.get(k), sesudah.get(k, {}), per_pesanan.get(k, {}))
             for k in set(opname) | set(per_pesanan)}
    return hasil, retur


SARINGAN = ("semua", "belum_dihitung", "beda_kanal", "beda_tiktok", "minus")


def _bandingkan(g: dict | None, per: dict[str, dict]) -> dict[str, int]:
    """Selisih stok tiap kanal AKTIF terhadap tersedia gudang (kanal − gudang).

    Stok kanal = TOTAL, termasuk unit terkunci promo — satuan yang sama dengan
    yang ditulis mesin pengirim. Membandingkan angka di luar promo membuat SKU
    flash sale tampil "beda" terus sementara tab Kirim (benar) bilang tidak
    ada yang perlu dikirim.
    """
    if not g or not g["dihitung"]:
        return {}
    return {kk: e["total"] - g["tersedia"] for kk, e in per.items()
            if e["aktif"] and abs(e["total"] - g["tersedia"]) >= AMBANG_SELISIH}


async def muat_produk(db: AsyncSession, q: str | None = None, saring: str = "semua",
                      page: int = 1, per_page: int = 50) -> dict:
    """Produk → SKU yang AKTIF dijual (≥1 listing aktif), angka gudang berdampingan dengan stok
    tiap kanal. SKU tanpa listing aktif disembunyikan, kecuali fisiknya masih ada di gudang
    (barang nyata tidak boleh hilang dari daftar)."""
    kanal, label = await kumpulkan_stok(db)
    gudang, retur = await hitung_gudang(db)

    semua_sku = set().union(*(set(v) for v in kanal.values())) if kanal else set()
    semua_sku |= {k for k, g in gudang.items() if g["dihitung"]}

    ringkas = {"sku": 0, "dihitung": 0, "belum_dihitung": 0, "beda_kanal": 0, "beda_tiktok": 0,
               "minus": 0, "fisik": 0, "dipesan": 0, "tersedia": 0, "basi": 0,
               "retur_menunggu": len({(b.marketplace, b.order_id) for b in retur})}
    produk: dict[str, dict] = {}
    for k in sorted(semua_sku):
        per = {kk: kanal[kk][k] for kk in kanal if k in kanal[kk]}
        g = gudang.get(k) or hitung_sku(None, {}, {})
        if not any(e["aktif"] for e in per.values()) and not (g["dihitung"] and g["fisik"] > 0):
            continue
        ringkas["sku"] += 1
        nama = (next((e["nama"] for kk, e in per.items()
                      if kk.startswith("tiktok") and e["nama"]), None)
                or next((e["nama"] for e in per.values() if e["nama"]), None))
        beda = _bandingkan(g, per)
        baris = {
            "seller_sku": k,
            "gudang": {kunci: (v.isoformat() if isinstance(v, datetime) else v)
                       for kunci, v in g.items()},
            "kanal": {kk: {"stok": e["total"], "terkunci": e["terkunci"], "aktif": e["aktif"]}
                      for kk, e in per.items()},
            "beda_kanal": beda,
        }
        if g["dihitung"]:
            ringkas["dihitung"] += 1
            ringkas["fisik"] += g["fisik"]
            ringkas["tersedia"] += g["tersedia"]
            ringkas["beda_kanal"] += bool(beda)
            ringkas["beda_tiktok"] += any(kk.startswith("tiktok") for kk in beda)
            ringkas["minus"] += g["minus"]
        else:
            ringkas["belum_dihitung"] += 1
        ringkas["dipesan"] += g["dipesan"]
        ringkas["basi"] += g["basi"]

        pk = kunci_produk(k, nama) or k
        p = produk.setdefault(pk, {"kunci": pk, "nama": nama, "sku": []})
        p["nama"] = p["nama"] or nama
        p["sku"].append(baris)

    if saring not in SARINGAN:
        saring = "semua"
    cocok = {
        "semua": lambda b: True,
        "belum_dihitung": lambda b: not b["gudang"]["dihitung"],
        "beda_kanal": lambda b: bool(b["beda_kanal"]),
        # TikTok = kiblat stok: hanya SKU yang listing TikTok-nya berbeda dari hitungan gudang (Lazada diabaikan).
        "beda_tiktok": lambda b: any(kk.startswith("tiktok") for kk in b["beda_kanal"]),
        "minus": lambda b: b["gudang"]["minus"],
    }[saring]
    kata = (q or "").strip().lower()

    daftar = []
    for p in produk.values():
        if not any(cocok(b) for b in p["sku"]):
            continue
        if kata and kata not in (p["nama"] or "").lower() and kata not in p["kunci"] \
                and not any(kata in b["seller_sku"] for b in p["sku"]):
            continue
        p["sku"].sort(key=lambda b: b["seller_sku"])
        dihitung = [b["gudang"] for b in p["sku"] if b["gudang"]["dihitung"]]
        p["total"] = {
            "fisik": sum(g["fisik"] for g in dihitung) if dihitung else None,
            "tersedia": sum(g["tersedia"] for g in dihitung) if dihitung else None,
            "dipesan": sum(b["gudang"]["dipesan"] for b in p["sku"]),
        }
        p["n_belum"] = sum(not b["gudang"]["dihitung"] for b in p["sku"])
        p["n_beda"] = sum(bool(b["beda_kanal"]) for b in p["sku"])
        daftar.append(p)

    # Urut dari yang paling sering terjual 30 hari terakhir: yang sering dibeli itulah yang sering diubah
    # stoknya. Imbang → nama.
    from services.stok_efektif import kecepatan
    from api.report_pesanan import _foto_sku
    laju = await kecepatan(db, 30)
    for p in daftar:
        p["terjual_30h"] = round(sum(laju.get(b["seller_sku"].lower(), 0) for b in p["sku"]))
    daftar.sort(key=lambda p: (-p["terjual_30h"], (p["nama"] or p["kunci"]).lower(), p["kunci"]))
    awal = (page - 1) * per_page
    halaman = daftar[awal:awal + per_page]
    try:
        foto = await _foto_sku(db, [b["seller_sku"] for p in halaman for b in p["sku"]])
    except Exception:
        foto = {}
    for p in halaman:
        p["foto"] = next((foto[b["seller_sku"].lower()] for b in p["sku"] if b["seller_sku"].lower() in foto), None)
    from services.stok_kirim import alasan_mati
    return {
        "kirim": {"aktif": alasan_mati() is None,
                  "otomatis": bool(settings.STOK_KIRIM_AKTIF and settings.STOK_CERMIN_OTOMATIS)},
        "ringkasan": ringkas,
        "kanal": _urut_kanal(label),
        "kanal_label": label,
        "total": len(daftar),
        "page": page,
        "per_page": per_page,
        "produk": halaman,
    }


async def _varian_sku(db: AsyncSession, k: str) -> tuple[dict, set[str]]:
    alias = await _peta_alias(db)
    tulisan = {k} | {a for (_, a), c in alias.items() if c == k}
    return alias, tulisan


async def rincian_sku(db: AsyncSession, seller_sku: str) -> dict:
    k = _kunci(seller_sku)
    if not k:
        raise MutasiTidakValid("seller_sku kosong")
    sekarang = datetime.now(timezone.utc)
    alias, tulisan = await _varian_sku(db, k)
    opname, sesudah = await _muat_buku(db)
    o = opname.get(k)

    riwayat = (await db.execute(
        select(StokGudangMutasi)
        .where(StokGudangMutasi.seller_sku == k)
        .order_by(StokGudangMutasi.dibuat_at.desc(), StokGudangMutasi.id.desc())
        .limit(50)
    )).scalars().all()

    sejak = sekarang - BATAS_RETUR
    if o:
        sejak = min(sejak, o["at"] - JEDA_KIRIM_MAKS)
    waktu, kolom = _kolom_pesanan()
    rows = (await db.execute(
        select(*kolom).where(waktu >= sejak,
                             func.lower(func.trim(CleanSales.seller_sku)).in_(tulisan))
    )).all()
    baris = [b for r in rows if (b := _baris(r, alias)) is not None and b.sku == k]
    diterima = await _retur_diterima(db, sekarang - BATAS_RETUR - JEDA_KIRIM_MAKS)
    t0 = {k: o["at"]} if o else {}
    per, retur = rangkum_pesanan(baris, t0, sekarang, diterima)
    g = hitung_sku(o, sesudah.get(k, {}), per.get(k, {}))

    def _p(b: BarisPesanan) -> dict:
        return {"marketplace": b.marketplace, "order_id": b.order_id, "qty": b.qty,
                "status": b.bucket, "resi": b.resi,
                "waktu": b.waktu.isoformat() if b.waktu else None,
                "keluar": b.keluar.isoformat() if b.keluar else None}

    terjual = [b for b in baris if b.keluar and o and b.keluar > o["at"]]
    dipesan = [b for b in baris if b.keluar is None and b.bucket in TERBUKA
               and (b.waktu is None or b.waktu >= sekarang - BATAS_TERBUKA)]
    return {
        "seller_sku": k,
        "gudang": {kk: (v.isoformat() if isinstance(v, datetime) else v) for kk, v in g.items()},
        "riwayat": [{"id": m.id, "jenis": m.jenis, "qty": m.qty, "ref": m.ref,
                     "catatan": m.catatan, "oleh": m.dibuat_oleh,
                     "at": m.dibuat_at.isoformat() if m.dibuat_at else None}
                    for m in riwayat],
        "terjual": [_p(b) for b in sorted(terjual, key=lambda b: b.keluar, reverse=True)][:100],
        "dipesan": [_p(b) for b in sorted(dipesan, key=lambda b: b.waktu or sekarang, reverse=True)],
        "retur_menunggu": [_p(b) for b in retur],
    }


async def _sku_dikenal(db: AsyncSession) -> set[str]:
    kanal, _ = await kumpulkan_stok(db)
    dikenal = set().union(*(set(v) for v in kanal.values())) if kanal else set()
    rows = (await db.execute(select(StokGudangMutasi.seller_sku).distinct())).all()
    return dikenal | {r.seller_sku for r in rows}


async def catat_mutasi(db: AsyncSession, jenis: str, items: list[dict],
                       catatan: str | None, oleh: str) -> list[dict]:
    """opname: qty = jumlah fisik terhitung. masuk/keluar: qty = banyaknya
    barang (selalu positif di masukan; keluar disimpan negatif)."""
    if jenis not in JENIS_MANUAL:
        raise MutasiTidakValid(f"jenis harus salah satu: {', '.join(JENIS_MANUAL)}")
    dikenal = await _sku_dikenal(db)
    baris, dilihat = [], set()
    for it in items:
        k = _kunci(it.get("seller_sku"))
        q = it.get("qty")
        if not k:
            raise MutasiTidakValid("seller_sku kosong")
        if k in dilihat:
            raise MutasiTidakValid(f"{k}: tercantum lebih dari sekali")
        dilihat.add(k)
        if k not in dikenal:
            raise MutasiTidakValid(f"{k}: SKU tidak dikenal di kanal mana pun")
        if not isinstance(q, int) or isinstance(q, bool):
            raise MutasiTidakValid(f"{k}: jumlah harus bilangan bulat")
        minimum = 0 if jenis == "opname" else 1
        if not minimum <= q <= MAKS_QTY:
            raise MutasiTidakValid(f"{k}: jumlah harus {minimum}–{MAKS_QTY:,}".replace(",", "."))
        baris.append({"seller_sku": k, "jenis": jenis, "qty": -q if jenis == "keluar" else q,
                      "catatan": (catatan or None), "dibuat_oleh": oleh})
    if baris:
        await db.execute(insert(StokGudangMutasi), baris)
    return [{"seller_sku": b["seller_sku"], "qty": abs(b["qty"])} for b in baris]


async def pratinjau_stok_awal(db: AsyncSession,
                              kanal_pilih: set[str] | None = None) -> dict:
    """Usulan opname awal untuk SKU yang belum pernah dihitung, diambil dari
    stok kanal. Stok kanal (yang diisi BigSeller) = tersedia = fisik − dipesan,
    jadi fisik awal = stok kanal + pesanan terbuka. Stok kanal yang dipakai =
    tertinggi di antara kanal aktif; SKU yang kanalnya tidak sama ditandai
    supaya bisa dihitung manual.

    `kanal_pilih` membatasi marketplace mana yang jadi patokan. Itu perlu
    karena "kanal berbeda" tidak selalu berarti kita tidak tahu stoknya:
    kanal yang BELUM diurus BigSeller (mis. Lazada yang baru dibuka, banyak
    listingnya sengaja bernilai 0) bukan saksi — memasukkannya hanya menandai
    ratusan SKU sebagai "perlu dihitung manual" padahal kanal yang benar-benar
    dicerminkan sudah sepakat.

    Stok kanal = TOTAL listing aktif, termasuk unit terkunci promo. Angka di
    luar promo (dipakai sampai 15 Okt 2026) membuat SKU yang sedang flash
    sale tercatat kurang sebanyak unit promonya — barang yang jelas ada di
    gudang hilang dari hitungan awal."""
    kanal, label = await kumpulkan_stok(db)
    gudang, _ = await hitung_gudang(db)
    semua = set().union(*(set(v) for v in kanal.values())) if kanal else set()
    usul = []
    for k in sorted(semua):
        g = gudang.get(k)
        if g and g["dihitung"]:
            continue
        aktif = {kk: kanal[kk][k]["total"] for kk in _urut_kanal(kanal)
                 if k in kanal[kk] and kanal[kk][k]["aktif"]
                 and (kanal_pilih is None or kk.split(":")[0] in kanal_pilih)}
        if not aktif:
            continue
        dipesan = g["dipesan"] if g else 0
        stok_kanal = max(aktif.values())
        usul.append({"seller_sku": k, "stok_kanal": aktif, "dipesan": dipesan,
                     "fisik_awal": stok_kanal + dipesan,
                     "kanal_sama": len(set(aktif.values())) == 1})
    return {"kanal_label": label, "jumlah": len(usul),
            "kanal_sama": sum(u["kanal_sama"] for u in usul),
            "kanal_tersedia": _urut_kanal({kk.split(":")[0] for kk in kanal}),
            "kanal_dipakai": _urut_kanal(kanal_pilih) if kanal_pilih else None,
            "usul": usul}


async def terapkan_stok_awal(db: AsyncSession, seller_skus: list[str] | None,
                             oleh: str,
                             kanal_pilih: set[str] | None = None) -> list[dict]:
    """Catat usulan pratinjau sebagai opname awal. Dihitung ulang di server
    (angka dari klien tidak dipercaya) dan hanya untuk SKU yang masih belum
    pernah dihitung — memanggil dua kali tidak menimpa hitungan sungguhan.

    `kanal_pilih` HARUS sama dengan yang dipakai saat pratinjau: angka yang
    dicatat dihitung ulang di sini, jadi pilihan kanal yang berbeda akan
    mencatat angka yang berbeda dari yang dilihat pengguna."""
    pratinjau = await pratinjau_stok_awal(db, kanal_pilih)
    pilih = None if seller_skus is None else {_kunci(s) for s in seller_skus if _kunci(s)}
    baris = []
    for u in pratinjau["usul"]:
        if pilih is not None and u["seller_sku"] not in pilih:
            continue
        sumber = ", ".join(f"{LABEL_MP.get(kk.split(':')[0], kk)} {v}"
                           for kk, v in u["stok_kanal"].items())
        baris.append({"seller_sku": u["seller_sku"], "jenis": "opname", "qty": u["fisik_awal"],
                      "dibuat_oleh": oleh,
                      "catatan": f"stok awal dari kanal ({sumber}) + {u['dipesan']} dipesan"})
    if baris:
        await db.execute(insert(StokGudangMutasi), baris)
    return [{"seller_sku": b["seller_sku"], "fisik_awal": b["qty"]} for b in baris]


async def daftar_retur(db: AsyncSession) -> list[dict]:
    _, retur = await hitung_gudang(db)
    grup: dict[tuple[str, str], dict] = {}
    for b in retur:
        g = grup.setdefault((b.marketplace, b.order_id), {
            "marketplace": b.marketplace, "order_id": b.order_id, "resi": b.resi,
            "status": b.bucket, "keluar": b.keluar, "batal": b.batal, "items": [],
            "sumber": b.sumber, "resi_retur": b.resi_retur,
        })
        g["resi"] = g["resi"] or b.resi
        g["batal"] = max(filter(None, (g["batal"], b.batal)), default=None)
        for it in g["items"]:
            if it["seller_sku"] == b.sku:
                it["qty"] += b.qty
                break
        else:
            g["items"].append({"seller_sku": b.sku, "qty": b.qty, "nama": b.nama})
    hasil = sorted(grup.values(), key=lambda g: g["batal"] or g["keluar"], reverse=True)
    for g in hasil:
        g["keluar"] = g["keluar"].isoformat() if g["keluar"] else None
        g["batal"] = g["batal"].isoformat() if g["batal"] else None
    return hasil


async def terima_retur(db: AsyncSession, marketplace: str, order_id: str,
                       items: list[dict], catatan: str | None, oleh: str) -> list[dict]:
    """Catat barang retur yang sudah tiba di gudang (qty 0 = paket diterima
    tetapi barang tidak layak jual / sudah terhitung di opname)."""
    alias = await _peta_alias(db)
    _, kolom = _kolom_pesanan()
    rows = (await db.execute(
        select(*kolom).where(CleanSales.marketplace == marketplace,
                             CleanSales.order_id == order_id)
    )).all()
    pesanan = [b for r in rows if (b := _baris(r, alias)) is not None]
    if not pesanan:
        raise MutasiTidakValid("Pesanan tidak ditemukan")
    rp = (await _muat_retur_pembeli(
        db, datetime.now(timezone.utc) - BATAS_RETUR - JEDA_KIRIM_MAKS, alias, order_id)
    ).get((marketplace, order_id))
    kembali = {}
    for b in pesanan:
        ikut = b.bucket in KEMBALI or (rp is not None and (rp.sku is None or b.sku in rp.sku))
        if ikut and b.keluar is not None:
            kembali[b.sku] = kembali.get(b.sku, 0) + b.qty
    if not kembali:
        raise MutasiTidakValid("Pesanan ini belum tercatat batal/retur setelah dikirim, "
                               "tunggu sinkron pesanan berikutnya.")
    ref = ref_retur(marketplace, order_id)
    baris, dilihat = [], set()
    for it in items:
        k = _kunci(it.get("seller_sku"))
        q = it.get("qty")
        if not k or k not in kembali:
            raise MutasiTidakValid(f"{k or '?'}: bukan barang retur pesanan ini")
        if k in dilihat:
            raise MutasiTidakValid(f"{k}: tercantum lebih dari sekali")
        dilihat.add(k)
        if not isinstance(q, int) or isinstance(q, bool) or not 0 <= q <= kembali[k]:
            raise MutasiTidakValid(f"{k}: jumlah harus 0–{kembali[k]}")
        baris.append({"seller_sku": k, "jenis": "retur_masuk", "qty": q, "ref": ref,
                      "catatan": (catatan or None), "dibuat_oleh": oleh})
    try:
        async with db.begin_nested():
            await db.execute(insert(StokGudangMutasi), baris)
    except IntegrityError:
        raise ReturSudahDiterima("Retur pesanan ini sudah pernah diterima.")
    return [{"seller_sku": b["seller_sku"], "qty": b["qty"]} for b in baris]
