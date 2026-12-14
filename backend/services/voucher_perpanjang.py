"""Vouchers about to end: tell the owner once, and renew one as an exact copy that starts when the old one ends.

14 Dec 2026: five vouchers on Shopee and Lazada were two days from ending and nobody had noticed; the owner only
guessed. Renewing them by hand showed what a copy needs per store: Shopee's own code prefix, Lazada refusing a
Flexi Combo that overlaps the running one, Lazada's list lagging the create call, TikTok's coupon rules for the
Indonesian template. A renewal copies the old voucher's settings, changes only the period, name and code, and
starts one minute after the old one ends (no gap, no overlap). Writing still needs the owner's confirmation.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from services.teks_id import mp as nama_mp
from services.teks_id import tanggal

logger = get_logger(__name__)

HARI_PERINGATAN = 2
DURASI_MAKS_HARI = 90
_BACA_ULANG_JEDA_S = (0, 2, 4)
URL = "/harga?tab=voucher"


class TidakBisaDiperpanjang(ValueError):
    pass


def rupiah(n: float | int) -> str:
    return f"Rp{int(n):,}".replace(",", ".")


def kode_berikut(lama: str | None) -> str:
    """Shopee shows codes with the shop's four-letter prefix ("TKCOPREM3") but takes only the rest (max 5)."""
    inti = re.sub(r"[^A-Za-z0-9]", "", (lama or "")[4:]).upper()
    m = re.match(r"^([A-Z]*)(\d*)", inti)
    huruf, angka = (m.group(1) or "V"), int(m.group(2) or 1) + 1
    return huruf[: max(1, 5 - len(str(angka)))] + str(angka)


def nama_berikut(lama: str, mulai: datetime) -> str:
    """'Voucher Toko Des 2026' -> 'Voucher Toko Jan 2027'; '... 14 Des 2026' -> '... 13 Jan 2027'; other dated or
    undated names get the start date. Never returns the old name (Lazada reads a copy back by its name)."""
    from services.teks_id import _BULAN
    wib = mulai.astimezone(timezone(timedelta(hours=7)))
    tgl, bulan = tanggal(mulai), f"{_BULAN[wib.month - 1]} {wib.year}"
    nama_bulan = "|".join(_BULAN)
    s = (lama or "Voucher").strip()
    tanpa_tgl = re.sub(rf"\s+\d{{1,2}} (?:{nama_bulan}) \d{{4}}$", "", s)
    if tanpa_tgl != s:
        return f"{tanpa_tgl} {tgl}"
    m = re.search(rf"\s+(?:{nama_bulan})\s+\d{{4}}$", s)
    if m:
        dasar = s[:m.start()]
        return f"{dasar} {bulan}" if f"{dasar} {bulan}" != s else f"{dasar} {tgl}"
    s = re.sub(r"\s+\d{1,2}/\d{1,2}/\d{4}.*$", "", s).strip()
    return f"{s} {tgl}"


def jadwal(akhir_lama: datetime, lama_hari: float, sekarang: datetime) -> tuple[datetime, datetime]:
    mulai = max(akhir_lama + timedelta(minutes=1), sekarang + timedelta(minutes=30))
    hari = min(max(1.0, lama_hari), DURASI_MAKS_HARI)
    return mulai, mulai + timedelta(days=hari)


# ── Reminder ────────────────────────────────────────────────────────────────

def pengganti(r, rows) -> object | None:
    """A later active voucher of the same kind in the same store = `r` was already renewed or replaced."""
    from services.voucher_rekomendasi import alat_voucher
    alat = alat_voucher(r.marketplace, r.nama)
    return next((x for x in rows if x.id != r.id and x.marketplace == r.marketplace
                 and alat_voucher(x.marketplace, x.nama) == alat
                 and x.berakhir_at > r.berakhir_at + timedelta(days=1)), None)


async def berakhir_segera(db: AsyncSession, sekarang: datetime | None = None) -> list[dict]:
    """Store vouchers ending within HARI_PERINGATAN days that have no later voucher of the same kind yet."""
    sekarang = sekarang or datetime.now(timezone.utc)
    rows = (await db.execute(text("""
        select id, nama, marketplace, external_id, mulai_at, berakhir_at from promotions
        where tipe = 'voucher' and is_active and source in ('tiktok', 'shopee', 'lazada')
          and berakhir_at > :sekarang - interval '1 day'
    """), {"sekarang": sekarang})).all()
    hasil = []
    for r in rows:
        if not (sekarang < r.berakhir_at <= sekarang + timedelta(days=HARI_PERINGATAN)):
            continue
        if "_smar" in (r.nama or "").lower():          # TikTok Smart Growth: the platform renews its own
            continue
        if not pengganti(r, rows):
            hasil.append({"id": r.id, "nama": r.nama, "marketplace": r.marketplace, "berakhir_at": r.berakhir_at})
    return sorted(hasil, key=lambda x: x["berakhir_at"])


def teks_pengingat(baris: list[dict]) -> str:
    isi = [f"{len(baris)} voucher berakhir dalam {HARI_PERINGATAN} hari dan belum ada penggantinya:"]
    isi += [f"- {nama_mp(b['marketplace'])}: {b['nama']}, berakhir {tanggal(b['berakhir_at'], jam=True)}" for b in baris]
    isi += ["", "Perpanjang dari menu Harga, Rekomendasi Voucher: tombol Perpanjang di daftar voucher aktif. "
                "Voucher baru mulai tepat saat yang lama berakhir."]
    return "\n".join(isi)


async def kabari(db: AsyncSession) -> list[int]:
    from services.warta import peringatan
    baris = await berakhir_segera(db)
    if not baris:
        return []
    kunci = {b["id"]: f"warta:voucher_berakhir:{b['id']}" for b in baris}
    sudah = set((await db.execute(
        text("select kunci from push_state where kunci in :k").bindparams(bindparam("k", expanding=True)),
        {"k": list(kunci.values())})).scalars())
    baru = [b for b in baris if kunci[b["id"]] not in sudah]
    if not baru or not await peringatan("Voucher hampir berakhir", teks_pengingat(baru), url=URL):
        return []
    hari = datetime.now(timezone.utc).date().isoformat()
    for b in baru:
        await db.execute(text(
            "INSERT INTO push_state (kunci, nilai, diubah_at) VALUES (:k, :v, now()) ON CONFLICT (kunci) DO NOTHING"),
            {"k": kunci[b["id"]], "v": hari})
    await db.commit()
    return [b["id"] for b in baru]


# ── Copy builders (pure) ────────────────────────────────────────────────────

def salin_shopee(lama: dict, sekarang: datetime) -> tuple[dict, dict]:
    akhir = datetime.fromtimestamp(int(lama["end_time"]), timezone.utc)
    hari = (int(lama["end_time"]) - int(lama["start_time"])) / 86400
    mulai, selesai = jadwal(akhir, hari, sekarang)
    payload = {k: lama[k] for k in ("voucher_name", "voucher_type", "reward_type", "usage_quantity",
                                    "min_basket_price", "display_channel_list") if lama.get(k) is not None}
    payload.update({"voucher_code": kode_berikut(lama.get("voucher_code")),
                    "start_time": int(mulai.timestamp()), "end_time": int(selesai.timestamp())})
    if lama.get("reward_type") == 2:
        payload.update({"percentage": lama.get("percentage"), "max_price": lama.get("max_price") or 0})
        potongan = f"{lama.get('percentage')}%" + (f", maks {rupiah(lama['max_price'])}" if lama.get("max_price") else "")
    else:
        payload["discount_amount"] = lama.get("discount_amount")
        potongan = rupiah(lama.get("discount_amount") or 0)
    if lama.get("voucher_type") == 2:
        payload["item_id_list"] = [int(i) for i in lama.get("item_id_list") or []]
    ringkas = {"nama": payload.get("voucher_name"), "kode": payload["voucher_code"], "potongan": potongan,
               "min_belanja": lama.get("min_basket_price"), "kuota": lama.get("usage_quantity"),
               "produk": len(payload.get("item_id_list") or []) or None, "mulai": mulai, "selesai": selesai}
    return payload, ringkas


def salin_lazada_voucher(lama: dict, sekarang: datetime) -> tuple[dict, dict]:
    if lama.get("voucher_discount_type") != "MONEY_VALUE_OFF" or lama.get("apply") != "ENTIRE_SHOP":
        raise TidakBisaDiperpanjang("Hanya voucher potongan Rupiah untuk seluruh toko yang bisa disalin; perpanjang di Seller Center.")
    if lama.get("display_area") not in ("REGULAR_CHANNEL", "STORE_FOLLOWER"):
        raise TidakBisaDiperpanjang("Voucher jenis ini hanya bisa dibuat di Seller Center Lazada.")
    akhir = datetime.fromtimestamp(int(lama["period_end_time"]) / 1000, timezone.utc)
    hari = (int(lama["period_end_time"]) - int(lama["period_start_time"])) / 86_400_000
    mulai, selesai = jadwal(akhir, hari, sekarang)
    ms = str(int(mulai.timestamp() * 1000))
    params = {
        "voucher_type": "COLLECTIBLE_VOUCHER", "display_area": lama["display_area"],
        "voucher_name": nama_berikut(lama.get("voucher_name") or "Voucher", mulai), "apply": "ENTIRE_SHOP",
        "voucher_discount_type": "MONEY_VALUE_OFF",
        "offering_money_value_off": str(lama["offering_money_value_off"]),
        "criteria_over_money": str(lama["criteria_over_money"]),
        "issued": str(lama["issued"]), "limit": str(lama.get("limit") or 1),
        "collect_start": ms, "period_start_time": ms, "period_end_time": str(int(selesai.timestamp() * 1000)),
    }
    ringkas = {"nama": params["voucher_name"], "potongan": rupiah(float(lama["offering_money_value_off"])),
               "min_belanja": float(lama["criteria_over_money"]), "kuota": int(lama["issued"]),
               "per_pembeli": int(lama.get("limit") or 1), "mulai": mulai, "selesai": selesai}
    return params, ringkas


def salin_lazada_flexi(lama: dict, sekarang: datetime) -> tuple[dict, dict]:
    import json
    if lama.get("criteria_type") != "QUANTITY" or lama.get("discount_type") != "discount":
        raise TidakBisaDiperpanjang("Hanya Flexi Combo berbasis jumlah barang dengan diskon persen yang bisa disalin.")
    akhir = datetime.fromtimestamp(int(lama["end_time"]) / 1000, timezone.utc)
    hari = (int(lama["end_time"]) - int(lama["start_time"])) / 86_400_000
    mulai, selesai = jadwal(akhir, hari, sekarang)
    jumlah = [str(x) for x in lama.get("criteria_value") or []]
    persen = [str(x) for x in lama.get("discount_value") or []]
    params = {
        "name": nama_berikut(lama.get("name") or "Flexi Combo", mulai), "apply": "ENTIRE_STORE",
        "criteria_type": "QUANTITY", "criteria_value": json.dumps(jumlah), "discount_type": "discount",
        "discount_value": json.dumps(persen), "order_numbers": str(lama.get("order_numbers") or 10),
        "stackable": "true" if lama.get("stackable") else "false",
        "start_time": str(int(mulai.timestamp() * 1000)), "end_time": str(int(selesai.timestamp() * 1000)),
    }
    ringkas = {"nama": params["name"], "potongan": ", ".join(f"beli {q} diskon {p}%" for q, p in zip(jumlah, persen)),
               "kuota": int(params["order_numbers"]), "mulai": mulai, "selesai": selesai}
    return params, ringkas


def salin_tiktok(lama: dict, sekarang: datetime) -> tuple[dict, dict]:
    from services.tiktok_voucher_tulis import KUOTA
    if lama.get("display_type") != "REGULAR":
        raise TidakBisaDiperpanjang("Voucher LIVE, kode promo, chat, ulasan, dan kreator diperpanjang di Seller Center TikTok.")
    if "_smar" in (lama.get("title") or "").lower():
        raise TidakBisaDiperpanjang("Voucher Smart Growth diatur TikTok.")
    klaim = lama.get("claim_duration") or {}
    akhir = datetime.fromtimestamp(int(klaim["end_time"]), timezone.utc)
    hari = (int(klaim["end_time"]) - int(klaim["start_time"])) / 86400
    mulai, selesai = jadwal(akhir, hari, sekarang)
    m, s = int(mulai.timestamp()), int(selesai.timestamp())

    def idr(nilai: dict | None) -> dict | None:
        return {"amount": str(nilai["amount"]), "currency": "IDR"} if nilai and nilai.get("amount") else None

    d = lama.get("discount") or {}
    if d.get("type") == "AMOUNT_OFF":
        diskon = {"type": "AMOUNT_OFF", "reduction_amount": idr(d.get("reduction_amount"))}
        potongan = rupiah(float(d["reduction_amount"]["amount"]))
    else:
        diskon = {"type": "PERCENT_OFF", "percentage": str(d.get("percentage"))}
        if idr(d.get("max_discount")):
            diskon["max_discount"] = idr(d.get("max_discount"))
        potongan = f"{d.get('percentage')}%" + (f", maks {rupiah(float(d['max_discount']['amount']))}" if d.get("max_discount") else "")
    t = lama.get("threshold") or {}
    ambang = ({"type": "MIN_SPEND", "min_spend": idr(t.get("min_spend"))} if t.get("type") == "MIN_SPEND"
              else {"type": "NONE"})
    batas = lama.get("usage_limits") or {}
    segmen = lama.get("target_buyer_segment") or "ALL"
    kuota = {KUOTA: int(batas.get(KUOTA) or batas.get("total_claim_limit") or batas.get("redemption_limit") or 0),
             "single_buyer_claim_limit": 1 if segmen == "NEW" else int(batas.get("single_buyer_claim_limit") or 1)}
    if not kuota[KUOTA]:
        raise TidakBisaDiperpanjang("Voucher lama tidak punya kuota; buat yang baru dari Rekomendasi Voucher.")
    r = lama.get("redemption_duration") or {}
    pakai = ({"type": "RELATIVE", "relative_time": int(r["relative_time"])} if r.get("type") == "RELATIVE"
             else {"type": "ABSOLUTE", "start_time": m, "end_time": s})
    body = {
        "title": nama_berikut(lama.get("title") or "Voucher", mulai)[:50], "display_type": "REGULAR",
        "target_buyer_segment": segmen, "product_scope": lama.get("product_scope") or "FULL_SHOP",
        "discount": diskon, "threshold": ambang,
        "claim_duration": {"start_time": m, "end_time": s}, "redemption_duration": pakai, "usage_limits": kuota,
    }
    if body["product_scope"] == "SPECIFIC_PRODUCTS":
        body["product_ids"] = [str(i) for i in lama.get("product_ids") or []]
        if not body["product_ids"]:
            raise TidakBisaDiperpanjang("Daftar produk voucher lama tidak terbaca.")
    ringkas = {"nama": body["title"], "potongan": potongan,
               "min_belanja": float(t["min_spend"]["amount"]) if t.get("min_spend") else None,
               "kuota": kuota[KUOTA], "per_pembeli": kuota["single_buyer_claim_limit"],
               "produk": len(body.get("product_ids") or []) or None, "mulai": mulai, "selesai": selesai}
    return body, ringkas


# ── Read the old voucher, write the copy ────────────────────────────────────

async def _promo(db: AsyncSession, promotion_id: int):
    r = (await db.execute(text(
        "select id, nama, marketplace, external_id, berakhir_at from promotions where id = :i and tipe = 'voucher'"),
        {"i": promotion_id})).one_or_none()
    if not r or r.marketplace not in ("tiktok", "shopee", "lazada") or not r.external_id:
        raise TidakBisaDiperpanjang("Voucher ini bukan hasil sinkron toko; perpanjang di Seller Center.")
    return r


async def _toko(db: AsyncSession, marketplace: str) -> str:
    modul = {"tiktok": "services.tiktok_sync", "shopee": "services.shopee_sync", "lazada": "services.lazada_sync"}[marketplace]
    shops = await __import__(modul, fromlist=["get_connected_shop_ids"]).get_connected_shop_ids(db)
    if not shops:
        raise TidakBisaDiperpanjang(f"Toko {nama_mp(marketplace)} tidak terhubung.")
    return shops[0]


async def _cari_lazada(client, jenis: str, id_lama: str) -> dict | None:
    if jenis == "flexi":
        async for f in client.iter_flexicombo():
            if str(f.get("id")) == id_lama:
                return f
        return None
    for status in ("ONGOING", "NOT_START"):
        async for v in client.iter_vouchers("COLLECTIBLE_VOUCHER", status):
            if str(v.get("id")) == id_lama:
                return v
    return None


async def pratinjau(db: AsyncSession, promotion_id: int, sekarang: datetime | None = None) -> dict:
    """Read the old voucher from the store and build the copy. Returns what to show plus what to sign."""
    sekarang = sekarang or datetime.now(timezone.utc)
    p = await _promo(db, promotion_id)
    lain = (await db.execute(text(
        "select id, nama, marketplace, berakhir_at from promotions where tipe = 'voucher' and is_active "
        "and marketplace = :m and berakhir_at > :b"), {"m": p.marketplace, "b": p.berakhir_at})).all()
    sudah = pengganti(p, lain)
    if sudah:
        raise TidakBisaDiperpanjang(f"Sudah ada penggantinya: {sudah.nama}, berlaku sampai {tanggal(sudah.berakhir_at)}.")
    shop = await _toko(db, p.marketplace)
    ext = p.external_id
    if p.marketplace == "shopee":
        from services.shopee_client import ShopeeClient
        client = await ShopeeClient.from_db(db, shop)
        async with client:
            lama = await client.get_voucher(int(ext.removeprefix("voucher-")))
        if not lama:
            raise TidakBisaDiperpanjang("Voucher lama tidak ditemukan di Shopee.")
        jenis, (payload, ringkas) = "shopee", salin_shopee(lama, sekarang)
    elif p.marketplace == "lazada":
        from services.lazada_client import LazadaClient
        jenis = "flexi" if ext.startswith("flexi-") else "voucher"
        client = await LazadaClient.from_db(db, shop)
        async with client:
            lama = await _cari_lazada(client, jenis, ext.split("-", 1)[1])
        if not lama:
            raise TidakBisaDiperpanjang("Voucher lama tidak ditemukan di Lazada (sudah berakhir?).")
        payload, ringkas = (salin_lazada_flexi if jenis == "flexi" else salin_lazada_voucher)(lama, sekarang)
        jenis = f"lazada_{jenis}"
    else:
        from services.tiktok_client import TikTokClient
        client = await TikTokClient.from_db(db, shop)
        await db.commit()
        async with client:
            lama = await client.get_coupon(ext)
        jenis, (payload, ringkas) = "tiktok", salin_tiktok(lama, sekarang)
    return {"promotion_id": p.id, "marketplace": p.marketplace, "shop_id": shop, "jenis": jenis,
            "nama_lama": p.nama, "berakhir_lama": p.berakhir_at.isoformat(),
            "baru": {**ringkas, "mulai": ringkas["mulai"].isoformat(), "selesai": ringkas["selesai"].isoformat()},
            "payload": payload}


async def jalankan(db: AsyncSession, jenis: str, shop: str, payload: dict) -> dict:
    """Create the copy and read it back. Raises on a refused create; returns status 'periksa' when the copy
    could not be read back (it may exist: check before trying again)."""
    if jenis == "shopee":
        from services.shopee_client import ShopeeClient
        client = await ShopeeClient.from_db(db, shop)
        async with client:
            vid = await client.add_voucher(payload)
            baca = await client.get_voucher(vid)
        cocok = bool(baca) and all(baca.get(k) == v for k, v in payload.items()
                                   if k not in ("voucher_code", "item_id_list", "display_channel_list"))
        return {"status": "ok" if cocok else "periksa", "id": str(vid), "terbaca": {
            k: baca.get(k) for k in ("voucher_name", "voucher_code", "start_time", "end_time", "usage_quantity")}}
    if jenis.startswith("lazada_"):
        from services.lazada_client import LazadaClient
        flexi = jenis == "lazada_flexi"
        nama = payload["name" if flexi else "voucher_name"]
        client = await LazadaClient.from_db(db, shop)
        terbaca = None
        async with client:
            await client._request("/promotion/flexicombo/create" if flexi else "/promotion/voucher/create",
                                  payload, method="POST")
            for jeda in _BACA_ULANG_JEDA_S:
                await asyncio.sleep(jeda)
                it = client.iter_flexicombo() if flexi else client.iter_vouchers("COLLECTIBLE_VOUCHER", "NOT_START")
                async for x in it:
                    if (x.get("name") if flexi else x.get("voucher_name")) == nama:
                        terbaca = x
                        break
                if terbaca:
                    break
        return {"status": "ok" if terbaca else "periksa", "id": str((terbaca or {}).get("id") or ""),
                "terbaca": terbaca}
    from services.tiktok_client import TikTokClient
    from services.tiktok_voucher_tulis import buat
    client = await TikTokClient.from_db(db, shop)
    await db.commit()
    async with client:
        hasil = await buat(client, payload)
    return {"status": "ok", "id": hasil["coupon_id"], "terbaca": hasil["baca_ulang"]}
