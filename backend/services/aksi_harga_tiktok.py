"""
Usulan penurunan harga TikTok yang dieksekusi setelah satu ketukan persetujuan.

Menyentuh uang, jadi semua gerbang dihitung ULANG saat eksekusi dari data
terkini — bukan memercayai angka yang tersimpan di payload usulan:
  1. Harga listing sekarang harus masih dekat harga saat diusulkan (data basi
     = batal; harga bisa berubah oleh flash sale/promo/kerja manual).
  2. Hanya MENURUNKAN harga, maksimal MAKS_TURUN_PCT.
  3. Harga baru harus menutup HPP + fee TikTok + margin minimum (guard HPP polos
     tidak cukup: harga sedikit di atas HPP tetap rugi setelah fee).
  4. SKU tidak sedang berada di promo (harga berlaku ada di activity, bukan
     harga listing).
  5. Penulisan lewat TikTokWriter (guard, rate limit, audit); lalu harga dibaca
     ulang dari TikTok dan dicocokkan.

Aksi ini hanya TURUN harga; menaikkan harga tidak pernah lewat jalur ini.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings
from models.models import TikTokStockSnapshot, User
from services import aksi_usulan as au
from services.hpp_lookup import get_hpp_bulk
from services.shopee_promo import harga_minimum

logger = get_logger(__name__)

JENIS = "harga_tiktok"
MAKS_TURUN_PCT = 30.0         # penurunan lebih dari ini = urusan manual
TOLERANSI_BASI_PCT = 5.0      # listing boleh bergeser sebanyak ini sejak diusulkan
MARGIN_MIN = 0.10             # margin minimum setelah fee (selaras flash sale normal)


def evaluasi_harga(harga_baru: float, harga_listing: float | None, hpp: float | None,
                   *, fee_rate: float, harga_listing_usul: float | None = None) -> tuple[bool, str]:
    if not harga_baru or harga_baru <= 0:
        return False, "harga baru tidak valid"
    if not harga_listing or harga_listing <= 0:
        return False, "harga listing sekarang tidak terbaca"
    if harga_listing_usul and harga_listing_usul > 0:
        geser = abs(harga_listing - harga_listing_usul) / harga_listing_usul * 100
        if geser > TOLERANSI_BASI_PCT:
            return False, (f"data basi: listing {harga_listing_usul:,.0f} saat diusulkan, "
                           f"sekarang {harga_listing:,.0f} (geser {geser:.0f}%)")
    if harga_baru >= harga_listing:
        return False, "jalur ini hanya menurunkan harga"
    turun = (harga_listing - harga_baru) / harga_listing * 100
    if turun > MAKS_TURUN_PCT:
        return False, f"turun {turun:.0f}% melebihi batas {MAKS_TURUN_PCT:.0f}%"
    if not hpp or hpp <= 0:
        return False, "HPP belum diisi: margin tidak bisa dijamin"
    lantai = harga_minimum(hpp, fee_rate, MARGIN_MIN, 0.0)
    if lantai is None or harga_baru < lantai:
        return False, (f"di bawah lantai margin: perlu minimal "
                       f"{(lantai or 0):,.0f} (HPP {hpp:,.0f} + fee {fee_rate*100:.0f}% + margin {MARGIN_MIN*100:.0f}%)")
    return True, ""


async def _snapshot_by_id(db: AsyncSession, tiktok_sku_id: str):
    return (await db.execute(
        select(TikTokStockSnapshot).where(TikTokStockSnapshot.tiktok_sku_id == tiktok_sku_id)
    )).scalars().first()


async def _resolusi_sku(db: AsyncSession, seller_sku: str, shop_id: str | None):
    """seller_sku -> TEPAT satu snapshot (toko yang sama). Lebih dari satu = ambigu,
    karena seller_sku bisa dipakai beberapa varian dan writer tak boleh menebak."""
    q = select(TikTokStockSnapshot).where(TikTokStockSnapshot.seller_sku == seller_sku)
    if shop_id:
        q = q.where(TikTokStockSnapshot.shop_id == shop_id)
    rows = (await db.execute(q)).scalars().all()
    ids = {r.tiktok_sku_id for r in rows}
    if len(ids) != 1:
        return None, ("listing TikTok tidak ditemukan" if not ids
                      else f"seller_sku ambigu: {len(ids)} varian TikTok memakainya")
    return rows[0], ""


async def _hpp(db: AsyncSession, seller_sku: str) -> float | None:
    hari = date.today()
    peta = await get_hpp_bulk(db, [(seller_sku, hari)])
    nilai = peta.get((seller_sku, hari))
    return float(nilai) if nilai else None


async def _sedang_promo(db: AsyncSession, seller_sku: str) -> bool:
    from api.report import build_listed_items
    data = await build_listed_items(db)
    return any(i["marketplace"] == "tiktok" and i["seller_sku"] == seller_sku and i.get("from_promo")
               for i in data["items"])


async def siapkan_payload(db: AsyncSession, seller_sku: str, harga_baru: float,
                          shop_id: str | None = None) -> tuple[dict | None, str]:
    """Bangun payload usulan dari data terkini, atau tolak dengan alasan.

    ID SKU/produk/toko DISEMATKAN di payload; eksekusi hanya boleh menyentuh SKU itu."""
    snap, alasan = await _resolusi_sku(db, seller_sku, shop_id)
    if snap is None:
        return None, alasan
    if not snap.price:
        return None, "harga listing tidak terbaca"
    hpp = await _hpp(db, seller_sku)
    ok, alasan = evaluasi_harga(float(harga_baru), float(snap.price), hpp,
                                fee_rate=settings.FLASH_FEE_RATE_TIKTOK)
    if not ok:
        return None, alasan
    if await _sedang_promo(db, seller_sku):
        return None, "SKU sedang dalam promo: harga berlaku ada di activity"
    return {"seller_sku": seller_sku, "harga_baru": round(float(harga_baru)),
            "harga_listing_usul": float(snap.price), "hpp_usul": hpp,
            "tiktok_sku_id": snap.tiktok_sku_id, "tiktok_product_id": snap.tiktok_product_id,
            "shop_id": shop_id or snap.shop_id}, ""


def susun_ringkasan(payload: dict) -> str:
    return (f"Turunkan harga TikTok {payload['seller_sku']}: "
            f"Rp{payload['harga_listing_usul']:,.0f} → Rp{payload['harga_baru']:,.0f}. "
            f"HPP Rp{(payload.get('hpp_usul') or 0):,.0f}; margin ≥ {MARGIN_MIN*100:.0f}% setelah fee "
            f"dicek ulang saat dijalankan.").replace(",", ".")


async def _pelaksana(db: AsyncSession) -> User:
    user = (await db.execute(
        select(User).where(User.role == "superadmin", User.is_active == True)  # noqa: E712
        .order_by(User.id).limit(1)
    )).scalars().first()
    if user is None:
        raise RuntimeError("tidak ada pengguna superadmin aktif untuk dicatat di audit")
    return user


async def eksekutor_harga_tiktok(db: AsyncSession, usulan: dict) -> dict:
    from services.tiktok_client import TikTokClient
    from services.tiktok_inventory import _parse_tiktok_price
    from services.tiktok_writer import SKUPriceChange, TikTokWriter

    p = usulan["payload"]
    sku, harga_baru = p["seller_sku"], float(p["harga_baru"])
    shop_id = usulan.get("shop_id")
    if not shop_id:
        raise RuntimeError("usulan tanpa shop_id")

    pin_sku, pin_produk = p.get("tiktok_sku_id"), p.get("tiktok_product_id")
    if not pin_sku or not pin_produk:
        raise RuntimeError("payload tanpa tiktok_sku_id/tiktok_product_id, usulan tidak sah")

    # Gerbang dihitung ulang dari data SEKARANG, untuk SKU yang DISEMATKAN.
    snap = await _snapshot_by_id(db, pin_sku)
    if snap is None or snap.seller_sku != sku or snap.tiktok_product_id != pin_produk:
        raise RuntimeError("gerbang ditolak saat eksekusi: SKU yang disematkan tak cocok dengan snapshot")
    if snap.shop_id and snap.shop_id != shop_id:
        raise RuntimeError("gerbang ditolak saat eksekusi: toko SKU berbeda dari toko usulan")
    hpp = await _hpp(db, sku)
    ok, alasan = evaluasi_harga(harga_baru, float(snap.price) if snap.price else None, hpp,
                                fee_rate=settings.FLASH_FEE_RATE_TIKTOK,
                                harga_listing_usul=p.get("harga_listing_usul"))
    if not ok:
        raise RuntimeError(f"gerbang ditolak saat eksekusi: {alasan}")
    if await _sedang_promo(db, sku):
        raise RuntimeError("gerbang ditolak saat eksekusi: SKU sedang dalam promo")

    user = await _pelaksana(db)
    client = await TikTokClient.from_db(db, shop_id)
    async with client:
        writer = TikTokWriter(db, user, client, shop_id)
        pratinjau = await writer.preview_price_update([SKUPriceChange(seller_sku=sku, new_price=harga_baru)])
        if pratinjau.errors or not pratinjau.confirmation_token:
            raise RuntimeError("pratinjau writer menolak: " + "; ".join(pratinjau.errors)[:300])
        item = pratinjau.items[0]
        # Writer memilih SKU dari pesanan terakhir; jangan menulis bila ia memilih SKU lain.
        if str(item.get("tiktok_sku_id")) != str(pin_sku) or str(item.get("tiktok_product_id")) != str(pin_produk):
            raise RuntimeError("writer menunjuk SKU berbeda dari yang disematkan, dibatalkan, tidak ada yang ditulis")
        hasil = await writer.execute_price_update(
            pratinjau.confirmation_token, ip_address=f"telegram:usulan-{usulan['id']}")
        if any(r["status"] != "ok" for r in hasil["results"]):
            raise RuntimeError("TikTok menolak penulisan harga: "
                               + "; ".join(str(r.get("error")) for r in hasil["results"])[:300])

        # Baca ulang dari TikTok: penulisan "ok" belum tentu harga benar-benar berubah.
        terbaca: float | None = None
        try:
            detail = await client._get(f"/product/202309/products/{item['tiktok_product_id']}", {})
            for s in (detail.get("skus") or []):
                if str(s.get("id")) == str(item["tiktok_sku_id"]):
                    terbaca = (_parse_tiktok_price(s) or (None, None))[0]
        except Exception as e:
            logger.warning("Baca ulang harga TikTok gagal: %s", type(e).__name__)

    return {"seller_sku": sku, "harga_baru": harga_baru, "harga_terbaca": terbaca,
            "terverifikasi": terbaca is not None and abs(terbaca - harga_baru) <= 1,
            "dijalankan_oleh_usulan": usulan["id"]}


async def usulkan_dari_peluang(db: AsyncSession, *, maks: int = 3, ttl_menit: int = 180,
                               pratinjau: bool = False, hanya_sku: str | None = None) -> dict:
    """Ubah peluang `price_uncompetitive` TikTok yang executable menjadi usulan.

    Setiap kandidat melewati gerbang yang sama seperti saat eksekusi; yang gagal
    dilaporkan di `dilewati` dengan alasannya. SKU yang sudah pernah diusulkan
    dalam 24 jam terakhir (apa pun keputusannya) tidak diusulkan lagi.
    """
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import text
    from services.opportunity_engine import compute_opportunities
    from services.tiktok_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"dibuat": [], "dilewati": [], "catatan": "TikTok belum terhubung"}
    peluang = (await compute_opportunities(db, limit=200)).get("opportunities") or []
    kandidat = [o for o in peluang if o.get("executable") and (o.get("exec") or {}).get("marketplace") == "tiktok"
                and o["exec"].get("kind") == "set_price"
                and (not hanya_sku or o["exec"].get("seller_sku") == hanya_sku)]

    dibuat, dilewati = [], []
    for o in kandidat:
        if len(dibuat) >= maks:
            break
        ex = o["exec"]
        sku, harga = ex["seller_sku"], ex["suggested_price"]
        pernah = (await db.execute(text(
            "SELECT 1 FROM aksi_usulan WHERE jenis = :j AND payload->>'seller_sku' = :s "
            "AND dibuat_at > now() - interval '24 hours' LIMIT 1"), {"j": JENIS, "s": sku})).first()
        if pernah:
            dilewati.append({"seller_sku": sku, "alasan": "sudah diusulkan dalam 24 jam terakhir"})
            continue
        payload, alasan = await siapkan_payload(db, sku, harga, shop_ids[0])
        if payload is None:
            dilewati.append({"seller_sku": sku, "alasan": alasan})
            continue
        ringkasan = susun_ringkasan(payload)
        if pratinjau:
            dibuat.append({"id": None, "seller_sku": sku, "ringkasan": ringkasan, "payload": payload})
            continue
        uid = await au.buat_usulan(db, jenis=JENIS, payload=payload, ringkasan=ringkasan,
                                   marketplace="tiktok", shop_id=shop_ids[0], ttl_menit=ttl_menit)
        if uid is None:
            dilewati.append({"seller_sku": sku, "alasan": "usulan identik masih menunggu"})
            continue
        dibuat.append({"id": uid, "jenis": JENIS, "marketplace": "tiktok", "ringkasan": ringkasan,
                       "kedaluwarsa_at": datetime.now(timezone.utc) + timedelta(minutes=ttl_menit)})
    return {"pratinjau": pratinjau, "kandidat": len(kandidat), "dibuat": dibuat, "dilewati": dilewati}


au.EKSEKUTOR[JENIS] = eksekutor_harga_tiktok
