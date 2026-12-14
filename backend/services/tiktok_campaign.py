"""TikTok platform campaigns (Promotion API 202611): what is open, what the shop joined, what awaits the owner.

Read-only. Registering products into a campaign still has no API (Seller Center Excel template), so the page
shows status and deadlines and the action happens in Seller Center. Proven live 13 Dec 2026: 7 campaign groups,
41 joined campaigns (13 active), and one registration made by TikTok ops (GARDENIA, 1 Dec 2025) that had waited a
year for the owner's confirmation because nothing surfaced it.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from services.sku_baru import nama_produk
from services.teks_id import tanggal

logger = get_logger(__name__)

V = "/promotion/202611"
HALAMAN_MAKS = 10
BERJALAN = ("ACTIVE", "UPCOMING")
STATISTIK = ("registered", "approved", "scheduled", "under_review", "rejected", "expired", "suspended",
             "withdrawal_under_review")
SUMBER = {"OPS_REGISTER": "didaftarkan tim TikTok", "AUTO_ENROLL": "didaftarkan otomatis oleh TikTok",
          "SELLER_REGISTER": "didaftarkan dari toko", "SELLER_CENTER": "didaftarkan dari Seller Center"}
# Registrations still in play; a joined campaign whose products all expired is history, not "running".
HIDUP = ("approved", "scheduled", "under_review", "withdrawal_under_review")
URL = "/promosi?tab=campaign"


async def _semua(client, path: str, kunci: str, params: dict, ukuran: int) -> list[dict]:
    """Every page of a 202611 list (page_token until next_page_token is empty or stops moving)."""
    hasil: list[dict] = []
    token = ""
    for _ in range(HALAMAN_MAKS):
        p = {**params, "page_size": ukuran}
        if token:
            p["page_token"] = token
        data = await client._get(path, p)
        hasil += [x for x in data.get(kunci) or [] if isinstance(x, dict)]
        lanjut = data.get("next_page_token") or ""
        if not lanjut or lanjut == token:
            break
        token = lanjut
    return hasil


def _waktu(v) -> datetime | None:
    if not isinstance(v, str) or not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None


def ringkas_campaign(c: dict) -> dict:
    daftar = c.get("registration_period") or {}
    periode = c.get("campaign_period") or {}
    stat = c.get("registration_statistics") or {}
    blok = ((c.get("registration_summary") or {}).get("registration_block_reason") or {}).get("code")
    return {
        "id": str(c.get("id") or ""),
        "judul": (c.get("title") or "").strip(),
        "tipe": c.get("type"),
        "subtipe": [s for s in c.get("subtypes") or [] if isinstance(s, str)],
        "status": c.get("campaign_status"),
        "daftar_mulai": daftar.get("start_time"), "daftar_sampai": daftar.get("end_time"),
        "mulai": periode.get("start_time"), "sampai": periode.get("end_time"),
        "ikut": bool(c.get("has_joined")),
        "menunggu": int((c.get("pending_registration_statistics") or {}).get("total_count") or 0),
        "blok": blok,
        "statistik": {k: int(stat[f"{k}_count"]) for k in STATISTIK if isinstance(stat.get(f"{k}_count"), int)},
        "hidup": sum(int(stat.get(f"{k}_count") or 0) for k in HIDUP),
    }


def ringkas_registrasi(r: dict) -> dict:
    return {
        "registration_id": str(r.get("registration_id") or ""),
        "campaign_id": str(r.get("product_campaign_id") or ""),
        "campaign": (r.get("product_campaign_title") or "").strip(),
        "product_id": str(r.get("product_id") or ""),
        "produk": nama_produk(r.get("product_title"), None),
        "judul_produk": r.get("product_title"),
        "status": r.get("registration_status"),
        "sumber": r.get("registration_source"),
        "sejak": r.get("register_time"),
    }


def susun(grup: list[dict], terdaftar: list[dict], menunggu: list[dict], jumlah: dict,
          sekarang: datetime | None = None) -> dict:
    """Pure: raw 202611 lists -> page sections. `terbuka` = campaigns the shop can still register for."""
    sekarang = sekarang or datetime.now(timezone.utc)
    batas: dict[str, str | None] = {}
    terbuka = []
    for g in grup:
        for c in g.get("campaigns") or []:
            if not isinstance(c, dict):
                continue
            x = ringkas_campaign(c)
            batas[x["id"]] = x["daftar_sampai"]
            tutup, buka = _waktu(x["daftar_sampai"]), _waktu(x["daftar_mulai"])
            if x["ikut"] or x["blok"] or (tutup and tutup <= sekarang) or (buka and buka > sekarang):
                continue
            terbuka.append({**x, "grup": (g.get("title") or "").strip()})
    terbuka.sort(key=lambda x: x["daftar_sampai"] or "9999")

    diikuti = [ringkas_campaign(c) for c in terdaftar]
    berjalan = sorted((c for c in diikuti if c["status"] in BERJALAN), key=lambda c: c["hidup"] == 0)
    tunggu = []
    for r in menunggu:
        x = ringkas_registrasi(r)
        tunggu.append({**x, "daftar_sampai": batas.get(x["campaign_id"])})
    tunggu.sort(key=lambda x: x["sejak"] or "")
    return {
        "menunggu": tunggu,
        "berjalan": berjalan,
        "terbuka": terbuka,
        "jumlah": {"aktif": jumlah.get("active_count"), "semua": jumlah.get("all_count"),
                   "selesai": jumlah.get("ended_count"), "akan_datang": jumlah.get("upcoming_count")},
        "dibaca_pada": sekarang.isoformat(),
    }


async def beri_nama(db: AsyncSession, baris: list[dict]) -> None:
    """Our product name (seller SKU prefix) instead of the listing title; titles do not all follow
    "TOKO CONTOH Name | ...". Keeps the title-derived name when the product is not in the snapshot."""
    ids = list({r["product_id"] for r in baris if r.get("product_id")})
    if not ids:
        return
    nama = {r.pid: r.nama for r in (await db.execute(text("""
        select tiktok_product_id pid, mode() within group (order by split_part(seller_sku, '-', 1)) nama
        from tiktok_stock_snapshot where tiktok_product_id = any(:p) and coalesce(seller_sku, '') <> ''
        group by 1"""), {"p": ids})).all()}
    for r in baris:
        if nama.get(r.get("product_id")):
            r["produk"] = nama[r["product_id"]]


async def muat(client) -> dict:
    """All campaign reads for the page (about six GETs). Caller holds `async with client`."""
    grup = await _semua(client, f"{V}/campaign_groups", "campaign_groups", {}, 100)
    terdaftar = await _semua(client, f"{V}/registered_campaigns", "campaigns", {}, 100)
    menunggu = await _semua(client, f"{V}/pending_campaign_registrations", "registrations", {}, 20)
    jumlah = await client._get(f"{V}/registered_campaigns/counts", {})
    return susun(grup, terdaftar, menunggu, jumlah)


async def produk(client, campaign_id: str) -> dict:
    """Product registrations of one PRODUCT campaign (registered view), newest first as TikTok returns them."""
    rows = await _semua(client, f"{V}/product_campaigns/{campaign_id}/registrations", "registrations", {}, 20)
    daftar = [ringkas_registrasi(r) for r in rows]
    per_status: dict[str, int] = {}
    for r in daftar:
        per_status[r["status"] or "UNKNOWN"] = per_status.get(r["status"] or "UNKNOWN", 0) + 1
    return {"campaign_id": campaign_id, "produk": daftar, "per_status": per_status,
            "terpotong": len(rows) >= HALAMAN_MAKS * 20}


# ── Pending confirmation: what TikTok priced it at and what that leaves us ────

def _uang(x) -> float | None:
    try:
        return float((x or {}).get("amount"))
    except (TypeError, ValueError):
        return None


def rupiah(n: float) -> str:
    return ("-" if n < 0 else "") + f"Rp{abs(round(n)):,}".replace(",", ".")


def terjemah_alasan(pesan: str) -> str:
    """TikTok's blocker text in plain Indonesian for the patterns seen; anything else is shown as TikTok wrote it.
    14 Dec 2026, GARDENIA: 'Product sales must be >= abc in the last 30 days' (TikTok left the number as 'abc')."""
    m = re.match(r"Product sales must be >= (\S+) in the last (\d+) days", pesan or "")
    if m:
        batas = f" minimal {m.group(1)} pcs" if m.group(1).isdigit() else ""
        return f"penjualan produk {m.group(2)} hari terakhir masih di bawah batas campaign{batas}"
    return pesan


def nilai_sku(skus: list[dict], peta: dict[str, dict], hpp: dict[str, float], fee: float,
              alasan_tiktok: list[str] | None = None) -> dict:
    """Pure: the registration's SKUs at TikTok's proposed campaign price -> profit per piece and advice.
    Profit = price x (1 - fee) - HPP, the same break-even rule as every other price feature (shopee_promo)."""
    from services.shopee_promo import titik_impas
    baris = []
    for x in skus:
        sid = str(x.get("sku_id") or "")
        snap = peta.get(sid) or {}
        sku = snap.get("seller_sku")
        harga = _uang(x.get("campaign_price"))
        normal = _uang(x.get("retail_price")) or snap.get("harga")
        h = hpp.get(sku) if sku else None
        baris.append({
            "sku": sku or sid,
            "varian": " / ".join(str(a.get("value_name")) for a in x.get("sales_attributes") or [] if a.get("value_name")),
            "harga_campaign": harga, "harga_normal": normal, "hpp": h,
            "laba": round(harga * (1 - fee) - h) if harga and h else None,
            "impas": titik_impas(h, "tiktok") if h else None,
            "stok_dikunci": (x.get("reserved_stock") or {}).get("quantity"),
            "batas_terjual": (x.get("stock_limit") or {}).get("quantity"),
        })
    laba = [b["laba"] for b in baris if b["laba"] is not None]
    harga = [b["harga_campaign"] for b in baris if b["harga_campaign"]]
    normal = [b["harga_normal"] for b in baris if b["harga_normal"]]
    rugi = [b for b in baris if b["laba"] is not None and b["laba"] < 0]
    tanpa = [b for b in baris if b["laba"] is None]
    if alasan_tiktok:
        # TikTok itself says the product cannot join: confirming changes nothing.
        saran, alasan = "tolak", "Belum memenuhi syarat TikTok: " + "; ".join(terjemah_alasan(x) for x in alasan_tiktok)
    elif not baris or not harga:
        saran, alasan = "cek", "TikTok belum memberi harga campaign untuk produk ini"
    elif rugi:
        saran, alasan = "tolak", f"{len(rugi)} dari {len(baris)} varian rugi di harga campaign"
    elif tanpa:
        saran, alasan = "cek", f"{len(tanpa)} varian belum punya HPP, laba belum bisa dihitung"
    else:
        saran, alasan = "setujui", f"semua varian masih untung, paling sedikit {rupiah(min(laba))} per pcs"
    return {"sku": baris, "saran": saran, "alasan": alasan,
            "harga_campaign": [min(harga), max(harga)] if harga else None,
            "harga_normal": [min(normal), max(normal)] if normal else None,
            "laba": [min(laba), max(laba)] if laba else None, "fee": fee}


async def nilai_menunggu(db: AsyncSession, client, data: dict) -> None:
    """Adds `nilai` to each pending registration: one SKU read per registration (there are usually 0 to 2)."""
    from datetime import date
    from services.hpp_lookup import get_hpp_bulk
    from services.shopee_promo import fee_rate
    alasan: dict[str, list[str]] = {}
    for cid in {r.get("campaign_id") for r in data.get("menunggu") or [] if r.get("campaign_id")}:
        try:
            for x in await _semua(client, f"{V}/product_campaigns/{cid}/registrations", "registrations",
                                  {"registration_view": "PENDING_CONFIRMATION"}, 20):
                alasan[str(x.get("registration_id"))] = [str(a.get("reason_message")) for a in x.get("reasons") or []
                                                         if a.get("reason_message")]
        except ValueError as e:
            logger.warning("Alasan pendaftaran campaign %s tidak terbaca: %s", cid, str(e)[:200])
    for r in data.get("menunggu") or []:
        if not (r.get("campaign_id") and r.get("registration_id")):
            continue
        try:
            skus = await _semua(client, f"{V}/product_campaigns/{r['campaign_id']}/registrations/{r['registration_id']}/skus",
                                "skus", {}, 20)
        except ValueError as e:
            logger.warning("SKU pendaftaran %s tidak terbaca: %s", r["registration_id"], str(e)[:200])
            continue
        ids = [str(x.get("sku_id")) for x in skus if x.get("sku_id")]
        peta = {row.sid: {"seller_sku": row.sku, "harga": float(row.harga) if row.harga else None}
                for row in (await db.execute(text("""
                    select distinct on (tiktok_sku_id) tiktok_sku_id sid, seller_sku sku,
                           nullif(coalesce(original_price, price), 0) harga
                    from tiktok_stock_snapshot where tiktok_sku_id = any(:s) order by tiktok_sku_id, fetched_at desc"""),
                    {"s": ids})).all()}
        hari = date.today()
        skus_kita = [v["seller_sku"] for v in peta.values() if v.get("seller_sku")]
        h = await get_hpp_bulk(db, [(k, hari) for k in skus_kita], "tiktok")
        r["nilai"] = nilai_sku(skus, peta, {k: v for (k, _), v in h.items()}, fee_rate("tiktok"),
                               alasan.get(r["registration_id"]))


def _teks_nilai(n: dict | None) -> str | None:
    if n and not n.get("harga_campaign") and n.get("saran") == "tolak":
        return f"Saran: tolak. {n['alasan']}."
    if not n or not n.get("harga_campaign"):
        return None
    lo, hi = n["harga_campaign"]
    harga = rupiah(lo) if lo == hi else f"{rupiah(lo)} sampai {rupiah(hi)}"
    isi = f"Harga campaign dari TikTok {harga}"
    if n.get("harga_normal"):
        isi += f" (harga normal {rupiah(n['harga_normal'][1])})"
    if n.get("laba"):
        a, b = n["laba"]
        isi += f", laba per pcs {rupiah(a)}" + (f" sampai {rupiah(b)}" if a != b else "")
    saran = {"setujui": "Saran: setujui", "tolak": "Saran: tolak", "cek": "Saran: cek dulu"}[n["saran"]]
    return f"{isi}. {saran}, {n['alasan']}."


def teks_menunggu(baris: list[dict]) -> str:
    n = len(baris)
    isi = [f"TikTok mendaftarkan {n} produk ke campaign dan menunggu konfirmasi Anda:"]
    for r in baris:
        rinci = [SUMBER.get(r.get("sumber") or "", "")]
        if r.get("sejak"):
            rinci.append(f"sejak {tanggal(r['sejak'])}")
        if r.get("daftar_sampai"):
            rinci.append(f"pendaftaran ditutup {tanggal(r['daftar_sampai'])}")
        rinci = [x for x in rinci if x]
        isi.append(f"- {r['produk']} di {r['campaign']}" + (f" ({', '.join(rinci)})" if rinci else ""))
        nilai = _teks_nilai(r.get("nilai"))
        if nilai:
            isi.append(f"  {nilai}")
    isi.append("")
    isi.append("Setujui atau tolak di Seller Center TikTok, menu Campaign. Selama belum dikonfirmasi, "
               "produk itu tidak ikut campaign.")
    return "\n".join(isi)


async def kabari_menunggu(db: AsyncSession, data: dict) -> list[str]:
    """Email + push once per registration awaiting the owner's confirmation. Returns the registration ids told."""
    from services.warta import peringatan

    tunggu = [r for r in data.get("menunggu") or [] if r.get("registration_id")]
    if not tunggu:
        return []
    kunci = {r["registration_id"]: f"warta:campaign_menunggu:{r['registration_id']}" for r in tunggu}
    sudah = set((await db.execute(
        text("select kunci from push_state where kunci in :k").bindparams(bindparam("k", expanding=True)),
        {"k": list(kunci.values())})).scalars())
    baru = [r for r in tunggu if kunci[r["registration_id"]] not in sudah]
    if not baru or not await peringatan("Campaign TikTok menunggu konfirmasi", teks_menunggu(baru), url=URL):
        return []
    hari = datetime.now(timezone.utc).date().isoformat()
    for r in baru:
        await db.execute(text(
            "INSERT INTO push_state (kunci, nilai, diubah_at) VALUES (:k, :v, now()) ON CONFLICT (kunci) DO NOTHING"),
            {"k": kunci[r["registration_id"]], "v": hari})
    await db.commit()
    return [r["registration_id"] for r in baru]
