"""Proposal: tiered commission for TikTok creators who already sell our products, after one approval tap.

Owner's scheme (26 Nov 2026): affiliates start at 10%; a creator who sold >= 50 pcs in 30 days (LIVE/VIDEO/
SHOP content, not cashback link sites) is offered 15% — the ceiling — on the products they actually sell, as a
30-day target collaboration. If 15% would leave < 10% margin after TikTok fees and HPP (real selling prices),
the offer is the highest whole rate that still does. Creators in KOMISI_KREATOR_TETAP are never raised.

Why: one creator carries ~90% of affiliate sales (Nov 2026). Rewarding proven volume is cheaper than
finding a replacement, but it costs margin, so it never runs without the owner's tap.
"""
from __future__ import annotations

import math
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from services import aksi_usulan as au
from config import profil

logger = get_logger(__name__)

JENIS = "komisi_kreator_tiktok"
TINGKAT_PCS_30 = 50                   # pcs in 30 days to earn the higher rate
KOMISI_TINGKAT_PCT = 15.0             # the higher rate, also the ceiling
MARGIN_MIN_PCT = 10.0
HARI_ULANG = 30                       # one proposal per creator per collaboration period
PRODUK_MAKS = 5
TTL_MENIT = 24 * 60
MASA_HARI = 30
PESAN = (f"Halo kak! Terima kasih sudah jualan produk {profil.NAMA_TOKO}. Sebagai apresiasi, kami beri komisi khusus "
         "lebih tinggi untuk produk yang kakak jual. Semoga makin laris!")


def naik_tingkat(pcs_30: int) -> bool:
    return pcs_30 >= TINGKAT_PCS_30


def dikecualikan(username: str) -> bool:
    from config.settings import settings
    return username.lower() in {u.strip().lower().lstrip("@") for u in settings.KOMISI_KREATOR_TETAP.split(",") if u.strip()}


def batas_margin(harga: float | None, hpp: float | None, fee: float) -> float | None:
    if not harga or not hpp:
        return None
    return (harga * (1 - fee) - hpp) / harga * 100 - MARGIN_MIN_PCT


def komisi_baru(sekarang_pct: float, batas: float | None) -> float | None:
    """Tier rate in whole percent (15, lower only if margin requires), or None when it is not at least
    1 point above what the creator earns now."""
    if batas is None:
        return None
    baru = math.floor(min(KOMISI_TINGKAT_PCT, batas))
    return float(baru) if baru >= sekarang_pct + 1 else None


def _uang(v) -> float:
    if isinstance(v, dict):
        v = v.get("amount")
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def jual_per_produk(orders: list[dict], mulai: int) -> dict[str, dict]:
    per: dict[str, dict] = {}
    for o in orders:
        if int(o.get("create_time") or 0) < mulai:
            continue
        for s in o.get("skus") or []:
            u = s.get("creator_username")
            if not u or str(s.get("content_type") or "").upper() == "LINKSHARE" or s.get("fully_return") is True:
                continue
            q = int(s.get("quantity") or 0)
            k = per.setdefault(u.lower(), {"username": u, "pcs": 0, "live": 0,
                                           "produk": defaultdict(lambda: {"pcs": 0, "omzet": 0.0, "komisi": 0.0})})
            k["pcs"] += q
            k["live"] += q if str(s.get("content_type") or "").upper() == "LIVE" else 0
            p = k["produk"][str(s.get("product_id") or "")]
            p["pcs"] += q
            p["omzet"] += _uang(s.get("price")) * max(q, 1)
            p["komisi"] += _uang(s.get("actual_paid_commission")) or _uang(s.get("estimated_paid_commission"))
    return per


def rencana_kreator(k: dict, ekonomi: dict[str, dict], fee: float, min_stok: int) -> tuple[list[dict], list[str]]:
    produk, lewat = [], []
    if not naik_tingkat(k["pcs"]):
        return [], ["belum mencapai tingkat"]
    for pid, p in sorted(k["produk"].items(), key=lambda x: -x[1]["pcs"]):
        if len(produk) >= PRODUK_MAKS or not pid:
            break
        e = ekonomi.get(pid) or {}
        sekarang = p["komisi"] / p["omzet"] * 100 if p["omzet"] > 0 else 0.0
        baru = komisi_baru(sekarang, batas_margin(e.get("harga"), e.get("hpp"), fee))
        nama = e.get("nama") or pid
        if (e.get("stok") or 0) < min_stok:
            lewat.append(f"{nama}: stok {e.get('stok') or 0}")
        elif baru is None:
            lewat.append(f"{nama}: komisi sudah {KOMISI_TINGKAT_PCT:.0f}% atau margin tidak cukup")
        else:
            produk.append({"product_id": pid, "nama": nama, "pcs_30": p["pcs"], "harga": e.get("harga"),
                           "komisi_sekarang_pct": round(sekarang, 1), "komisi_pct": baru,
                           "biaya_tambahan_bulan": round(p["pcs"] * (e.get("harga") or 0) * (baru - sekarang) / 100)})
    return produk, lewat


async def kandidat(db: AsyncSession, hanya: str | None = None) -> list[dict]:
    from services.kreator_undangan import MIN_STOK_PRODUK, ekonomi_produk
    from services.tiktok_affiliate_pesanan import pesanan_mentah

    orders = await pesanan_mentah(db, 60)
    per = jual_per_produk(orders, int(time.time()) - 30 * 86400)
    if hanya:
        per = {k: v for k, v in per.items() if k == hanya.lower()}
    per = {k: v for k, v in per.items() if naik_tingkat(v["pcs"]) and not dikecualikan(k)}
    if not per:
        return []
    ekonomi, fee, _ = await ekonomi_produk(db)
    ids = {r.username.lower(): r.creator_open_id for r in (await db.execute(text(
        "select username, creator_open_id from kreator_kandidat where creator_open_id is not null"))).all()}
    hasil = []
    for u, k in sorted(per.items(), key=lambda x: -x[1]["pcs"]):
        produk, lewat = rencana_kreator(k, ekonomi, fee, MIN_STOK_PRODUK)
        hasil.append({"username": k["username"], "open_id": ids.get(u), "pcs_30": k["pcs"],
                      "live_pct": round(k["live"] / k["pcs"] * 100) if k["pcs"] else 0,
                      "produk": produk, "dilewati": lewat,
                      "biaya_tambahan_bulan": sum(p["biaya_tambahan_bulan"] for p in produk),
                      "omzet_30": round(sum(p["omzet"] for p in k["produk"].values()))})
    return hasil


def susun_ringkasan(k: dict) -> str:
    baris = "; ".join(f"{p['nama'][:28]} {p['komisi_sekarang_pct']:.0f}%→{p['komisi_pct']:.0f}%" for p in k["produk"])
    return (f"Komisi khusus TikTok untuk @{k['username']} (terjual {k['pcs_30']} pcs/30 hari, {k['live_pct']}% LIVE): "
            f"{baris}. Tambahan biaya ±Rp{k['biaya_tambahan_bulan']:,.0f}/bulan pada volume sekarang; "
            f"margin tiap produk tetap ≥{MARGIN_MIN_PCT:.0f}% setelah fee & HPP. Undangan kolaborasi {MASA_HARI} hari."
            ).replace(",", ".")


async def usulkan(db: AsyncSession, *, maks: int = 1, pratinjau: bool = False,
                  hanya: str | None = None) -> dict:
    dibuat, dilewati = [], []
    semua = await kandidat(db, hanya)
    for k in semua:
        if len(dibuat) >= maks:
            break
        u = k["username"]
        if not k["produk"]:
            dilewati.append({"username": u, "alasan": "; ".join(k["dilewati"])[:200] or "tidak ada produk layak"})
            continue
        if not k["open_id"]:
            dilewati.append({"username": u, "alasan": "ID undangan kreator belum ditemukan (sedang dicari di latar)"})
            continue
        if await au.pernah_diusulkan(db, JENIS, "username", u, HARI_ULANG):
            dilewati.append({"username": u, "alasan": f"sudah diusulkan dalam {HARI_ULANG} hari terakhir"})
            continue
        payload = {"username": u, "open_id": k["open_id"],
                   "produk": [{"product_id": p["product_id"], "komisi_pct": p["komisi_pct"]} for p in k["produk"]]}
        ringkasan = susun_ringkasan(k)
        info = {"username": u, "ringkasan": ringkasan, "omzet_30": k["omzet_30"],
                "biaya_tambahan_bulan": k["biaya_tambahan_bulan"]}
        if pratinjau:
            dibuat.append({"id": None, **info})
            continue
        uid = await au.buat_usulan(db, jenis=JENIS, payload=payload, ringkasan=ringkasan,
                                   marketplace="tiktok", ttl_menit=TTL_MENIT)
        if uid is None:
            dilewati.append({"username": u, "alasan": "usulan identik masih menunggu"})
            continue
        dibuat.append({"id": uid, "jenis": JENIS, "marketplace": "tiktok", **info,
                       "kedaluwarsa_at": datetime.now(timezone.utc) + timedelta(minutes=TTL_MENIT)})
    return {"pratinjau": pratinjau, "kandidat": len(semua), "dibuat": dibuat, "dilewati": dilewati}


async def eksekutor(db: AsyncSession, usulan: dict) -> dict:
    """Runs AFTER approval. Re-checks tier and margin from today's data, then creates the collaboration."""
    from config.settings import settings
    from services.audit_service import log_action
    from services.kreator_undangan import kontak_penjual
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    p = usulan["payload"]
    u, open_id, produk = p.get("username"), p.get("open_id"), p.get("produk") or []
    if not u or not open_id or not produk:
        raise RuntimeError("payload tanpa username/open_id/produk, usulan tidak sah")
    segar = await kandidat(db, u)
    if dikecualikan(u):
        raise RuntimeError("gerbang ditolak: komisi kreator ini ditetapkan tidak dinaikkan (KOMISI_KREATOR_TETAP)")
    if not segar:
        raise RuntimeError("gerbang ditolak: kreator tidak lagi mencapai tingkat komisi")
    boleh = {x["product_id"]: x["komisi_pct"] for x in segar[0]["produk"]}
    for x in produk:
        if x["product_id"] not in boleh:
            raise RuntimeError(f"gerbang ditolak: produk {x['product_id']} tidak lagi layak (stok/margin)")
        if float(x["komisi_pct"]) > boleh[x["product_id"]]:
            raise RuntimeError(f"gerbang ditolak: komisi {x['komisi_pct']}% melebihi batas margin hari ini "
                               f"({boleh[x['product_id']]}%)")
    kontak = kontak_penjual(settings.AFILIASI_KONTAK_EMAIL, settings.AFILIASI_KONTAK_WA)
    if not kontak:
        raise RuntimeError("kontak penjual belum diisi (AFILIASI_KONTAK_EMAIL / AFILIASI_KONTAK_WA)")
    body = {"name": f"{profil.NAMA_TOKO} komisi khusus {u}"[:50], "message": PESAN,
            "end_time": str(int(time.time()) + MASA_HARI * 86400),
            "products": [{"id": str(x["product_id"]), "target_commission_rate": int(round(float(x["komisi_pct"]) * 100))}
                         for x in produk],
            "creator_user_open_ids": [str(open_id)],
            "free_sample_rule": {"has_free_sample": False, "is_sample_approval_exempt": False},
            "seller_contact_info": kontak}
    shop_ids = await get_connected_shop_ids(db)
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()
    galat, hasil = None, None
    try:
        async with client:
            hasil = await client._post("/affiliate_seller/202508/target_collaborations", body)
    except Exception as e:  # noqa: BLE001
        galat = str(e)[:300]
    kolab_id = str(((hasil or {}).get("target_collaboration") or {}).get("id") or (hasil or {}).get("id") or "") or None
    await log_action(db, user=None, action="TIKTOK_KOMISI_KREATOR" if not galat else "TIKTOK_KOMISI_KREATOR_GAGAL",
                     resource_type="tiktok_kolaborasi", resource_id=kolab_id or "-",
                     detail={"via": f"telegram:usulan-{usulan['id']}", "kreator": u, "produk": produk,
                             "galat": galat, "balasan_kunci": sorted((hasil or {}).keys())},
                     ip_address=f"telegram:usulan-{usulan['id']}")
    await db.commit()
    if galat:
        raise RuntimeError(f"TikTok menolak: {galat[:150]}")
    return {"username": u, "collaboration_id": kolab_id, "terverifikasi": bool(kolab_id)}


au.EKSEKUTOR[JENIS] = eksekutor
