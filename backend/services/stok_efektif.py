"""
Stok efektif per SKU — SATU definisi untuk setiap fitur yang menilai stok.

Sebelumnya lima fitur menghitung stoknya sendiri-sendiri:
  - Stok Produk (/report/inventory-status): TikTok & Shopee saja, SKU mentah
  - Rekomendasi Restock: maks SEMUA listing, termasuk yang dibekukan
  - Perlu Tindakan "stockout": snapshot TikTok saja, status apa pun
  - Perlu Tindakan "stok timpang": TikTok vs Shopee saja, tanpa alias
  - Peluang Penjualan "stok tipis": per marketplace
Tidak satu pun membaca Stok Gudang atau (kecuali Restock) Lazada. Akibatnya
Dasbor menyuruh "restock segera: Freesia Dress Merah" karena stok TikTok-nya 0,
padahal Lazada memajang 65 dan gudang menghitung 60.

Aturan, berurutan:
  1. SKU yang sudah dihitung di Stok Gudang → `tersedia` gudang (fisik −
     pesanan terbuka). Itu juga angka yang dikirim ke semua kanal.
  2. Belum dihitung → stok TERBESAR di antara kanal aktif (TikTok, Shopee,
     Lazada; per toko). Kanal-kanal itu memajang gudang yang SAMA (dicerminkan
     BigSeller): menjumlahkannya = dobel hitung, dan kanal yang lebih rendah
     sedang tertinggal, bukan habis.
  3. Belum dihitung dan tanpa kanal aktif → None: tidak dijual di mana pun,
     tidak dinilai.

Stok sebuah kanal = TOTAL listing aktifnya (`stock_qty`), termasuk unit yang
dikunci promo. Unit itu masih di gudang dan terjual lewat promo; memakai angka
"di luar promo" membuat SKU yang sedang flash sale tampak habis. Total juga
yang ditulis mesin pengirim stok, jadi kanal ↔ gudang selalu dibandingkan
dalam satuan yang sama.

Kunci = SKU huruf kecil dengan alias sudah dipetakan ke SKU master — sama
dengan Sinkron Stok dan Stok Gudang, sehingga semua halaman menyebut angka
yang sama untuk SKU yang sama.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import CleanSales, MasterSKU
from services.status_pesanan import STATUS_BUCKET
from services.stock_sync import _kunci, _muat_gudang, _peta_alias, kumpulkan_stok

logger = get_logger(__name__)

STOK_RENDAH = 5     # stok efektif di bawah ini = menipis
TOLERANSI = 2       # beda kanal ≤ ini dianggap pesanan yang sedang berjalan


@dataclass
class StokSku:
    sku: str
    tampil: str
    nama: str | None
    stok: int | None              # stok efektif; None = tidak dinilai
    sumber: str | None            # "gudang" | "kanal" | None
    kanal: dict[str, int] = field(default_factory=dict)
    terkunci: dict[str, int] = field(default_factory=dict)
    per_mp: dict[str, int] = field(default_factory=dict)
    dilihat: dict[str, str] = field(default_factory=dict)
    gudang: dict | None = None


def nilai(per: dict[str, dict], gudang: dict | None) -> tuple[int | None, str | None]:
    if gudang and gudang.get("dihitung"):
        return int(gudang["tersedia"]), "gudang"
    aktif = [e["total"] for e in per.values() if e["aktif"]]
    if aktif:
        return max(aktif), "kanal"
    return None, None


def kanal_kosong(s: StokSku) -> list[str]:
    if not s.stok:
        return []
    return [kk for kk, v in s.kanal.items() if v == 0]


def status(s: StokSku) -> str:
    """stockout | timpang | low | mismatched | healthy — urutan menentukan.

    `timpang` sengaja di atas `low`/`mismatched`: satu kanal nol sementara
    barangnya ada adalah ketimpangan paling mahal (omzet hilang di kanal itu),
    dan dulu tenggelam sebagai "stockout".
    """
    if s.stok == 0:
        return "stockout"
    if kanal_kosong(s):
        return "timpang"
    if s.stok is not None and s.stok < STOK_RENDAH:
        return "low"
    if s.stok is not None and any(abs(v - s.stok) > TOLERANSI for v in s.kanal.values()):
        return "mismatched"
    return "healthy"


def bangun(kanal: dict[str, dict[str, dict]], gudang: dict[str, dict],
           ejaan_master: dict[str, str] | None = None) -> dict[str, StokSku]:
    """Gabungkan kanal + gudang per SKU (fungsi murni — diuji tanpa DB).

    SKU yang ikut: punya listing (aktif atau tidak) di kanal mana pun, atau
    sudah dihitung di gudang meski tidak dipajang di mana pun.
    """
    ejaan_master = ejaan_master or {}
    semua = set().union(*(set(v) for v in kanal.values())) if kanal else set()
    semua |= {k for k, g in gudang.items() if g.get("dihitung")}

    hasil: dict[str, StokSku] = {}
    for k in sorted(semua):
        per = {kk: kanal[kk][k] for kk in sorted(kanal) if k in kanal[kk]}
        g = gudang.get(k)
        stok, sumber = nilai(per, g)
        aktif = {kk: e for kk, e in per.items() if e["aktif"]}

        per_mp: dict[str, int] = {}
        dilihat: dict[str, str] = {}
        for e in aktif.values():
            mp = e["marketplace"]
            per_mp[mp] = max(per_mp.get(mp, 0), e["total"])
        for e in per.values():
            for l in e["listing"]:
                if l.get("dilihat") and l["dilihat"] > dilihat.get(e["marketplace"], ""):
                    dilihat[e["marketplace"]] = l["dilihat"]

        nama = (next((e["nama"] for kk, e in per.items()
                      if kk.startswith("tiktok") and e["nama"]), None)
                or next((e["nama"] for e in per.values() if e["nama"]), None))
        tampil = (ejaan_master.get(k)
                  or next((e["sku_asli"] for e in per.values() if e.get("sku_asli")), None)
                  or k)
        hasil[k] = StokSku(
            sku=k, tampil=tampil, nama=nama, stok=stok, sumber=sumber,
            kanal={kk: e["total"] for kk, e in aktif.items()},
            terkunci={kk: e["terkunci"] for kk, e in aktif.items() if e["terkunci"]},
            per_mp=per_mp, dilihat=dilihat,
            gudang=({"fisik": g["fisik"], "dipesan": g["dipesan"], "tersedia": g["tersedia"]}
                    if g and g.get("dihitung") else None),
        )
    return hasil


async def _ejaan_master(db: AsyncSession) -> dict[str, str]:
    try:
        rows = (await db.execute(select(MasterSKU.seller_sku))).scalars().all()
    except Exception as e:
        await db.rollback()
        logger.warning("master_sku tidak terbaca: %s", str(e)[:120])
        return {}
    return {k: str(s).strip() for s in rows if (k := _kunci(s))}


async def muat(db: AsyncSession) -> tuple[dict[str, StokSku], dict[str, str]]:
    kanal, label = await kumpulkan_stok(db)
    gudang = await _muat_gudang(db)
    return bangun(kanal, gudang, await _ejaan_master(db)), label


async def kecepatan(db: AsyncSession, hari: int) -> dict[str, float]:
    """Unit terjual per 30 hari, per kunci SKU (alias-aware), dari `hari`
    terakhir. Pesanan palsu dan yang dibatalkan tidak menghabiskan stok, jadi
    tidak dihitung.

    Dulu kecepatan dicocokkan lewat SKU mentah: SKU yang ditulis beda di
    Shopee kehilangan penjualan Shopee-nya dan tampak lebih lambat dari
    kenyataan.
    """
    sejak = datetime.now(timezone.utc) - timedelta(days=hari)
    waktu = func.coalesce(CleanSales.paid_time, CleanSales.created_at)
    rows = (await db.execute(
        select(CleanSales.marketplace, CleanSales.seller_sku,
               func.sum(CleanSales.quantity).label("qty"))
        .where(waktu >= sejak,
               CleanSales.is_fake_order.is_not(True),
               STATUS_BUCKET != "dibatalkan")
        .group_by(CleanSales.marketplace, CleanSales.seller_sku)
    )).all()
    alias = await _peta_alias(db)
    jumlah: dict[str, float] = {}
    for r in rows:
        k0 = _kunci(r.seller_sku)
        if not k0:
            continue
        k = alias.get((r.marketplace, k0), k0)
        jumlah[k] = jumlah.get(k, 0.0) + float(r.qty or 0)
    faktor = 30.0 / hari
    return {k: v * faktor for k, v in jumlah.items()}


# Sama dengan halaman Pesanan: batas kirim > 7 hari setelah bayar = pre-order.
PRE_ORDER_SETELAH = timedelta(days=7)


async def pre_order(db: AsyncSession, hari: int) -> dict[str, dict[str, float]]:
    sejak = datetime.now(timezone.utc) - timedelta(days=hari)
    waktu = func.coalesce(CleanSales.paid_time, CleanSales.created_at)
    po = (CleanSales.shipping_due_time - CleanSales.paid_time) > PRE_ORDER_SETELAH
    rows = (await db.execute(
        select(CleanSales.marketplace, CleanSales.seller_sku,
               func.sum(CleanSales.quantity).label("qty"),
               func.sum(CleanSales.quantity).filter(po).label("po"),
               func.sum(CleanSales.quantity).filter(po, STATUS_BUCKET == "diproses").label("tunggu"))
        .where(waktu >= sejak, CleanSales.is_fake_order.is_not(True), STATUS_BUCKET != "dibatalkan")
        .group_by(CleanSales.marketplace, CleanSales.seller_sku)
    )).all()
    alias = await _peta_alias(db)
    out: dict[str, dict[str, float]] = {}
    for r in rows:
        k0 = _kunci(r.seller_sku)
        if not k0:
            continue
        e = out.setdefault(alias.get((r.marketplace, k0), k0), {"qty": 0.0, "po": 0.0, "tunggu": 0.0})
        e["qty"] += float(r.qty or 0)
        e["po"] += float(r.po or 0)
        e["tunggu"] += float(r.tunggu or 0)
    return out


async def terakhir_terjual(db: AsyncSession) -> dict[str, datetime]:
    waktu = func.coalesce(CleanSales.paid_time, CleanSales.created_at)
    rows = (await db.execute(
        select(CleanSales.marketplace, CleanSales.seller_sku, func.max(waktu).label("terakhir"))
        .where(CleanSales.is_fake_order.is_not(True), STATUS_BUCKET != "dibatalkan")
        .group_by(CleanSales.marketplace, CleanSales.seller_sku)
    )).all()
    alias = await _peta_alias(db)
    out: dict[str, datetime] = {}
    for r in rows:
        k0 = _kunci(r.seller_sku)
        if not k0 or r.terakhir is None:
            continue
        k = alias.get((r.marketplace, k0), k0)
        t = r.terakhir if r.terakhir.tzinfo else r.terakhir.replace(tzinfo=timezone.utc)
        if k not in out or t > out[k]:
            out[k] = t
    return out
