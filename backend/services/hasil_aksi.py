"""Penilaian hasil aksi — apakah yang sudah dikerjakan (otomatis atau disetujui) benar-benar berhasil.

Tanpa ini sistem hanya bertindak, tidak pernah tahu mana yang bekerja. Sumber aksi:
- perubahan harga (audit_logs SHOPEE/LAZADA/TIKTOK_PRICE_UPDATE): pcs & omzet produk itu di marketplace
  itu, 14 hari sebelum vs sesudah, DIBANDINGKAN tren toko di marketplace yang sama (kalau seluruh toko
  naik 30%, produk yang naik 30% tidak dianggap berhasil karena harganya);
- undangan kreator TikTok (kreator_undangan): penjualan kreator itu setelah diundang (pesanan affiliate);
- undangan kreator Shopee (audit SHOPEE_UNDANG_KREATOR): kinerja affiliate 30 hari dari AMS;
- perubahan judul produk TikTok (terdeteksi saat sinkron katalog, migrasi 066): pcs 14 hari sebelum vs sesudah;
- komisi khusus kreator TikTok (usulan disetujui): pcs kreator 14 hari sebelum vs sesudah, dibandingkan
  tren seluruh penjualan affiliate.

Angka dihitung kode; hanya membaca.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger

logger = get_logger(__name__)

JENDELA_HARI = 14
MIN_HARI_NILAI = 7          # verdict only once at least a week has passed since the action
RIWAYAT_HARI = 60
NAIK, TURUN = 1.25, 0.8     # lift vs store trend
MIN_PCS_NILAI = 4           # fewer pcs before+after = too few to judge
UMUR_CACHE_DETIK = 3600
_cache: dict = {"waktu": 0.0, "isi": None}

_AKSI_HARGA = {"SHOPEE_PRICE_UPDATE": "shopee", "LAZADA_PRICE_UPDATE": "lazada", "TIKTOK_PRICE_UPDATE": "tiktok"}


def produk_dari_sku(sku: str | None) -> str | None:
    return (sku or "").split("-")[0].strip().lower() or None


def _angka(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def perubahan_harga(detail: dict | None) -> list[dict]:
    d = detail if isinstance(detail, dict) else {}
    hasil = []
    for it in (d.get("items") or []) + (d.get("models") or []) + (d.get("skus") or []):
        if not isinstance(it, dict) or not it.get("seller_sku"):
            continue
        hasil.append({"seller_sku": str(it["seller_sku"]),
                      "dari": _angka(it.get("old_price", it.get("dari", it.get("current_price")))),
                      # Lazada logs the special price separately; when set it is what buyers pay.
                      "ke": _angka(it.get("new_sale_price") or it.get("new_price", it.get("ke", it.get("price"))))})
    return hasil


def nilai(p_seb: float, p_ses: float, t_seb: float, t_ses: float, hari_seb: float, hari_ses: float,
          min_hari: float = MIN_HARI_NILAI) -> dict:
    if hari_ses < min_hari:
        return {"verdict": "menunggu", "lift": None}
    if p_seb + p_ses == 0:
        return {"verdict": "tidak_laku", "lift": None}
    if p_seb + p_ses < MIN_PCS_NILAI:
        return {"verdict": "data_sedikit", "lift": None}
    tren_toko = (t_ses / hari_ses) / (t_seb / hari_seb) if t_seb > 0 and t_ses > 0 else 1.0
    if p_seb == 0:
        return {"verdict": "naik", "lift": None}
    lift = ((p_ses / hari_ses) / (p_seb / hari_seb)) / tren_toko
    verdict = "naik" if lift >= NAIK else "turun" if lift <= TURUN else "datar"
    return {"verdict": verdict, "lift": round(lift, 2)}


def _detail(v):
    return json.loads(v) if isinstance(v, str) else v


async def _aksi_harga(db: AsyncSession, sekarang: datetime) -> list[dict]:
    rows = (await db.execute(text("""
        select action, created_at, username_snapshot, detail from audit_logs
        where action = any(:aksi) and created_at >= :mulai order by created_at"""),
        {"aksi": list(_AKSI_HARGA), "mulai": sekarang - timedelta(days=RIWAYAT_HARI)})).all()
    # One action = one product on one marketplace on one day (a price change touches all its variants).
    grup: dict[tuple, dict] = {}
    for r in rows:
        mp = _AKSI_HARGA[r.action]
        for c in perubahan_harga(_detail(r.detail)):
            p = produk_dari_sku(c["seller_sku"])
            if not p:
                continue
            k = (mp, p, r.created_at.date())
            g = grup.setdefault(k, {"jenis": "harga", "marketplace": mp, "produk": p, "waktu": r.created_at,
                                    "oleh": r.username_snapshot, "dari": set(), "ke": set()})
            if c["dari"]:
                g["dari"].add(round(c["dari"]))
            if c["ke"]:
                g["ke"].add(round(c["ke"]))
    hasil = []
    for g in grup.values():
        dari, ke = sorted(g.pop("dari")), sorted(g.pop("ke"))
        g["harga_dari"] = [dari[0], dari[-1]] if dari else None
        g["harga_ke"] = [ke[0], ke[-1]] if ke else None
        g["arah"] = (None if not dari or not ke else
                     "naik" if sum(ke) / len(ke) > sum(dari) / len(dari) else "turun")
        hasil.append(g)
    return hasil


async def _kinerja(db: AsyncSession, mp: str, t: datetime, akhir: datetime, hari_seb: float, *,
                   produk: str | None = None, skus: list[str] | None = None,
                   min_hari: float = MIN_HARI_NILAI) -> dict:
    awal = t - timedelta(days=hari_seb)
    cocok = ("lower(split_part(seller_sku, '-', 1)) = :p" if produk is not None
             else "lower(seller_sku) = any(:skus)")
    r = (await db.execute(text(f"""
        with c as (
          select coalesce(paid_time, created_at) ts, quantity q, net_sales ns, {cocok} produk
          from clean_sales
          where marketplace = :mp and is_fake_order is not true and cancelled_time is null
            and coalesce(paid_time, created_at) >= :awal and coalesce(paid_time, created_at) < :akhir)
        select coalesce(sum(q) filter (where produk and ts < :t), 0) p_seb,
               coalesce(sum(q) filter (where produk and ts >= :t), 0) p_ses,
               coalesce(sum(ns) filter (where produk and ts < :t), 0) o_seb,
               coalesce(sum(ns) filter (where produk and ts >= :t), 0) o_ses,
               coalesce(sum(q) filter (where ts < :t), 0) t_seb,
               coalesce(sum(q) filter (where ts >= :t), 0) t_ses
        from c"""), {**({"p": produk} if produk is not None else {"skus": [x.lower() for x in skus or []]}),
                     "mp": mp, "awal": awal, "akhir": akhir, "t": t})).one()
    hari_ses = max(0.0, (akhir - t).total_seconds() / 86400)
    v = nilai(float(r.p_seb), float(r.p_ses), float(r.t_seb), float(r.t_ses), hari_seb, max(hari_ses, 0.01), min_hari)
    per_hari = lambda x, h: round(float(x) / h, 2) if h > 0 else None  # noqa: E731
    return {**v, "hari_sesudah": round(hari_ses, 1),
            "sebelum": {"pcs": int(r.p_seb), "omzet": round(float(r.o_seb)), "pcs_per_hari": per_hari(r.p_seb, hari_seb)},
            "sesudah": {"pcs": int(r.p_ses), "omzet": round(float(r.o_ses)), "pcs_per_hari": per_hari(r.p_ses, hari_ses)},
            "toko_pcs_per_hari": {"sebelum": per_hari(r.t_seb, hari_seb), "sesudah": per_hari(r.t_ses, hari_ses)}}


async def _promo(db: AsyncSession, sekarang: datetime) -> list[dict]:
    rows = (await db.execute(text("""
        select jenis, marketplace, nama, mulai_at, berakhir_at, skus from promo_eksperimen
        where mulai_at >= :mulai and mulai_at < :sekarang order by mulai_at"""),
        {"mulai": sekarang - timedelta(days=RIWAYAT_HARI), "sekarang": sekarang})).all()
    hasil = []
    for r in rows:
        skus = list(_detail(r.skus) or [])
        if not skus:
            continue
        akhir = min(r.berakhir_at, sekarang)
        hari = max((akhir - r.mulai_at).total_seconds() / 86400, 0.01)
        selesai = sekarang >= r.berakhir_at
        k = await _kinerja(db, r.marketplace, r.mulai_at, akhir, hari, skus=skus,
                           min_hari=0 if selesai else MIN_HARI_NILAI)
        hasil.append({"jenis": "promo", "marketplace": r.marketplace, "nama": r.nama, "tipe": r.jenis,
                      "produk": ", ".join(sorted({produk_dari_sku(x) or x for x in skus}))[:80],
                      "waktu": r.mulai_at, "berakhir": r.berakhir_at.isoformat(), "selesai": selesai, **k})
    return hasil


def nilai_undangan(pcs_sesudah: int, hari_sesudah: float) -> str:
    if pcs_sesudah > 0:
        return "menjual"
    return "belum_menjual" if hari_sesudah >= JENDELA_HARI else "menunggu"


async def _undangan_tiktok(db: AsyncSession, sekarang: datetime) -> list[dict]:
    from services.tiktok_affiliate_pesanan import jual_kreator, pesanan_mentah
    try:
        rows = (await db.execute(text(
            "select username, diundang_at, komisi_pct from kreator_undangan where diundang_at >= :mulai"),
            {"mulai": sekarang - timedelta(days=RIWAYAT_HARI)})).all()
    except Exception:  # noqa: BLE001 — migrasi 061 belum diterapkan
        await db.rollback()
        return []
    if not rows:
        return []
    orders = await pesanan_mentah(db, RIWAYAT_HARI)
    hasil = []
    for r in rows:
        t = int(r.diundang_at.timestamp())
        hari = (sekarang - r.diundang_at).total_seconds() / 86400
        ses = jual_kreator(orders, r.username, t, t + 30 * 86400)
        seb = jual_kreator(orders, r.username, t - 30 * 86400, t)
        hasil.append({"jenis": "undangan", "marketplace": "tiktok", "kreator": r.username,
                      "waktu": r.diundang_at, "komisi_pct": float(r.komisi_pct) if r.komisi_pct else None,
                      "hari_sesudah": round(hari, 1), "sebelum": seb, "sesudah": ses,
                      "verdict": nilai_undangan(ses["pcs"], hari)})
    return hasil


async def _undangan_shopee(db: AsyncSession, sekarang: datetime) -> list[dict]:
    from services.shopee_undangan import _klien
    rows = (await db.execute(text("""
        select created_at, detail from audit_logs
        where action = 'SHOPEE_UNDANG_KREATOR' and created_at >= :mulai order by created_at"""),
        {"mulai": sekarang - timedelta(days=RIWAYAT_HARI)})).all()
    diundang: dict[int, datetime] = {}
    nama: dict[int, str] = {}
    for r in rows:
        d = _detail(r.detail) or {}
        if d.get("galat"):
            continue
        nama.update({int(k): v for k, v in (d.get("kreator_nama") or {}).items() if v})
        for a in ((d.get("body") or {}).get("affiliate_list") or []):
            aid = int(a.get("affiliate_id") or 0)
            if aid and aid not in diundang:
                diundang[aid] = r.created_at
    if not diundang:
        return []
    # AMS data lags ~2 days and only offers fixed periods; Last30d covers every invite made so far.
    f = lambda d: d.strftime("%Y%m%d")  # noqa: E731
    params = {"period_type": "Last30d", "order_type": "ConfirmedOrder", "page_size": 20,
              "start_date": f(sekarang - timedelta(days=31)), "end_date": f(sekarang - timedelta(days=2))}
    kinerja: dict[int, dict] = {}
    client = await _klien(db)
    async with client:
        for halaman in range(1, 11):
            d = ((await client._get("/api/v2/ams/get_affiliate_performance", {**params, "page_no": halaman}))
                 or {}).get("response") or {}
            for x in d.get("list") or []:
                kinerja[int(x.get("affiliate_id") or 0)] = x
            if not d.get("has_more"):
                break
    hasil = []
    for aid, t in diundang.items():
        k = kinerja.get(aid) or {}
        hari = (sekarang - t).total_seconds() / 86400
        pcs = int(k.get("items_sold") or 0)
        hasil.append({"jenis": "undangan", "marketplace": "shopee",
                      "kreator": k.get("affiliate_username") or nama.get(aid) or k.get("affiliate_name") or f"affiliate {aid}",
                      "waktu": t, "hari_sesudah": round(hari, 1),
                      "sesudah": {"pcs": pcs, "omzet": round(_angka(k.get("sales")) or 0), "klik": int(k.get("clicks") or 0)},
                      "verdict": nilai_undangan(pcs, hari)})
    return hasil


async def _judul(db: AsyncSession, sekarang: datetime) -> list[dict]:
    rows = (await db.execute(text("""
        select r.product_id, r.judul_lama, r.judul_baru, r.terdeteksi_at,
               (select array_agg(distinct lower(s.seller_sku)) from tiktok_stock_snapshot s
                where s.tiktok_product_id = r.product_id and s.seller_sku is not null) skus
        from judul_produk_riwayat r where r.marketplace = 'tiktok' and r.terdeteksi_at >= :mulai
        order by r.terdeteksi_at"""), {"mulai": sekarang - timedelta(days=RIWAYAT_HARI)})).all()
    hasil = []
    for r in rows:
        if not r.skus:
            continue
        k = await _kinerja(db, "tiktok", r.terdeteksi_at,
                           min(sekarang, r.terdeteksi_at + timedelta(days=JENDELA_HARI)), JENDELA_HARI,
                           skus=list(r.skus))
        hasil.append({"jenis": "judul", "marketplace": "tiktok", "nama": r.judul_baru[:90], "tipe": "judul",
                      "produk": produk_dari_sku(r.skus[0]) or r.product_id, "judul_lama": r.judul_lama,
                      "waktu": r.terdeteksi_at, **k})
    return hasil


def _pcs_affiliate(orders: list[dict], mulai: int, akhir: int, username: str | None = None) -> int:
    u = username.lower() if username else None
    n = 0
    for o in orders:
        if not mulai <= int(o.get("create_time") or 0) < akhir:
            continue
        for s in o.get("skus") or []:
            c = str(s.get("creator_username") or "").lower()
            if c and (u is None or c == u):
                n += int(s.get("quantity") or 0)
    return n


async def _komisi(db: AsyncSession, sekarang: datetime) -> list[dict]:
    from services.tiktok_affiliate_pesanan import pesanan_mentah
    rows = (await db.execute(text("""
        select payload->>'username' username, diputuskan_at from aksi_usulan
        where jenis = 'komisi_kreator_tiktok' and status = 'selesai' and diputuskan_at >= :mulai"""),
        {"mulai": sekarang - timedelta(days=RIWAYAT_HARI)})).all()
    if not rows:
        return []
    orders = await pesanan_mentah(db, RIWAYAT_HARI)
    hasil = []
    for r in rows:
        t = int(r.diputuskan_at.timestamp())
        akhir = int(min(sekarang, r.diputuskan_at + timedelta(days=JENDELA_HARI)).timestamp())
        jendela = JENDELA_HARI * 86400
        p_seb = _pcs_affiliate(orders, t - jendela, t, r.username)
        p_ses = _pcs_affiliate(orders, t, akhir, r.username)
        t_seb = _pcs_affiliate(orders, t - jendela, t)
        t_ses = _pcs_affiliate(orders, t, akhir)
        hari_ses = max((akhir - t) / 86400, 0.01)
        v = nilai(p_seb, p_ses, t_seb, t_ses, JENDELA_HARI, hari_ses)
        hasil.append({"jenis": "komisi", "marketplace": "tiktok", "nama": f"Komisi khusus @{r.username}",
                      "tipe": "komisi", "produk": f"@{r.username}", "kreator": r.username,
                      "waktu": r.diputuskan_at, "berakhir": (r.diputuskan_at + timedelta(days=30)).isoformat(),
                      "selesai": hari_ses >= JENDELA_HARI, **v,
                      "hari_sesudah": round(hari_ses, 1),
                      "sebelum": {"pcs": p_seb, "pcs_per_hari": round(p_seb / JENDELA_HARI, 2)},
                      "sesudah": {"pcs": p_ses, "pcs_per_hari": round(p_ses / hari_ses, 2)}})
    return hasil


def bobot_jenis(aksi: list[dict]) -> dict[str, dict]:
    """Track record per proposal kind, from judged outcomes: {jenis_usulan: {berhasil, gagal, skor}}.

    skor = (berhasil + 1) / (dinilai + 2): 0.5 with no history, moving with evidence. A price RAISE succeeds
    when sales did not fall (the goal is margin); a price CUT, a commission tier or a promo succeeds only
    when sales rose."""
    hitung = {"harga_shopee": [0, 0], "harga_tiktok": [0, 0], "komisi_kreator_tiktok": [0, 0]}
    for a in aksi:
        v = a.get("verdict")
        if v not in ("naik", "turun", "datar"):
            continue
        if a["jenis"] == "harga" and a.get("arah") == "naik":
            hitung["harga_shopee"][0 if v != "turun" else 1] += 1
        elif a["jenis"] == "harga" and a.get("arah") == "turun":
            hitung["harga_tiktok"][0 if v == "naik" else 1] += 1
        elif a["jenis"] == "komisi":
            hitung["komisi_kreator_tiktok"][0 if v == "naik" else 1] += 1
    # Every price CUT (any marketplace) is evidence for both cut proposals: TikTok listing and Lazada discount.
    hitung["harga_lazada"] = list(hitung["harga_tiktok"])
    return {j: {"berhasil": b, "gagal": g, "skor": round((b + 1) / (b + g + 2), 2)} for j, (b, g) in hitung.items()}


def ringkas(aksi: list[dict]) -> dict:
    per: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    for a in aksi:
        per[a["jenis"]][a["verdict"]] += 1
    return {k: dict(v) for k, v in per.items()}


async def muat(db: AsyncSession, segar: bool = False) -> dict:
    if not segar and _cache["isi"] and time.time() - _cache["waktu"] < UMUR_CACHE_DETIK:
        return _cache["isi"]
    sekarang = datetime.now(timezone.utc)
    aksi, galat = [], {}
    harga = await _aksi_harga(db, sekarang)
    for a in harga:
        a.update(await _kinerja(db, a["marketplace"], a["waktu"],
                                min(sekarang, a["waktu"] + timedelta(days=JENDELA_HARI)), JENDELA_HARI,
                                produk=a["produk"]))
    aksi += harga
    for nama, f in (("promo", _promo), ("undangan_tiktok", _undangan_tiktok), ("undangan_shopee", _undangan_shopee),
                    ("komisi", _komisi), ("judul", _judul)):
        try:
            aksi += await f(db, sekarang)
        except Exception as e:  # noqa: BLE001 — one source failing must not hide the others
            await db.rollback()
            logger.warning("Hasil aksi %s gagal: %s", nama, str(e)[:300])
            galat[nama] = type(e).__name__
    aksi.sort(key=lambda a: a["waktu"], reverse=True)
    for a in aksi:
        a["waktu"] = a["waktu"].isoformat()
    isi = {"status": "ok", "diperiksa_pada": sekarang.isoformat(), "jendela_hari": JENDELA_HARI,
           "ringkasan": ringkas(aksi), "aksi": aksi, "galat": galat}
    _cache.update(waktu=time.time(), isi=isi)
    return isi


LABEL = {"naik": "naik", "turun": "turun", "datar": "tidak berubah", "menjual": "sudah menjual",
         "belum_menjual": "belum menjual", "menunggu": "belum 7 hari", "tidak_laku": "tidak laku sebelum & sesudah",
         "data_sedikit": "data terlalu sedikit"}


def teks_mingguan(isi: dict) -> str | None:
    harga = [a for a in isi["aksi"] if a["jenis"] in ("harga", "promo", "komisi", "judul") and a["verdict"] in ("naik", "turun")]
    undangan = [a for a in isi["aksi"] if a["jenis"] == "undangan" and a["verdict"] != "menunggu"]
    if not harga and not undangan:
        return None
    baris = ["Hasil aksi (14 hari sebelum vs sesudah, dikoreksi tren toko)"]
    for a in harga[:8]:
        arah = f"harga {a['arah']} " if a.get("arah") else f"{a['tipe']} " if a["jenis"] in ("promo", "komisi", "judul") else ""
        baris.append(f"- {a['produk'].title()} {a['marketplace']}: {arah}-> penjualan {LABEL[a['verdict']]} "
                     f"({a['sebelum']['pcs']} -> {a['sesudah']['pcs']} pcs)")
    if undangan:
        jual = [a for a in undangan if a["verdict"] == "menjual"]
        baris.append(f"Undangan kreator: {len(jual)} dari {len(undangan)} sudah menjual"
                     + (": " + ", ".join(f"{a['kreator']} {a['sesudah']['pcs']} pcs" for a in jual[:5]) if jual else ""))
    baris.append("Detail: Peluang > Hasil aksi")
    return "\n".join(baris)
