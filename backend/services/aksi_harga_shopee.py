"""
Usulan KENAIKAN harga Shopee untuk produk yang dijual di bawah titik impas,
dieksekusi setelah satu ketukan persetujuan.

Jalur ini hanya MENAIKKAN harga dasar. Gerbang dihitung ulang dari data
terkini saat eksekusi (bukan memercayai payload):
  1. Item/model yang disematkan masih cocok dengan snapshot (id, seller_sku, toko).
  2. Harga listing sekarang masih dekat harga saat diusulkan (±5%).
  3. Hanya naik, maksimal MAKS_NAIK_PCT; harga baru harus minimal impas
     (harga × rasio settlement ≥ HPP); HPP wajib ada.
  4. Tidak ada model yang sedang ikut kampanye Diskon aktif — harga jual
     di sana adalah harga promo, bukan harga dasar yang kita ubah. Satu saja
     model yang ikut = seluruh usulan dibatalkan.
  5. Penulisan lewat ShopeeClient.update_price (+ rate limit + audit), lalu harga
     dibaca ulang dari Shopee dan dicocokkan.
"""
from __future__ import annotations

import math
from datetime import date

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import ShopeeStockSnapshot, User
from services import aksi_usulan as au
from services.hpp_lookup import get_hpp_bulk

logger = get_logger(__name__)

JENIS = "harga_shopee"
MAKS_NAIK_PCT = 60.0
TOLERANSI_BASI_PCT = 5.0
MARGIN_TARGET = 0.10
HARI_PENJUALAN = 90           # jendela penjualan yang membuktikan produk masih berputar
MIN_PESANAN = 3              # 1 pesanan dalam 90 hari = noise, bukan perputaran
AFF_PATOKAN = 15.0


def bulatkan_naik(x: float) -> int:
    return int(math.ceil((x + 100) / 1000.0) * 1000 - 100)


def harga_target(hpp: float, rasio: float, margin: float = MARGIN_TARGET) -> int | None:
    sisa = rasio - margin
    if hpp <= 0 or sisa <= 0:
        return None
    return bulatkan_naik(hpp / sisa)


def evaluasi_kenaikan(harga_baru: float, harga_listing: float | None, hpp: float | None, rasio: float | None,
                      *, harga_listing_usul: float | None = None) -> tuple[bool, str]:
    if not harga_baru or harga_baru <= 0:
        return False, "harga baru tidak valid"
    if not harga_listing or harga_listing <= 0:
        return False, "harga listing sekarang tidak terbaca"
    if harga_listing_usul and harga_listing_usul > 0:
        geser = abs(harga_listing - harga_listing_usul) / harga_listing_usul * 100
        if geser > TOLERANSI_BASI_PCT:
            return False, (f"data basi: listing {harga_listing_usul:,.0f} saat diusulkan, "
                           f"sekarang {harga_listing:,.0f} (geser {geser:.0f}%)")
    if harga_baru <= harga_listing:
        return False, "jalur ini hanya menaikkan harga"
    naik = (harga_baru - harga_listing) / harga_listing * 100
    if naik > MAKS_NAIK_PCT:
        return False, f"naik {naik:.0f}% melebihi batas {MAKS_NAIK_PCT:.0f}%"
    if not hpp or hpp <= 0:
        return False, "HPP belum diisi"
    if not rasio or rasio <= 0 or harga_baru * rasio < hpp:
        return False, "harga baru belum menutup HPP setelah fee"
    return True, ""


async def _rasio(db: AsyncSession) -> float | None:
    from services.settlement_ratio import bulan_terakhir, pilih_rasio, rasio_settlement
    return pilih_rasio(await rasio_settlement(db, "shopee", await bulan_terakhir(db, "shopee", 3)), AFF_PATOKAN)


async def _model_item(db: AsyncSession, item_id: int) -> list[ShopeeStockSnapshot]:
    return list((await db.execute(
        select(ShopeeStockSnapshot).where(ShopeeStockSnapshot.shopee_item_id == item_id)
    )).scalars().all())


async def siapkan_payload(db: AsyncSession, seller_sku: str, shop_id: str) -> tuple[dict | None, str]:
    rows = (await db.execute(
        select(ShopeeStockSnapshot).where(ShopeeStockSnapshot.seller_sku == seller_sku,
                                          ShopeeStockSnapshot.shop_id == shop_id)
    )).scalars().all()
    item_ids = {r.shopee_item_id for r in rows}
    if len(item_ids) != 1:
        return None, ("listing Shopee tidak ditemukan" if not item_ids
                      else f"seller_sku ambigu: dipakai {len(item_ids)} item Shopee")
    item_id = next(iter(item_ids))
    rasio = await _rasio(db)
    if not rasio:
        return None, "rasio settlement Shopee belum cukup data"

    models = [m for m in await _model_item(db, item_id) if m.status == "NORMAL" and m.price]
    hari = date.today()
    hpp_map = await get_hpp_bulk(db, [(m.seller_sku, hari) for m in models], marketplace="shopee")
    daftar, dilewati = [], []
    for m in models:
        hpp = hpp_map.get((m.seller_sku, hari))
        harga = float(m.price)
        if not hpp:
            dilewati.append(f"{m.seller_sku}: HPP kosong")
            continue
        if harga * rasio >= float(hpp):
            continue
        baru = harga_target(float(hpp), rasio)
        ok, alasan = evaluasi_kenaikan(baru or 0, harga, float(hpp), rasio)
        if not ok:
            dilewati.append(f"{m.seller_sku}: {alasan}")
            continue
        daftar.append({"model_id": int(m.shopee_model_id), "seller_sku": m.seller_sku,
                       "dari": harga, "ke": baru, "hpp": float(hpp)})
    if daftar:
        # Produk tanpa penjualan = stok mati: menaikkan harga hanya mengubah angka di
        # etalase, tidak ada uang yang berputar (keputusan user 2026-10-31, usulan #3
        # Clivia ditolak). Kerugian "kalau semua terjual" tidak pernah terjadi.
        terjual = (await db.execute(text(
            "SELECT COUNT(DISTINCT order_id) FROM clean_sales WHERE marketplace = 'shopee' "
            "AND seller_sku = ANY(:skus) AND is_fake_order = false "
            "AND order_status NOT ILIKE '%batal%' AND order_status NOT ILIKE '%cancel%' "
            "AND COALESCE(paid_time, created_at) >= now() - make_interval(days => :hari)"),
            {"skus": [d["seller_sku"] for d in daftar], "hari": HARI_PENJUALAN})).scalar() or 0
        if int(terjual) < MIN_PESANAN:
            return None, (f"tidak ada penjualan {HARI_PENJUALAN} hari terakhir, stok mati, "
                          "kenaikan harga tidak memutar uang")
    if not daftar:
        return None, "tidak ada model yang layak dinaikkan" + (f" ({'; '.join(dilewati)[:200]})" if dilewati else "")
    return {"item_id": int(item_id), "shop_id": shop_id, "rasio": round(rasio, 4), "models": daftar,
            "dilewati": dilewati}, ""


def susun_ringkasan(nama: str, payload: dict) -> str:
    baris = "; ".join(f"{m['seller_sku']} {m['dari']:,.0f}→{m['ke']:,.0f}" for m in payload["models"][:4])
    lebih = f" (+{len(payload['models']) - 4} model lain)" if len(payload["models"]) > 4 else ""
    return (f"Naikkan harga Shopee {nama}: {baris}{lebih}. Harga baru = HPP ÷ (rasio settlement "
            f"{payload['rasio']*100:.0f}% − margin 10%). Gerbang dicek ulang saat dijalankan.").replace(",", ".")


async def _pelaksana(db: AsyncSession) -> User:
    user = (await db.execute(
        select(User).where(User.role == "superadmin", User.is_active == True)  # noqa: E712
        .order_by(User.id).limit(1)
    )).scalars().first()
    if user is None:
        raise RuntimeError("tidak ada pengguna superadmin aktif untuk dicatat di audit")
    return user


async def _baca_harga(client, item_id: int, model_ids: list[int]) -> dict[int, float]:
    """Harga dasar tiap model dari Shopee. model_id 0 = item tanpa varian."""
    out: dict[int, float] = {}
    d = await client._get("/api/v2/product/get_model_list", {"item_id": item_id})
    for m in (((d or {}).get("response") or {}).get("model") or []):
        info = (m.get("price_info") or [{}])[0]
        if m.get("model_id") is not None and info.get("original_price") is not None:
            out[int(m["model_id"])] = float(info["original_price"])
    return out


async def eksekutor_harga_shopee(db: AsyncSession, usulan: dict) -> dict:
    from services.audit_service import log_action
    from services.shopee_client import ShopeeClient
    from services.write_rate_limit import check_and_consume_rate_limit

    p = usulan["payload"]
    item_id, shop_id, models = p.get("item_id"), p.get("shop_id") or usulan.get("shop_id"), p.get("models") or []
    if not item_id or not shop_id or not models:
        raise RuntimeError("payload tanpa item_id/shop_id/models, usulan tidak sah")

    # Gerbang dihitung ulang dari data SEKARANG, untuk model yang DISEMATKAN.
    terkini = {int(m.shopee_model_id): m for m in await _model_item(db, int(item_id))}
    rasio = await _rasio(db)
    hari = date.today()
    hpp_map = await get_hpp_bulk(db, [(m["seller_sku"], hari) for m in models], marketplace="shopee")
    for m in models:
        snap = terkini.get(int(m["model_id"]))
        if snap is None or snap.seller_sku != m["seller_sku"] or int(snap.shopee_item_id) != int(item_id):
            raise RuntimeError(f"gerbang ditolak: model {m['model_id']} tak cocok dengan snapshot")
        if snap.shop_id and snap.shop_id != shop_id:
            raise RuntimeError("gerbang ditolak: toko model berbeda dari toko usulan")
        ok, alasan = evaluasi_kenaikan(float(m["ke"]), float(snap.price) if snap.price else None,
                                       hpp_map.get((m["seller_sku"], hari)), rasio,
                                       harga_listing_usul=m["dari"])
        if not ok:
            raise RuntimeError(f"gerbang ditolak ({m['seller_sku']}): {alasan}")

    user = await _pelaksana(db)
    check_and_consume_rate_limit(shop_id, "write_price")
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        diskon_id = await client.get_active_discount_id()
        anggota = await client.get_discount_members(diskon_id) if diskon_id else set()
        ikut = [m["seller_sku"] for m in models if (int(item_id), int(m["model_id"])) in anggota]
        if ikut:
            raise RuntimeError("gerbang ditolak: model ikut kampanye Diskon aktif ("
                               + ", ".join(ikut[:3]) + "), harga jualnya harga promo")

        await client.update_price(int(item_id), [{"model_id": int(m["model_id"]), "original_price": m["ke"]}
                                                 for m in models])
        terbaca: dict[int, float] = {}
        try:
            terbaca = await _baca_harga(client, int(item_id), [int(m["model_id"]) for m in models])
        except Exception as e:
            logger.warning("Baca ulang harga Shopee gagal: %s", type(e).__name__)

    cocok = [abs(terbaca.get(int(m["model_id"]), -1) - float(m["ke"])) <= 1 for m in models]
    await log_action(db, user=user, action="SHOPEE_PRICE_UPDATE", resource_type="shopee_item",
                     resource_id=str(item_id),
                     detail={"via": f"telegram:usulan-{usulan['id']}", "models": models,
                             "terbaca": {str(k): v for k, v in terbaca.items()}},
                     ip_address=f"telegram:usulan-{usulan['id']}")
    await db.commit()
    return {"item_id": item_id, "models": len(models), "terverifikasi": bool(cocok) and all(cocok),
            "terbaca": {str(k): v for k, v in terbaca.items() if k in {int(m['model_id']) for m in models}}}


async def usulkan_dari_peluang(db: AsyncSession, *, maks: int = 3, ttl_menit: int = 240,
                               pratinjau: bool = False, hanya_sku: str | None = None) -> dict:
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import text
    from services.opportunity_engine import compute_opportunities
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"dibuat": [], "dilewati": [], "catatan": "Shopee belum terhubung"}
    peluang = (await compute_opportunities(db, limit=200)).get("opportunities") or []
    kandidat = [o for o in peluang if o["type"] == "below_breakeven" and o["marketplace"] == "shopee"
                and not (o.get("metrics") or {}).get("kena_promo")
                and (not hanya_sku or o.get("canonical_sku") == hanya_sku)]
    dibuat, dilewati = [], []
    for o in sorted(kandidat, key=lambda x: -(x.get("metrics") or {}).get("eksposur", 0)):
        if len(dibuat) >= maks:
            break
        sku = o["canonical_sku"]
        if au.rugi_disengaja(o.get("product_name"), sku):
            dilewati.append({"seller_sku": sku, "alasan": "sengaja di bawah impas (keputusan pemilik)"})
            continue
        payload, alasan = await siapkan_payload(db, sku, shop_ids[0])
        if payload is None:
            dilewati.append({"seller_sku": sku, "alasan": alasan})
            continue
        pernah = (await db.execute(text(
            "SELECT 1 FROM aksi_usulan WHERE jenis = :j AND payload->>'item_id' = :i "
            "AND dibuat_at > now() - interval '24 hours' LIMIT 1"),
            {"j": JENIS, "i": str(payload["item_id"])})).first()
        if pernah:
            dilewati.append({"seller_sku": sku, "alasan": "sudah diusulkan dalam 24 jam terakhir"})
            continue
        ringkasan = susun_ringkasan(o.get("product_name") or sku, payload)
        if pratinjau:
            dibuat.append({"id": None, "seller_sku": sku, "ringkasan": ringkasan, "payload": payload,
                           "nama": o.get("product_name"), "sidik": au.sidik_payload(JENIS, "shopee", payload)})
            continue
        uid = await au.buat_usulan(db, jenis=JENIS, payload=payload, ringkasan=ringkasan,
                                   marketplace="shopee", shop_id=shop_ids[0], ttl_menit=ttl_menit)
        if uid is None:
            dilewati.append({"seller_sku": sku, "alasan": "usulan identik masih menunggu"})
            continue
        dibuat.append({"id": uid, "jenis": JENIS, "marketplace": "shopee", "ringkasan": ringkasan,
                       "kedaluwarsa_at": datetime.now(timezone.utc) + timedelta(minutes=ttl_menit)})
    return {"pratinjau": pratinjau, "kandidat": len(kandidat), "dibuat": dibuat, "dilewati": dilewati}


au.EKSEKUTOR[JENIS] = eksekutor_harga_shopee
