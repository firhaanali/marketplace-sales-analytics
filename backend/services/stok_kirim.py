"""
Mesin pengirim stok — mencerminkan TERSEDIA Stok Gudang ke setiap listing
aktif di semua kanal. Pengganti fungsi inti BigSeller.

Gerbang (semuanya harus lolos sebelum satu angka pun dikirim):
  1. settings.STOK_KIRIM_AKTIF — saklar utama, bawaan MATI. Dinyalakan hanya
     setelah BigSeller dimatikan; dua sistem yang sama-sama menulis stok saling
     menimpa, dan yang rusak adalah angka stok itu sendiri.
  2. Bukan staging — token di DB salinan adalah token toko sungguhan.
  3. SKU sudah dihitung di Stok Gudang. Saran "stok tertinggi antar kanal"
     tidak pernah dikirim: dipakai terus-menerus ia mengembalikan pesanan
     kanal lain → oversell (CLAUDE.md pitfall #10).
  4. Per listing: aktif; target tidak di bawah stok terkunci promo (ditolak
     marketplace); TikTok punya tepat satu warehouse_id (alamat tulisnya).

Angka yang dibandingkan dan ditulis = stok TOTAL listing (stock_qty, stok
terkunci promo termasuk di dalamnya) — field yang benar-benar diubah oleh API.
Membandingkan dengan "total − terkunci" membuat SKU yang ikut flash sale
selalu tampak berbeda dan dikirim ulang tanpa henti.

Satu pengiriman pada satu waktu (asyncio.Lock; Railway satu replika) —
manual dan otomatis tidak boleh saling mendahului. Setiap listing yang
dikirim dicatat di stok_kirim_log, berhasil maupun gagal.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime, timedelta, timezone
from dataclasses import asdict, dataclass, field

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings
from models.models import (LazadaStockSnapshot, ShopeeStockSnapshot, StokKirimLog,
                           TikTokStockSnapshot)
from services.stock_sync import _LAZADA_PER_PANGGILAN, _urut_kanal, kumpulkan_stok

logger = get_logger(__name__)

# Jeda antar panggilan tulis — kuota API dibagi dengan sinkron pesanan & stok.
JEDA_PANGGILAN_S = 0.4
# Rem darurat cermin OTOMATIS: lebih dari ini listing berubah dalam satu putaran
# hampir pasti tanda data rusak (mis. sinkron pesanan keliru menandai banyak
# pesanan terkirim → stok gudang anjlok → semua kanal di-nol-kan). Pengiriman
# manual tidak dibatasi — manusia sudah melihat pratinjaunya.
BATAS_OTOMATIS = 150

_KUNCI = asyncio.Lock()


class KirimDitolak(Exception):
    ...


class RemDarurat(KirimDitolak):
    ...


@dataclass(frozen=True)
class Perubahan:
    seller_sku: str
    kanal: str
    marketplace: str
    shop_id: str
    produk_id: str
    varian_id: str
    dari: int
    menjadi: int
    gudang_id: str | None = None


@dataclass
class Panggilan:
    marketplace: str
    shop_id: str
    produk_id: str | None
    items: list[Perubahan] = field(default_factory=list)


def susun_perubahan(kanal: dict[str, dict[str, dict]], gudang: dict[str, dict],
                    pilih: set[str] | None = None) -> tuple[list[Perubahan], list[dict], dict]:
    """Listing mana yang harus diubah agar sama dengan tersedia gudang.

    Returns (perubahan, dilewati, info). `dilewati` = listing yang berbeda
    tetapi tidak boleh/tidak bisa dikirim, beserta alasannya.
    """
    perubahan: list[Perubahan] = []
    dilewati: list[dict] = []
    belum: set[str] = set()
    ganda: list[dict] = []
    for kk in _urut_kanal(kanal):
        for sku in sorted(kanal[kk]):
            if pilih is not None and sku not in pilih:
                continue
            e = kanal[kk][sku]
            g = gudang.get(sku)
            if not g or not g.get("dihitung"):
                belum.add(sku)
                continue
            aktif = [listing for listing in e["listing"] if listing["aktif"]]
            if not aktif:
                continue
            target = int(g["tersedia"])
            if len(aktif) > 1:
                # Tiap listing bisa dibeli sendiri-sendiri: keduanya diisi target,
                # jadi barang yang ditawarkan berlipat sampai cermin berikutnya.
                ganda.append({"seller_sku": sku, "kanal": kk, "listing": len(aktif)})
            for listing in aktif:
                if listing["stok_total"] == target:
                    continue
                alasan, gudang_id = None, None
                if not e.get("shop_id"):
                    alasan = "shop_id listing kosong, jalankan refresh inventory"
                elif target < listing["terkunci"]:
                    alasan = (f"di bawah stok terkunci promo ({listing['terkunci']}), "
                              "marketplace akan menolak")
                elif e["marketplace"] == "tiktok":
                    gd = listing.get("gudang") or []
                    if not gd:
                        alasan = "warehouse_id TikTok belum terbaca, jalankan refresh inventory TikTok"
                    elif len(gd) > 1:
                        alasan = f"tersebar di {len(gd)} gudang TikTok, perlu aturan pembagian"
                    else:
                        gudang_id = str(gd[0]["warehouse_id"])
                if alasan:
                    dilewati.append({"seller_sku": sku, "kanal": kk, "varian_id": listing["varian_id"],
                                     "dari": listing["stok_total"], "menjadi": target,
                                     "alasan": alasan})
                    continue
                perubahan.append(Perubahan(
                    seller_sku=sku, kanal=kk, marketplace=e["marketplace"],
                    shop_id=str(e["shop_id"]), produk_id=listing["produk_id"],
                    varian_id=listing["varian_id"], dari=listing["stok_total"],
                    menjadi=target, gudang_id=gudang_id,
                ))
    return perubahan, dilewati, {"belum_dihitung": sorted(belum), "ganda": ganda}


def kelompokkan(perubahan: list[Perubahan]) -> list[Panggilan]:
    grup: dict[tuple, Panggilan] = {}
    lazada: dict[str, list[Perubahan]] = {}
    for p in perubahan:
        if p.marketplace == "lazada":
            lazada.setdefault(p.shop_id, []).append(p)
            continue
        kunci = (p.marketplace, p.shop_id, p.produk_id)
        grup.setdefault(kunci, Panggilan(p.marketplace, p.shop_id, p.produk_id)).items.append(p)
    hasil = list(grup.values())
    for shop_id, items in lazada.items():
        for i in range(0, len(items), _LAZADA_PER_PANGGILAN):
            hasil.append(Panggilan("lazada", shop_id, None, items[i:i + _LAZADA_PER_PANGGILAN]))
    return hasil


def model_id_shopee(p: Perubahan) -> int:
    """Item Shopee tanpa varian disimpan di snapshot dengan model_id = item_id
    (kunci tabel); API update_stock memintanya sebagai model_id 0."""
    return 0 if p.varian_id == p.produk_id else int(p.varian_id)


def payload(pg: Panggilan) -> list[dict]:
    if pg.marketplace == "tiktok":
        return [{"id": p.varian_id,
                 "inventory": [{"warehouse_id": p.gudang_id, "quantity": p.menjadi}]}
                for p in pg.items]
    if pg.marketplace == "shopee":
        return [{"model_id": model_id_shopee(p), "seller_stock": [{"stock": p.menjadi}]}
                for p in pg.items]
    return [{"sku_id": p.varian_id, "quantity": p.menjadi} for p in pg.items]


def gagal_shopee(pg: Panggilan, resp: dict) -> dict[str, str]:
    """varian_id → alasan, dari failure_list balasan update_stock (gagal
    sebagian: panggilan sukses, sebagian model ditolak)."""
    gagal = {}
    for f in ((resp or {}).get("response") or {}).get("failure_list") or []:
        mid = f.get("model_id")
        for p in pg.items:
            if mid is not None and model_id_shopee(p) == int(mid):
                gagal[p.varian_id] = str(f.get("failed_reason") or "ditolak Shopee")
    return gagal


def sidik(perubahan: list[Perubahan]) -> str:
    """Sidik jari persis apa yang akan dikirim. Token konfirmasi membawanya;
    eksekusi menghitung ulang dan menolak bila berbeda — angka yang sudah
    berubah sejak pratinjau tidak pernah dikirim."""
    baris = sorted((p.kanal, p.produk_id, p.varian_id, p.dari, p.menjadi) for p in perubahan)
    return hashlib.sha256(json.dumps(baris).encode()).hexdigest()[:32]


def alasan_mati() -> str | None:
    if settings.is_staging:
        return ("Mode staging: pengiriman stok dimatikan, token di staging adalah "
                "token toko sungguhan.")
    if not settings.STOK_KIRIM_AKTIF:
        return ("Pengiriman stok belum dinyalakan (STOK_KIRIM_AKTIF). Nyalakan hanya "
                "setelah BigSeller dimatikan.")
    return None


def _klien(marketplace: str):
    if marketplace == "tiktok":
        from services.tiktok_client import TikTokClient
        return TikTokClient
    if marketplace == "shopee":
        from services.shopee_client import ShopeeClient
        return ShopeeClient
    from services.lazada_client import LazadaClient
    return LazadaClient


async def _panggil(client, pg: Panggilan) -> list[tuple[Perubahan, bool, str | None]]:
    if pg.marketplace == "tiktok":
        await client.update_inventory(pg.produk_id, payload(pg))
        return [(p, True, None) for p in pg.items]
    if pg.marketplace == "shopee":
        resp = await client.update_stock(int(pg.produk_id), payload(pg))
        gagal = gagal_shopee(pg, resp)
        return [(p, p.varian_id not in gagal, gagal.get(p.varian_id)) for p in pg.items]
    await client.update_price_quantity(payload(pg))
    return [(p, True, None) for p in pg.items]


async def _jalankan(client, pg: Panggilan) -> list[tuple[Perubahan, bool, str | None]]:
    try:
        return await _panggil(client, pg)
    except Exception as e:
        if pg.marketplace == "lazada" and len(pg.items) > 1:
            # Satu SKU bermasalah menggagalkan satu batch Lazada. Ulangi satu per
            # satu supaya SKU lain tetap terkirim (dan yang rusak ketahuan).
            hasil = []
            for p in pg.items:
                await asyncio.sleep(JEDA_PANGGILAN_S)
                hasil.extend(await _jalankan(client, Panggilan("lazada", pg.shop_id, None, [p])))
            return hasil
        pesan = str(e)[:300]
        logger.warning("Kirim stok %s produk=%s gagal: %s", pg.marketplace, pg.produk_id, pesan)
        return [(p, False, pesan) for p in pg.items]


async def _perbarui_snapshot(db: AsyncSession, berhasil: list[Perubahan]) -> None:
    """Angka yang baru dikirim jadi angka terakhir yang diketahui, supaya
    halaman & putaran cermin berikutnya tidak mengirim ulang. Refresh
    inventory berikutnya tetap membaca angka sebenarnya dari marketplace."""
    for p in berhasil:
        if p.marketplace == "tiktok":
            await db.execute(
                update(TikTokStockSnapshot)
                .where(TikTokStockSnapshot.tiktok_sku_id == p.varian_id)
                .values(stock_qty=p.menjadi,
                        stock_available=func.greatest(
                            p.menjadi - func.coalesce(TikTokStockSnapshot.stock_committed, 0), 0),
                        gudang=[{"warehouse_id": p.gudang_id, "quantity": p.menjadi}]))
        elif p.marketplace == "shopee":
            await db.execute(
                update(ShopeeStockSnapshot)
                .where(ShopeeStockSnapshot.shopee_model_id == int(p.varian_id))
                .values(stock_qty=p.menjadi,
                        stock_available=func.greatest(
                            p.menjadi - func.coalesce(ShopeeStockSnapshot.stock_reserved, 0), 0)))
        else:
            await db.execute(
                update(LazadaStockSnapshot)
                .where(LazadaStockSnapshot.lazada_sku_id == p.varian_id)
                .values(stock_qty=p.menjadi, stock_available=p.menjadi))


async def kirim(db: AsyncSession, perubahan: list[Perubahan], *, sumber: str,
                oleh: str | None = None) -> dict:
    mati = alasan_mati()
    if mati:
        raise KirimDitolak(mati)
    if _KUNCI.locked():
        raise KirimDitolak("Pengiriman stok lain sedang berjalan, coba lagi sebentar.")
    async with _KUNCI:
        hasil: list[tuple[Perubahan, bool, str | None]] = []
        per_toko: dict[tuple[str, str], list[Panggilan]] = {}
        for pg in kelompokkan(perubahan):
            per_toko.setdefault((pg.marketplace, pg.shop_id), []).append(pg)
        for (mp, shop_id), daftar in per_toko.items():
            try:
                client = await _klien(mp).from_db(db, shop_id)
            except Exception as e:
                pesan = f"token toko: {str(e)[:250]}"
                hasil.extend((p, False, pesan) for pg in daftar for p in pg.items)
                continue
            async with client:
                for i, pg in enumerate(daftar):
                    if i:
                        await asyncio.sleep(JEDA_PANGGILAN_S)
                    hasil.extend(await _jalankan(client, pg))

        if hasil:
            await db.execute(insert(StokKirimLog), [
                {"sumber": sumber, "oleh": oleh, "seller_sku": p.seller_sku, "kanal": p.kanal,
                 "marketplace": p.marketplace, "shop_id": p.shop_id, "produk_id": p.produk_id,
                 "varian_id": p.varian_id, "dari": p.dari, "menjadi": p.menjadi,
                 "status": "ok" if ok else "gagal", "pesan": pesan}
                for p, ok, pesan in hasil
            ])
        await _perbarui_snapshot(db, [p for p, ok, _ in hasil if ok])
        await db.commit()

    n_ok = sum(1 for _, ok, _ in hasil if ok)
    return {
        "ok": n_ok,
        "gagal": len(hasil) - n_ok,
        "hasil": [{**asdict(p), "status": "ok" if ok else "gagal", "pesan": pesan}
                  for p, ok, pesan in hasil],
    }


async def _bahan(db: AsyncSession, pilih: set[str] | None):
    # Impor di sini: stok_gudang mengimpor modul stock_sync yang juga dipakai di atas.
    from services.stok_gudang import hitung_gudang
    # Writes to the stores: never from a cached read (services/cache_tabel.py).
    kanal, label = await kumpulkan_stok(db, segar=True)
    gudang, _ = await hitung_gudang(db, segar=True)
    perubahan, dilewati, info = susun_perubahan(kanal, gudang, pilih)
    return label, perubahan, dilewati, info


async def pratinjau(db: AsyncSession, pilih: set[str] | None = None) -> dict:
    label, perubahan, dilewati, info = await _bahan(db, pilih)
    panggilan: dict[str, int] = {}
    for pg in kelompokkan(perubahan):
        kk = next((p.kanal for p in pg.items), pg.marketplace)
        panggilan[kk] = panggilan.get(kk, 0) + 1
    return {
        "aktif": alasan_mati() is None,
        "alasan_mati": alasan_mati(),
        "otomatis": bool(settings.STOK_KIRIM_AKTIF and settings.STOK_CERMIN_OTOMATIS),
        "kanal_label": label,
        "perubahan": [asdict(p) for p in perubahan],
        "dilewati": dilewati,
        "ganda": info["ganda"],
        "belum_dihitung": len(info["belum_dihitung"]),
        "panggilan_api": panggilan,
        "sidik": sidik(perubahan),
    }


async def kirim_dari_pratinjau(db: AsyncSession, pilih: set[str] | None, sidik_pratinjau: str,
                               *, oleh: str) -> dict:
    _, perubahan, _, _ = await _bahan(db, pilih)
    if sidik(perubahan) != sidik_pratinjau:
        raise KirimDitolak("Stok berubah sejak pratinjau (pesanan baru, hitung fisik, atau "
                           "refresh inventory), muat ulang pratinjau lalu kirim lagi.")
    if not perubahan:
        return {"ok": 0, "gagal": 0, "hasil": []}
    return await kirim(db, perubahan, sumber="manual", oleh=oleh)


def nilai_kesiapan(ringkas: dict, n_perubahan: int, *, staging: bool, kirim_aktif: bool,
                   cermin_otomatis: bool, sync_menit: int) -> dict:
    """Daftar periksa sebelum BigSeller dimatikan. status: ok | peringatan | blok.
    Hanya membaca — tidak mengirim apa pun. `siap` = tidak ada yang berstatus blok."""
    def cek(kunci, judul, ok, nilai, status_gagal, saran):
        return {"kunci": kunci, "judul": judul, "status": "ok" if ok else status_gagal,
                "nilai": nilai, "saran": None if ok else saran}

    daftar = [
        cek("dihitung", "SKU belum dihitung",
            ringkas["belum_dihitung"] == 0, ringkas["belum_dihitung"], "blok",
            "SKU yang belum dihitung tidak dikirim, tapi tetap dikelola BigSeller "
            "sampai ada opname, isi dulu (Stok Gudang → tab Stok → 'Isi dari stok kanal')."),
        cek("minus", "Stok gudang minus",
            ringkas["minus"] == 0, ringkas["minus"], "blok",
            "Minus berarti opname salah atau barang keluar belum tercatat, perbaiki sebelum dicerminkan."),
        cek("selisih", "Gudang beda dengan kanal",
            ringkas["beda_kanal"] == 0, ringkas["beda_kanal"], "peringatan",
            "Selisih yang menetap (bukan jeda sinkron) = salah hitung di gudang atau kanal. Selidiki dulu."),
        cek("retur", "Retur belum diterima",
            ringkas["retur_menunggu"] == 0, ringkas["retur_menunggu"], "peringatan",
            "Retur yang belum diterima membuat stok gudang kurang dari fisik."),
        cek("basi", "Pesanan terbuka basi",
            ringkas["basi"] == 0, ringkas["basi"], "peringatan",
            "Pesanan terbuka >30 hari ikut mengurangi tersedia dan tidak pernah lepas."),
        cek("staging", "Lingkungan staging", not staging, staging, "blok",
            "Staging memakai token toko sungguhan, pengiriman selalu ditolak di sana."),
        cek("jendela", "Jendela sinkron pesanan (menit)",
            (not cermin_otomatis) or sync_menit <= 15, sync_menit, "peringatan",
            "Cermin otomatis butuh SYNC_PESANAN_MENIT ≈15; jendela panjang = peluang oversell."),
    ]
    return {
        "siap": all(c["status"] != "blok" for c in daftar),
        "periksa": daftar,
        "perubahan_menunggu": n_perubahan,
        "kirim_pertama_manual": n_perubahan > BATAS_OTOMATIS,
        "saklar": {"STOK_KIRIM_AKTIF": kirim_aktif, "STOK_CERMIN_OTOMATIS": cermin_otomatis,
                   "SYNC_PESANAN_MENIT": sync_menit},
    }


async def kesiapan(db: AsyncSession) -> dict:
    from services.stok_gudang import muat_produk
    ringkas = (await muat_produk(db, per_page=1))["ringkasan"]
    n = len((await pratinjau(db))["perubahan"])
    return nilai_kesiapan(ringkas, n, staging=settings.is_staging,
                          kirim_aktif=settings.STOK_KIRIM_AKTIF,
                          cermin_otomatis=settings.STOK_CERMIN_OTOMATIS,
                          sync_menit=settings.SYNC_PESANAN_MENIT)


async def cerminkan(db: AsyncSession, *, batas: int | None = BATAS_OTOMATIS) -> dict:
    _, perubahan, dilewati, _ = await _bahan(db, None)
    if batas is not None and len(perubahan) > batas:
        raise RemDarurat(f"Rem darurat: {len(perubahan)} listing akan diubah sekaligus "
                           f"(batas {batas}). Periksa Stok Gudang lalu kirim manual.")
    if not perubahan:
        return {"ok": 0, "gagal": 0, "hasil": [], "dilewati": len(dilewati)}
    hasil = await kirim(db, perubahan, sumber="otomatis")
    return {**hasil, "dilewati": len(dilewati)}


async def log_terakhir(db: AsyncSession, limit: int = 100, sku: str | None = None) -> list[dict]:
    q = select(StokKirimLog).order_by(StokKirimLog.dibuat_at.desc(), StokKirimLog.id.desc())
    if sku:
        q = q.where(StokKirimLog.seller_sku == sku.strip().lower())
    rows = (await db.execute(q.limit(limit))).scalars().all()
    return [{"id": r.id, "at": r.dibuat_at.isoformat() if r.dibuat_at else None,
             "sumber": r.sumber, "oleh": r.oleh, "seller_sku": r.seller_sku, "kanal": r.kanal,
             "dari": r.dari, "menjadi": r.menjadi, "status": r.status, "pesan": r.pesan}
            for r in rows]


async def gagal_berulang(db: AsyncSession, ambang: int = 3, jendela_jam: int = 6) -> list[dict]:
    """Listing yang `ambang` pengiriman TERAKHIRNYA semua gagal (dalam `jendela_jam`). Satu kegagalan
    sesekali ditangani putaran berikutnya (snapshot dibaca ulang lalu dikirim lagi); gagal berulang
    berarti ada yang rusak di sisi marketplace (promo mengunci stok, varian salah, token) dan perlu mata manusia."""
    rows = (await db.execute(text("""
        SELECT seller_sku, kanal, COUNT(*) AS n, MAX(pesan) AS pesan, MAX(dibuat_at) AS terakhir
        FROM (SELECT seller_sku, kanal, status, pesan, dibuat_at,
                     ROW_NUMBER() OVER (PARTITION BY seller_sku, kanal ORDER BY dibuat_at DESC, id DESC) AS rn
              FROM stok_kirim_log
              WHERE dibuat_at > now() - make_interval(hours => :jam)) t
        WHERE rn <= :ambang
        GROUP BY seller_sku, kanal
        HAVING COUNT(*) = :ambang AND BOOL_AND(status = 'gagal')
        ORDER BY seller_sku, kanal
    """), {"jam": jendela_jam, "ambang": ambang})).all()
    return [{"seller_sku": r.seller_sku, "kanal": r.kanal, "pesan": (r.pesan or "")[:120]} for r in rows]


def alasan_tahan(terakhir: list[tuple], sekarang: datetime, jendela_menit: int) -> str | None:
    """Alasan menahan kirim per-SKU: sinkron pesanan terbaru tiap toko harus berhasil dan segar.
    `terakhir` = [(marketplace, shop_id, status, waktu)] terbaru per toko. Pesanan yang belum terbaca
    membuat `tersedia` terlalu tinggi, dan mengirimnya berarti menawarkan barang yang sudah terjual."""
    if not terakhir:
        return "belum ada sinkron pesanan tercatat"
    batas = sekarang - timedelta(minutes=jendela_menit)
    for mp, shop, status, waktu in terakhir:
        if status != "success":
            return f"sinkron pesanan {mp} {shop} terakhir {status}"
        if waktu is None or waktu < batas:
            return f"sinkron pesanan {mp} {shop} sudah lebih dari {jendela_menit} menit"
    return None


_TUGAS_LATAR: set = set()


def jadwalkan_kirim_setelah_mutasi(skus: list[str], *, user_id: int | None, username: str, peran: str) -> bool:
    """Dipanggil setelah mutasi disimpan. Tidak melakukan apa pun bila saklar mati.
    Kirim manual (/kirim) hanya untuk superadmin; di sini staff boleh memicu hanya bila
    cermin otomatis memang diizinkan pemilik (STOK_CERMIN_OTOMATIS)."""
    if not (settings.STOK_KIRIM_AKTIF and settings.STOK_KIRIM_SETELAH_MUTASI) or not skus:
        return False
    if peran != "superadmin" and not settings.STOK_CERMIN_OTOMATIS:
        return False
    t = asyncio.create_task(_kirim_setelah_mutasi(
        sorted({s.lower() for s in skus if s}), user_id, username))
    _TUGAS_LATAR.add(t)
    t.add_done_callback(_TUGAS_LATAR.discard)
    return True


async def _kirim_setelah_mutasi(skus: list[str], user_id: int | None, username: str) -> dict | None:
    from config.database import AsyncSessionLocal
    from models.models import ApiSyncLog
    if alasan_mati():
        return None
    try:
        async with AsyncSessionLocal() as db:
            baris = (await db.execute(
                select(ApiSyncLog.marketplace, ApiSyncLog.shop_id, ApiSyncLog.status,
                       func.coalesce(ApiSyncLog.finished_at, ApiSyncLog.started_at), ApiSyncLog.id)
                .where(ApiSyncLog.sync_type == "orders", ApiSyncLog.status != "running")
                .order_by(ApiSyncLog.id.desc()).limit(200))).all()
            terbaru: dict[tuple[str, str], tuple] = {}
            for mp, shop, status, waktu, _ in baris:
                terbaru.setdefault((mp, shop), (mp, shop, status, waktu))
            alasan = alasan_tahan(list(terbaru.values()), datetime.now(timezone.utc),
                                  max(30, 3 * int(settings.SYNC_PESANAN_MENIT or 20)))
            if alasan:
                logger.warning("Kirim stok setelah mutasi DITAHAN (%s): %s", ", ".join(skus)[:200], alasan)
                return {"ditahan": alasan}
            _, perubahan, _, _ = await _bahan(db, set(skus))
            if not perubahan:
                return {"ok": 0, "gagal": 0}
            if len(perubahan) > BATAS_OTOMATIS:
                logger.warning("Kirim stok setelah mutasi DITAHAN: %d listing > batas %d", len(perubahan), BATAS_OTOMATIS)
                return {"ditahan": "rem darurat"}
            for percobaan in range(2):
                try:
                    hasil = await kirim(db, perubahan, sumber="mutasi", oleh=username)
                    logger.info("Kirim stok setelah mutasi: ok=%d gagal=%d", hasil["ok"], hasil["gagal"])
                    from types import SimpleNamespace
                    from services.audit_service import log_action
                    from services.telegram_notify import notify_write_execute
                    await log_action(db, user=SimpleNamespace(id=user_id, username=username),
                                     action="KIRIM_STOK", resource_type="stok_kirim_log",
                                     resource_id=",".join(skus)[:200],
                                     detail={"sumber": "mutasi", "ok": hasil["ok"], "gagal": hasil["gagal"],
                                             "hasil": hasil["hasil"][:100]})
                    await db.commit()
                    if hasil["ok"] or hasil["gagal"]:
                        await notify_write_execute(
                            action="KIRIM_STOK", user=username,
                            summary=f"setelah mutasi: {hasil['ok']} listing berhasil, {hasil['gagal']} gagal",
                            status="ok" if not hasil["gagal"] else "gagal")
                    return hasil
                except KirimDitolak as e:
                    if percobaan:
                        logger.warning("Kirim stok setelah mutasi ditolak: %s", e)
                        return {"ditolak": str(e)}
                    await asyncio.sleep(5)
    except Exception as e:
        logger.warning("Kirim stok setelah mutasi gagal: %s", e)
    return None
