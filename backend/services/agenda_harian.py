"""Daily agenda (Telegram, ~08 WIB): what needs the owner today, and which proposals the system picks.

Picking is driven by track record: each proposal kind gets a score from judged outcomes of past actions
of that kind (services/hasil_aksi.bobot_jenis). Kinds whose past actions mostly backfired are held back
and named instead of proposed; kinds the owner rejected for the same target recently are not repeated.
Numbers are computed here; the LLM (optional) only writes a two-sentence focus from these facts.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings
from services import aksi_usulan as au
from services.merek import buang_merek

logger = get_logger(__name__)

WIB = timezone(timedelta(hours=7))
JAM_KIRIM_WIB = 8
MAKS_USULAN_HARI = 2
TTL_HARGA_MENIT = 12 * 60     # a working day to decide; executors re-check the listing price (±5%) anyway
MIN_DINILAI_TAHAN = 3        # judged outcomes needed before a kind can be held back
SKOR_TAHAN = 0.35
HARI_TOLAK = {"harga_shopee": 14, "harga_tiktok": 14, "harga_lazada": 14, "komisi_kreator_tiktok": 30}
LABEL_JENIS = {"harga_shopee": "naikkan harga Shopee", "harga_tiktok": "turunkan harga TikTok",
               "harga_lazada": "harga diskon Lazada",
               "komisi_kreator_tiktok": "komisi khusus kreator"}

KODE_LISTING = {"MAIN_IMG_NUMBER_LESS_THAN_FIVE": "foto < 5", "SEO_DIAGNOSTIC_ITEM": "judul kurang kata kunci",
                "MAIN_IMG_FIRST_IMG_MISSING_PRODUCT_SUBSTANCE": "foto utama kurang jelas",
                "MAIN_IMG_FIRST_IMG_PSORIASIS": "foto ada logo", "DESCRIPTION_HAVE_TOO_LONG_PARAGRAPH": "deskripsi"}


def nama_pendek(judul: str | None) -> str:
    t = buang_merek(judul)
    m = re.match(r'^["“](.+?)["”]', t)
    if m:
        return m.group(1).strip()
    return (t.split("|")[0].strip() if "|" in t else t.split(" ")[0]) or (judul or "")


def kemajuan_listing(lama: dict[str, list[str]], sekarang: dict[str, list[str]], nama: dict[str, str]) -> list[dict]:
    selesai = []
    for pid, kode_lama in lama.items():
        if pid not in sekarang:
            continue
        for k in kode_lama:
            if k not in sekarang[pid]:
                selesai.append({"produk": nama.get(pid) or pid, "masalah": KODE_LISTING.get(k, k.lower())})
    return selesai


async def _listing(db: AsyncSession, simpan: bool) -> dict:
    from sqlalchemy import text
    from services import optimasi_listing
    ol = await optimasi_listing.muat(db)
    produk = [p for p in ol.get("produk") or [] if p.get("masalah") is not None]
    sekarang = {p["product_id"]: sorted({m["kode"] for m in p["masalah"] if m.get("kode")}) for p in produk}
    nama = {p["product_id"]: nama_pendek(p.get("nama")) for p in produk}
    tersimpan = (await db.execute(text("select nilai from push_state where kunci = 'listing_masalah'"))).scalar()
    lama = json.loads(tersimpan) if tersimpan else {}
    per_kode: dict[str, int] = {}
    for kode in sekarang.values():
        for k in kode:
            per_kode[KODE_LISTING.get(k, k.lower())] = per_kode.get(KODE_LISTING.get(k, k.lower()), 0) + 1
    if simpan and produk:
        await db.execute(text(
            "INSERT INTO push_state (kunci, nilai, diubah_at) VALUES ('listing_masalah', :v, now()) "
            "ON CONFLICT (kunci) DO UPDATE SET nilai = EXCLUDED.nilai, diubah_at = now()"),
            {"v": json.dumps(sekarang)})
        await db.commit()
    return {"perlu": sum(1 for k in sekarang.values() if k), "per_kode": per_kode,
            "selesai": kemajuan_listing(lama, sekarang, nama)[:8]}


_SISTEM = ("Kamu asisten toko fashion. Dari FAKTA JSON, tulis maksimal 2 kalimat Bahasa Indonesia: apa yang "
           "paling penting dikerjakan pemilik hari ini dan kenapa. Pakai hanya angka yang ada di fakta, "
           "jangan mengarang, jangan pakai markdown.")


def tahan(bobot: dict) -> bool:
    return bobot["berhasil"] + bobot["gagal"] >= MIN_DINILAI_TAHAN and bobot["skor"] < SKOR_TAHAN


def baru_dinilai(a: dict, sekarang: datetime) -> bool:
    umur = (sekarang - datetime.fromisoformat(a["waktu"])).total_seconds() / 86400
    return 7 <= umur < 8 or 14 <= umur < 15


async def _kandidat(db: AsyncSession) -> dict[str, list[dict]]:
    from services import aksi_harga_lazada, aksi_harga_shopee, aksi_harga_tiktok, aksi_komisi_kreator
    hasil: dict[str, list[dict]] = {}
    sumber = (
        ("harga_shopee", lambda: aksi_harga_shopee.usulkan_dari_peluang(db, maks=3, pratinjau=True),
         lambda u: ("item_id", str(u["payload"]["item_id"])), lambda u: u["seller_sku"]),
        ("harga_tiktok", lambda: aksi_harga_tiktok.usulkan_dari_peluang(db, maks=3, pratinjau=True),
         lambda u: ("seller_sku", u["seller_sku"]), lambda u: u["seller_sku"]),
        ("harga_lazada", lambda: aksi_harga_lazada.usulkan_dari_peluang(db, maks=3, pratinjau=True),
         lambda u: ("produk", u["produk"]), lambda u: u["produk"]),
        ("komisi_kreator_tiktok", lambda: aksi_komisi_kreator.usulkan(db, maks=3, pratinjau=True),
         lambda u: ("username", u["username"]), lambda u: u["username"]),
    )
    for jenis, ambil, kunci, target in sumber:
        try:
            r = await ambil()
        except Exception as e:  # noqa: BLE001 — one producer failing must not hide the others
            await db.rollback()
            logger.warning("Agenda: kandidat %s gagal: %s", jenis, str(e)[:200])
            continue
        daftar = []
        for u in r.get("dibuat") or []:
            k, v = kunci(u)
            if await au.baru_ditolak(db, jenis, k, v, HARI_TOLAK[jenis]):
                continue
            daftar.append({"jenis": jenis, "target": target(u), "ringkasan": u["ringkasan"]})
        hasil[jenis] = daftar
    return hasil


def pilih(kandidat: dict[str, list[dict]], bobot: dict[str, dict], maks: int = MAKS_USULAN_HARI) -> tuple[list[dict], list[dict]]:
    dipilih, ditahan = [], []
    for jenis in sorted(kandidat, key=lambda j: -bobot.get(j, {"skor": 0.5})["skor"]):
        if not kandidat[jenis]:
            continue
        b = bobot.get(jenis) or {"berhasil": 0, "gagal": 0, "skor": 0.5}
        if tahan(b):
            ditahan.append({"jenis": jenis, "jumlah": len(kandidat[jenis]), **b})
        elif len(dipilih) < maks:
            dipilih.append({**kandidat[jenis][0], "skor": b["skor"], "rekam": b})
    return dipilih, ditahan


async def _buat(db: AsyncSession, p: dict) -> dict | None:
    """Create the real (pending) proposal for a picked preview; producers recheck every gate."""
    from services import aksi_harga_lazada, aksi_harga_shopee, aksi_harga_tiktok, aksi_komisi_kreator
    if p["jenis"] == "harga_lazada":
        r = await aksi_harga_lazada.usulkan_dari_peluang(db, maks=1, hanya_sku=p["target"], ttl_menit=TTL_HARGA_MENIT)
    elif p["jenis"] == "harga_shopee":
        r = await aksi_harga_shopee.usulkan_dari_peluang(db, maks=1, hanya_sku=p["target"], ttl_menit=TTL_HARGA_MENIT)
    elif p["jenis"] == "harga_tiktok":
        r = await aksi_harga_tiktok.usulkan_dari_peluang(db, maks=1, hanya_sku=p["target"], ttl_menit=TTL_HARGA_MENIT)
    else:
        r = await aksi_komisi_kreator.usulkan(db, maks=1, hanya=p["target"])
    return (r.get("dibuat") or [None])[0]


async def susun(db: AsyncSession, buat: bool = False, fokus: bool = True) -> dict:
    from services import hasil_aksi
    from services.restock_engine import compute_restock
    sekarang = datetime.now(timezone.utc)
    isi: dict = {"tanggal": sekarang.astimezone(WIB).date().isoformat(), "galat": {}}

    isi["menunggu"] = [{**u, "kedaluwarsa_at": u["kedaluwarsa_at"].isoformat()} for u in await au.daftar_menunggu(db)]
    try:
        r = await compute_restock(db)
        isi["restock"] = [{"produk": x["product_name"] or x["canonical_sku"], "sku": x["canonical_sku"],
                           "stok": x["stock"], "hari_tersisa": x["days_left"], "pesan": x["reorder_qty"]}
                          for x in r["items"] if x["urgency"] == "high" and x["needs_restock"] and not x["pre_order"]][:5]
    except Exception as e:  # noqa: BLE001
        await db.rollback()
        isi["restock"], isi["galat"]["restock"] = [], type(e).__name__
    try:
        h = await hasil_aksi.muat(db)
        aksi = h["aksi"]
    except Exception as e:  # noqa: BLE001
        await db.rollback()
        aksi, isi["galat"]["hasil"] = [], type(e).__name__
    bobot = hasil_aksi.bobot_jenis(aksi)
    isi["rekam_jejak"] = bobot
    isi["baru_dinilai"] = [{"nama": a.get("nama") or a.get("produk") or a.get("kreator"), "jenis": a["jenis"],
                            "marketplace": a["marketplace"], "arah": a.get("arah"), "verdict": a["verdict"],
                            "sebelum": (a.get("sebelum") or {}).get("pcs"), "sesudah": (a.get("sesudah") or {}).get("pcs")}
                           for a in aksi if a["jenis"] in ("harga", "promo", "komisi", "judul")
                           and a["verdict"] in ("naik", "turun", "datar") and baru_dinilai(a, sekarang)][:5]
    und = [a for a in aksi if a["jenis"] == "undangan"]
    isi["undangan"] = {"total": len(und), "menjual": [f"{a['kreator']} ({a['sesudah']['pcs']} pcs)"
                                                     for a in und if a["verdict"] == "menjual"][:5]}

    try:
        isi["listing"] = await _listing(db, simpan=buat)
    except Exception as e:  # noqa: BLE001
        await db.rollback()
        isi["listing"], isi["galat"]["listing"] = None, type(e).__name__
    dipilih, ditahan = pilih(await _kandidat(db), bobot)
    isi["ditahan"] = ditahan
    isi["dipilih"] = dipilih
    isi["dibuat"] = []
    isi["telegram"] = bool(settings.TELEGRAM_APPROVAL_AKTIF)
    if buat:   # created either way; Telegram buttons only when approval there is on, else the dashboard
        for p in dipilih:
            try:
                u = await _buat(db, p)
            except Exception as e:  # noqa: BLE001
                await db.rollback()
                logger.warning("Agenda: buat usulan %s gagal: %s", p["jenis"], str(e)[:200])
                continue
            if u and u.get("id"):
                isi["dibuat"].append(u)
    isi["fokus"] = await _fokus(isi) if fokus else None
    return isi


async def _fokus(isi: dict) -> str | None:
    if not settings.OPENROUTER_API_KEY:
        return None
    from services import llm
    fakta = {"usulan_menunggu": len(isi["menunggu"]), "restock_mendesak": isi["restock"],
             "usulan_dipilih_hari_ini": [p["ringkasan"] for p in isi["dipilih"]],
             "jenis_ditahan_karena_rekam_jejak_buruk": [LABEL_JENIS[d["jenis"]] for d in isi["ditahan"]],
             "hasil_baru_dinilai": isi["baru_dinilai"],
             "kreator_undangan_menjual": isi["undangan"]["menjual"]}
    teks = await llm.ringkas(_SISTEM, json.dumps(fakta, ensure_ascii=False, default=str), maks_token=600, batas_detik=40)
    return " ".join(teks.split())[:400] if teks else None


def teks(isi: dict) -> str | None:
    hari = datetime.fromisoformat(isi["tanggal"])
    listing = isi.get("listing") or {}
    ringkas_listing = hari.weekday() == 0 and listing.get("perlu")      # weekly reminder, not daily noise
    if not (isi["menunggu"] or isi["restock"] or isi["dipilih"] or isi["ditahan"] or isi["baru_dinilai"]
            or isi["undangan"]["menjual"] or listing.get("selesai") or ringkas_listing):
        return None
    tgl = hari.strftime("%d/%m")
    b = [f"Agenda hari ini {tgl}"]
    if isi.get("fokus"):
        b.append(isi["fokus"])
    if isi["menunggu"]:
        b.append(f"\nMenunggu persetujuan ({len(isi['menunggu'])}):")
        b += [f"- #{u['id']} {u['ringkasan'][:110]}" for u in isi["menunggu"][:5]]
    if isi["restock"]:
        b.append("\nRestock mendesak:")
        b += [f"- {r['produk'][:35]}: stok {r['stok']}, habis ±{r['hari_tersisa']:.0f} hari, pesan {r['pesan']} pcs"
              if r["hari_tersisa"] is not None else f"- {r['produk'][:35]}: stok {r['stok']}, pesan {r['pesan']} pcs"
              for r in isi["restock"]]
    if isi["baru_dinilai"]:
        from services.hasil_aksi import LABEL
        b.append("\nHasil yang baru bisa dinilai:")
        b += [f"- {a['nama']} {a['marketplace']}: penjualan {LABEL[a['verdict']]} ({a['sebelum']} -> {a['sesudah']} pcs)"
              for a in isi["baru_dinilai"]]
    if isi["undangan"]["menjual"]:
        b.append(f"\nKreator undangan yang sudah menjual: {', '.join(isi['undangan']['menjual'])}")
    if listing.get("selesai"):
        b.append("\nListing yang baru beres: " + ", ".join(f"{x['produk']} ({x['masalah']})" for x in listing["selesai"]))
    if ringkas_listing:
        rinci = ", ".join(f"{k} {n}" for k, n in sorted(listing["per_kode"].items(), key=lambda x: -x[1]))
        b.append(f"\nListing TikTok/Tokopedia perlu perbaikan: {listing['perlu']} produk ({rinci}). "
                 "Detail: Insight > Optimasi Listing")
    if isi["dipilih"]:
        dikirim = bool(isi["dibuat"])
        cara = (" (tombol di pesan berikut):" if isi.get("telegram") else " (setujui di dashboard: Peluang > Agenda):")
        b.append("\nUsulan pilihan hari ini" + (cara if dikirim else ":"))
        b += [f"- {p['ringkasan'][:160]} [rekam jejak {p['rekam']['berhasil']} berhasil/{p['rekam']['gagal']} gagal]"
              for p in isi["dipilih"]]
    if isi["ditahan"]:
        b.append("\nDitahan karena hasil sebelumnya buruk:")
        b += [f"- {LABEL_JENIS[d['jenis']]}: {d['gagal']} dari {d['berhasil'] + d['gagal']} aksi serupa gagal "
              f"({d['jumlah']} kandidat tidak diusulkan)" for d in isi["ditahan"]]
    return "\n".join(b)
