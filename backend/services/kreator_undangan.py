"""Rencana undangan kolaborasi (Target Collaboration) ke kandidat kreator.

Undangan Target Collaboration hanya menawarkan KOMISI — tidak ada biaya
endorse di dalamnya. Tarif endorse tidak tersedia di API TikTok, jadi kreator
yang "terlalu besar" (biasanya meminta bayaran di muka) disaring lewat batas
ATAS pengikut dan GMV. Murni di sini; pengiriman ke TikTok di tempat lain.
"""
from __future__ import annotations
from config import profil

# Batas atas disetujui user 2026-11-16 (saran awal; ubah di sini).
MAKS_PENGIKUT = 300_000
# GMV kreator (USD) tidak punya patokan mutlak — kandidat yang terkumpul semuanya
# di atas $40 ribu. Yang dibuang = kuartil teratas dari kumpulan kandidat sendiri.
PERSENTIL_GMV_MAKS = 0.75
UNDANGAN_PER_HARI = 10
KOMISI_MIN_PCT = 10.0
KOMISI_MAKS_PCT = 15.0
MIN_STOK_PRODUK = 10


# Creators who already sold our products (affiliate orders, 60 days) are invited FIRST, without the
# size caps: 25 Nov 2026 one level-4 LIVE seller made 89% of affiliate orders, and none of our
# proven sellers ever appeared in TikTok's creator search. Only units sold through the creator's own
# content count: LINKSHARE sellers were cashback/news link sites (shopbackid, warta.terkini).
MIN_QTY_TERBUKTI = 2


def qty_konten(k: dict) -> int:
    return int(k.get("qty") or 0) - int((k.get("jenis") or {}).get("LINKSHARE", 0))


def saring_terbukti(terbukti: list[dict], sudah_diundang: set[str], ids: dict[str, str],
                    maks: int = UNDANGAN_PER_HARI) -> dict:
    pilih, lewati = [], {"sudah_diundang": 0, "tanpa_id": 0, "kurang_bukti": 0}
    for k in terbukti:
        u = k["username"].lower()
        if u in sudah_diundang or k.get("kolaborasi_target"):
            lewati["sudah_diundang"] += 1
        elif qty_konten(k) < MIN_QTY_TERBUKTI:
            lewati["kurang_bukti"] += 1
        elif u not in ids:
            lewati["tanpa_id"] += 1
        elif len(pilih) < maks:
            pilih.append(k)
    return {"pilih": pilih, "dilewati": lewati}


def batas_gmv(kandidat: list[dict]) -> float | None:
    nilai = sorted(float(k.get("gmv") or 0) for k in kandidat)
    return nilai[int((len(nilai) - 1) * PERSENTIL_GMV_MAKS)] if nilai else None


def saring_kreator(kandidat: list[dict], sudah_diundang: set[str],
                   maks: int = UNDANGAN_PER_HARI) -> dict:
    pilih, lewati = [], {"terlalu_besar": 0, "sudah_diundang": 0, "tanpa_id": 0}
    gmv_maks = batas_gmv(kandidat)
    for k in kandidat:
        if k["username"].lower() in sudah_diundang:
            lewati["sudah_diundang"] += 1
        elif (k.get("follower_count") or 0) > MAKS_PENGIKUT or (
                gmv_maks is not None and (k.get("gmv") or 0) > gmv_maks):
            lewati["terlalu_besar"] += 1
        elif not k.get("punya_id"):
            lewati["tanpa_id"] += 1
        elif len(pilih) < maks:
            pilih.append(k)
    return {"pilih": pilih, "dilewati": lewati, "gmv_maks": gmv_maks}


def komisi_produk(harga: float | None, hpp: float | None, fee_tanpa_afiliasi: float,
                  komisi_terbuka_pct: float | None, margin_min_pct: float = 10.0) -> float | None:
    """Invite commission (percent), or None when the product cannot afford it.

    Owner's scheme (26 Nov 2026): new creators start at 10%; 15% is earned later (≥50 pcs/30 days, see
    aksi_komisi_kreator). So an invite offers KOMISI_MIN_PCT — or the product's open-collaboration rate if
    that is higher (an invite below the public rate attracts nobody) — never above KOMISI_MAKS_PCT, and only
    when margin_min_pct is still left after fees, HPP and the commission.
    """
    if not harga or not hpp:
        return None
    ruang = (harga * (1 - fee_tanpa_afiliasi) - hpp) / harga * 100 - margin_min_pct
    tawar = min(KOMISI_MAKS_PCT, max(KOMISI_MIN_PCT, komisi_terbuka_pct or 0))
    if ruang < tawar:
        return None
    return float(tawar)


PRODUK_PER_UNDANGAN = 5
MASA_UNDANGAN_HARI = 30
PESAN = (f"Halo kak! Kami {profil.NAMA_TOKO}, {profil.DESKRIPSI_TOKO}. Kami suka konten kakak dan ingin "
         "mengajak kolaborasi affiliate dengan komisi khusus untuk produk terlaris kami. "
         "Kolaborasi berbasis komisi saja. Terima kasih!")


def isi_undangan(rencana: dict, maks_kreator: int, sekarang_detik: int) -> dict | None:
    ids = rencana.get("_open_id") or {}
    kreator = [k for k in rencana.get("kreator") or [] if ids.get(k["username"])][:maks_kreator]
    produk = sorted((p for p in rencana.get("produk") or [] if p.get("layak") and p.get("product_id")),
                    key=lambda p: -(p.get("stok") or 0))[:PRODUK_PER_UNDANGAN]
    if not kreator or not produk:
        return None
    return {
        "name": f"{profil.NAMA_TOKO} kolaborasi {len(kreator)} kreator",
        "message": PESAN,
        "end_time": str(sekarang_detik + MASA_UNDANGAN_HARI * 86400),
        "products": [{"id": str(p["product_id"]),
                      "target_commission_rate": int(round(p["komisi_undangan_pct"] * 100))}
                     for p in produk],
        "creator_user_open_ids": [str(ids[k["username"]]) for k in kreator],
        "free_sample_rule": {"has_free_sample": False,
                             "is_sample_approval_exempt": False},
        "_kreator": [k["username"] for k in kreator],
        "_produk": [{"product_id": p["product_id"], "komisi_pct": p["komisi_undangan_pct"]} for p in produk],
    }


def kontak_penjual(email: str, wa: str) -> dict | None:
    email, wa = (email or "").strip(), "".join(c for c in (wa or "") if c.isdigit())
    if wa.startswith("0"):
        wa = "62" + wa[1:]
    if not email and not wa:
        return None
    isi = {}
    if email:
        isi["email"] = email
    if wa:
        isi["phone"] = {"country_code": "+62", "number": wa[2:] if wa.startswith("62") else wa}
    return isi


async def sisa_kuota_hari_ini(db) -> int:
    """Kuota undangan tersisa dalam 24 jam terakhir — scheduler di-reset tiap deploy,
    jadi batas harian dihitung dari log, bukan dari jam scheduler."""
    from sqlalchemy import text
    n = (await db.execute(text(
        "select count(*) from kreator_undangan where diundang_at > now() - interval '24 hours'"))).scalar() or 0
    return max(0, UNDANGAN_PER_HARI - int(n))


async def kirim(db, rencana: dict, maks_kreator: int, user=None, ip=None,
                kontak: dict | None = None) -> dict:
    import json
    import time
    from sqlalchemy import text
    from services.audit_service import log_action
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    body = isi_undangan(rencana, maks_kreator, int(time.time()))
    if body is None:
        return {"status": "tidak_ada", "pesan": "Tidak ada kreator ber-ID atau produk layak.",
                "dilewati": rencana.get("dilewati")}
    kreator, produk = body.pop("_kreator"), body.pop("_produk")
    if kontak is None:
        from config.settings import settings
        kontak = kontak_penjual(settings.AFILIASI_KONTAK_EMAIL, settings.AFILIASI_KONTAK_WA)
    if not kontak:
        return {"status": "tidak_ada", "pesan": "Kontak penjual belum diisi (AFILIASI_KONTAK_EMAIL / AFILIASI_KONTAK_WA)."}
    body["seller_contact_info"] = kontak
    shop_ids = await get_connected_shop_ids(db)
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()
    galat, hasil = None, None
    try:
        async with client:
            hasil = await client._post("/affiliate_seller/202508/target_collaborations", body)
    except Exception as e:  # noqa: BLE001
        galat = str(e)[:400]
    kolab_id = str(((hasil or {}).get("target_collaboration") or {}).get("id")
                    or (hasil or {}).get("id") or "") or None
    if not galat:
        for u in kreator:
            await db.execute(text("""
                insert into kreator_undangan (username, komisi_pct, produk, collaboration_id)
                values (:u, :k, cast(:p as jsonb), :c) on conflict (username) do nothing"""),
                {"u": u, "k": max(p["komisi_pct"] for p in produk), "p": json.dumps(produk), "c": kolab_id})
    await log_action(db, user=user,
                     action="TIKTOK_UNDANG_KREATOR" if not galat else "TIKTOK_UNDANG_KREATOR_GAGAL",
                     resource_type="tiktok_kolaborasi", resource_id=kolab_id or "-",
                     detail={"kreator": kreator, "produk": produk, "galat": galat,
                             "balasan_kunci": sorted((hasil or {}).keys())}, ip_address=ip)
    await db.commit()
    return {"status": "ok" if not galat else "gagal", "galat": galat, "kreator": kreator,
            "produk": produk, "collaboration_id": kolab_id,
            "balasan_kunci": sorted((hasil or {}).keys())}


async def ekonomi_produk(db) -> tuple[dict[str, dict], float, str]:
    """Per TikTok product_id: {stok, harga, hpp}, plus TikTok's fee rate WITHOUT affiliate commission.

    harga = what buyers really paid (net_sales/qty over 60 days), not the listing price — TikTok listing
    prices run 1.7–2.9x the real selling price. Products without orders get harga None (not judged)."""
    from datetime import date as _date
    from sqlalchemy import select as _sel, text as _text
    from models.models import TikTokStockSnapshot
    from services.hpp_lookup import get_hpp_bulk
    from services.shopee_promo import fee_rate

    snap = (await db.execute(_sel(TikTokStockSnapshot).where(
        TikTokStockSnapshot.status == "ACTIVATE"))).scalars().all()
    hari_ini = _date.today()
    hpp_map = await get_hpp_bulk(db, [(r.seller_sku, hari_ini) for r in snap if r.seller_sku],
                                 marketplace="tiktok")
    nyata = {r.seller_sku: float(r.harga) for r in (await db.execute(_text("""
        select seller_sku, sum(net_sales) / nullif(sum(quantity), 0) harga from clean_sales
        where marketplace = 'tiktok' and is_fake_order is not true and cancelled_time is null
          and coalesce(paid_time, created_at) >= now() - interval '60 days'
        group by seller_sku"""))).all() if r.seller_sku and r.harga}
    per: dict[str, dict] = {}
    for r in snap:
        d = per.setdefault(str(r.tiktok_product_id), {"stok": 0, "harga": None, "hpp": None,
                                                      "nama": (r.product_name or "")[:60]})
        d["stok"] += int(r.stock_qty or 0)
        h_nyata = nyata.get(r.seller_sku)
        if h_nyata and (d["harga"] is None or h_nyata < d["harga"]):
            d["harga"] = round(h_nyata)
        h = hpp_map.get((r.seller_sku, hari_ini))
        if h and (d["hpp"] is None or float(h) > d["hpp"]):
            d["hpp"] = float(h)
    # Fee without affiliate commission, measured on settled orders: 1 − (payout + affiliate) ÷ revenue.
    # fee_rate("tiktok") already includes average affiliate commission — using it would count it twice.
    ukur = (await db.execute(_text("""
        select sum(net_sales) omzet, sum(settlement_amount) cair, sum(abs(affiliate_commission)) afiliasi
        from clean_sales
        where marketplace = 'tiktok' and is_fake_order is not true and settlement_amount > 0
          and coalesce(paid_time, created_at) >= now() - interval '120 days'"""))).one()
    if ukur.omzet and float(ukur.omzet) > 0:
        fee = max(0.0, 1 - (float(ukur.cair or 0) + float(ukur.afiliasi or 0)) / float(ukur.omzet))
        return per, fee, "terukur 120 hari (tanpa komisi afiliasi)"
    return per, fee_rate("tiktok"), "bawaan (termasuk rata-rata afiliasi, terlalu hati-hati)"
