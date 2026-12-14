"""Undangan kreator Shopee lewat targeted campaign (app AMS) — padanan undangan TikTok.

Endpoint dan bentuk data (24 Nov 2026):
- baca terbukti: get_recommended_affiliate_list, get_targeted_campaign_list, get_targeted_campaign_settings
  (affiliate_list[].affiliate_id, item_list[].item_id/rate), get_targeted_campaign_addable_product_list
  (item_id, display_price, stock, sales).
- tulis: create_new_targeted_campaign ADA (probe body tidak sah -> "invalid campaign name", lalu
  "invalid period_start_time"). Bentuk item_list/affiliate_list diambil dari bentuk baca; dibuktikan di
  kiriman PERTAMA yang dikonfirmasi user, lalu dibaca ulang.

Komisi 10-15% (keputusan user 24 Nov), hanya untuk produk yang masih menyisakan margin setelah komisi;
sejak 13 Des = komisi terbuka produk + 1 poin (Shopee menolak tawaran yang tidak di atas komisi terbuka).
"""
from __future__ import annotations

import time
from datetime import date, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from services.kreator_undangan import KOMISI_MAKS_PCT, KOMISI_MIN_PCT, MIN_STOK_PRODUK, komisi_produk
from config import profil

PRODUK_PER_UNDANGAN = 5
MASA_HARI = 30
FEE_CADANGAN = 0.22
NAMA_AWALAN = f"{profil.NAMA_TOKO} undangan"
KUNCI_COBA, KUNCI_KABAR = "undangan_shopee:dicoba", "warta:undangan_shopee_gagal"
PESAN = (f"Halo kak! Kami {profil.NAMA_TOKO}, {profil.DESKRIPSI_TOKO}. Kami ingin mengajak kolaborasi affiliate "
         "dengan komisi khusus untuk produk pilihan kami. Terima kasih!")


def pilih_produk(produk: list[dict], hpp: dict[int, float], fee: float,
                 nyata: dict[int, float] | None = None, terbuka: dict[int, float] | None = None) -> list[dict]:
    """produk: addable list {item_id, item_name, display_price, stock, sales}. Komisi 10-15% hanya bila
    margin setelah fee + komisi masih >= 10%. Urut penjualan lalu stok.
    nyata: harga yang BENAR-BENAR dibayar (net_sales/qty pesanan Shopee 90 hari). Bila diberikan, produk
    tanpa pesanan tidak dinilai: harga etalase bisa jauh di atas harga jual (Yarrow 550 rb tak pernah laku).
    terbuka: open-campaign rate per item. Shopee only accepts a targeted rate ABOVE it (27 Nov–13 Dec 2026 every
    10% invite was refused while the open rate was 10%), so the offer is open + 1 point (owner, 13 Dec: 11%)."""
    terbuka = terbuka or {}
    hasil = []
    for p in produk:
        iid = int(p.get("item_id") or 0)
        etalase = float(p.get("display_price") or 0) or None
        harga = etalase if nyata is None else nyata.get(iid)
        stok = int(p.get("stock") or 0)
        buka = terbuka.get(iid)
        k = komisi_produk(harga, hpp.get(iid), fee, buka + 1 if buka is not None else None)
        if k is not None and buka is not None and k <= buka:
            k = None   # open rate already at the cap: no targeted rate Shopee would accept
        hasil.append({"item_id": iid, "nama": p.get("item_name"), "harga": harga, "harga_etalase": etalase, "stok": stok,
                      "terjual": int(p.get("sales") or 0), "hpp": hpp.get(iid), "komisi_pct": k,
                      "layak": bool(k is not None and stok >= MIN_STOK_PRODUK and KOMISI_MIN_PCT <= k <= KOMISI_MAKS_PCT)})
    hasil.sort(key=lambda x: (not x["layak"], -x["terjual"], -x["stok"]))
    return hasil


def isi_campaign(kreator_ids: list[int], produk: list[dict], sekarang: int) -> dict | None:
    layak = [p for p in produk if p["layak"]][:PRODUK_PER_UNDANGAN]
    if not kreator_ids or not layak:
        return None
    return {
        "campaign_name": f"{NAMA_AWALAN} {date.fromtimestamp(sekarang).isoformat()}",
        "period_start_time": sekarang + 600,
        "period_end_time": sekarang + MASA_HARI * 86400,
        "is_set_budget": False,
        "seller_message": PESAN,
        "item_list": [{"item_id": p["item_id"], "rate": int(p["komisi_pct"])} for p in layak],
        "affiliate_list": [{"affiliate_id": int(a)} for a in kreator_ids],
    }


async def _fee_shopee(db: AsyncSession) -> float:
    r = (await db.execute(text("""
        select sum(greatest(-total_fees,0) - greatest(-affiliate_commission,0)) fee, sum(net_sales) ns, count(*) n
        from clean_sales where marketplace='shopee' and settlement_status='lunas' and not is_fake_order
          and net_sales > 0 and coalesce(paid_time, created_at) >= now() - interval '90 days'"""))).one()
    return float(r.fee) / float(r.ns) if r.ns and r.n >= 10 else FEE_CADANGAN


async def _hpp_item(db: AsyncSession, item_ids: list[int]) -> dict[int, float]:
    from services.hpp_lookup import get_hpp_bulk
    if not item_ids:
        return {}
    rows = (await db.execute(text(
        "select shopee_item_id, seller_sku from shopee_stock_snapshot where shopee_item_id = any(:ids) "
        "and seller_sku is not null"), {"ids": item_ids})).all()
    hari = date.today()
    peta = await get_hpp_bulk(db, [(r.seller_sku, hari) for r in rows], marketplace="shopee")
    hasil: dict[int, float] = {}
    for r in rows:
        h = peta.get((r.seller_sku, hari))
        if h:
            hasil[int(r.shopee_item_id)] = max(hasil.get(int(r.shopee_item_id), 0.0), float(h))
    return hasil


async def _harga_nyata(db: AsyncSession, item_ids: list[int]) -> dict[int, float]:
    if not item_ids:
        return {}
    rows = (await db.execute(text("""
        select s.shopee_item_id iid, sum(c.net_sales) / nullif(sum(c.quantity), 0) harga
        from clean_sales c
        join (select distinct shopee_item_id, seller_sku from shopee_stock_snapshot
              where shopee_item_id = any(:ids) and seller_sku is not null) s on s.seller_sku = c.seller_sku
        where c.marketplace = 'shopee' and not c.is_fake_order and c.net_sales > 0
          and c.settlement_status <> 'dibatalkan'
          and coalesce(c.paid_time, c.created_at) >= now() - interval '90 days'
        group by s.shopee_item_id"""), {"ids": item_ids})).all()
    return {int(r.iid): float(r.harga) for r in rows if r.harga}


async def _klien(db: AsyncSession):
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids
    ids = await get_connected_shop_ids(db)
    if not ids:
        raise RuntimeError("Shopee belum terhubung.")
    return await ShopeeClient.from_db(db, ids[0], app="ams")


async def _komisi_terbuka(client) -> dict[int, float]:
    """Open-campaign commission per item (percent). The list pages by cursor; page_no is ignored (13 Dec 2026)."""
    hasil, cursor = {}, None
    for _ in range(10):
        d = ((await client._get("/api/v2/ams/get_open_campaign_added_product",
                                {"page_size": 50, **({"cursor": cursor} if cursor else {})})) or {}).get("response") or {}
        for i in d.get("item_list") or []:
            if i.get("item_id") and i.get("commission_rate") is not None:
                hasil[int(i["item_id"])] = float(i["commission_rate"])
        cursor = d.get("cursor")
        if not d.get("has_more") or not cursor:
            break
    return hasil


async def _sudah_diundang(client) -> tuple[set[int], list[dict]]:
    """Affiliate yang sudah ada di targeted campaign mana pun (sumber kebenaran = Shopee, bukan tabel lokal)."""
    ada, daftar = set(), []
    d = await client._get("/api/v2/ams/get_targeted_campaign_list", {"page_no": 1, "page_size": 50})
    for c in ((d or {}).get("response") or {}).get("campaign_list") or []:
        daftar.append(c)
        if c.get("campaign_status") not in ("Ongoing", "Upcoming"):
            continue
        s = await client._get("/api/v2/ams/get_targeted_campaign_settings", {"campaign_id": c["campaign_id"]})
        for a in ((s or {}).get("response") or {}).get("affiliate_list") or []:
            ada.add(int(a.get("affiliate_id") or 0))
    return ada, daftar


async def rencana(db: AsyncSession, maks_kreator: int = 5) -> dict:
    from services.shopee_affiliate import rapikan_kreator
    fee = await _fee_shopee(db)
    client = await _klien(db)
    async with client:
        sudah, campaign = await _sudah_diundang(client)
        d = await client._get("/api/v2/ams/get_recommended_affiliate_list", {"page_no": 1, "page_size": 50})
        kreator = [rapikan_kreator(a) for a in ((d or {}).get("response") or {}).get("affiliate_list") or []]
        p = await client._get("/api/v2/ams/get_targeted_campaign_addable_product_list",
                              {"page_no": 1, "page_size": 100})
        mentah = ((p or {}).get("response") or {}).get("item_list") or []
        terbuka = await _komisi_terbuka(client)
    ids = [int(x.get("item_id") or 0) for x in mentah]
    produk = pilih_produk(mentah, await _hpp_item(db, ids), fee, await _harga_nyata(db, ids), terbuka)
    baru = [k for k in kreator if k.get("id") and int(k["id"]) not in sudah]
    return {"fee_shopee_pct": round(fee * 100, 1), "kreator": baru[:maks_kreator],
            "kreator_dilewati_sudah_diundang": len(kreator) - len(baru),
            "produk": produk[:30], "produk_layak": sum(1 for x in produk if x["layak"]),
            "campaign_ada": len(campaign)}


def saring(r: dict, kreator_ids: list[int], item_ids: list[int]) -> tuple[list[int], list[dict], list[str]]:
    """Cocokkan pilihan user (yang dia lihat di layar) dengan rencana segar. Rekomendasi Shopee berganti
    urutan tiap dibaca, jadi kirim TIDAK boleh mengambil 'kreator teratas' saat tombol ditekan."""
    kreator_ada = {int(k["id"]) for k in r["kreator"]}
    produk_ada = {int(p["item_id"]): p for p in r["produk"] if p["layak"]}
    berubah = [f"kreator {k} sudah diundang / tidak lagi direkomendasikan" for k in kreator_ids if k not in kreator_ada]
    berubah += [f"produk {i} tidak lagi layak" for i in item_ids if i not in produk_ada]
    return list(kreator_ids), [produk_ada[i] for i in item_ids if i in produk_ada], berubah


async def kirim(db: AsyncSession, kreator_ids: list[int], item_ids: list[int], user=None, ip=None) -> dict:
    """MENULIS KE SHOPEE — satu targeted campaign berisi kreator & produk PILIHAN user, lalu dibaca ulang."""
    from services.audit_service import log_action
    r = await rencana(db, 50)
    kreator, produk, berubah = saring(r, kreator_ids, item_ids)
    if berubah:
        return {"status": "berubah", "pesan": "; ".join(berubah) + ". Muat ulang rencana.", "rencana": r}
    body = isi_campaign(kreator, produk, int(time.time()))
    if body is None:
        return {"status": "tidak_ada", "pesan": "Tidak ada kreator baru atau produk layak.", "rencana": r}
    client = await _klien(db)
    galat, hasil, terbaca = None, None, None
    async with client:
        try:
            hasil = await client._post("/api/v2/ams/create_new_targeted_campaign", body)
            cid = ((hasil or {}).get("response") or {}).get("campaign_id")
            if cid:
                s = await client._get("/api/v2/ams/get_targeted_campaign_settings", {"campaign_id": cid})
                terbaca = (s or {}).get("response")
        except Exception as e:  # noqa: BLE001
            galat = str(e)[:400]
    cocok = None
    if terbaca:
        cocok = (sorted(int(a["affiliate_id"]) for a in terbaca.get("affiliate_list") or [])
                 == sorted(a["affiliate_id"] for a in body["affiliate_list"])
                 and {int(i["item_id"]): int(i["rate"]) for i in terbaca.get("item_list") or []}
                 == {i["item_id"]: i["rate"] for i in body["item_list"]})
    await log_action(db, user=user, action="SHOPEE_UNDANG_KREATOR" if not galat else "SHOPEE_UNDANG_KREATOR_GAGAL",
                     resource_type="shopee_targeted_campaign",
                     resource_id=str(((hasil or {}).get("response") or {}).get("campaign_id") or "-"),
                     detail={"body": body, "galat": galat, "cocok_dibaca_ulang": cocok,
                             # Names for Hasil aksi: AMS performance has no row for affiliates without sales.
                             "kreator_nama": {str(k["id"]): k.get("username") or k.get("nama")
                                              for k in r["kreator"] if int(k["id"]) in set(kreator)},
                             "balasan": str(hasil)[:500] if hasil else None}, ip_address=ip)
    await db.commit()
    return {"status": "ok" if not galat else "gagal", "galat": galat, "dikirim": body,
            "terbaca_ulang": terbaca, "cocok": cocok}


async def kirim_harian(db: AsyncSession) -> dict:
    """Satu kampanye targeted per hari: kreator rekomendasi teratas yang belum diundang + produk layak.
    "Sudah hari ini" dibaca dari Shopee (nama kampanye bertanggal), jadi kiriman manual dari halaman ikut
    dihitung dan restart penjadwal saat deploy tidak membuat kiriman ganda. One attempt per WIB day: a
    rejected send was retried every 3 hours, 95 times from 27 Nov to 13 Dec 2026, with the same error."""
    from config.settings import settings
    from services.jadwal_harian import sudah_hari_ini, tandai
    from services.teks_id import WIB
    hari = datetime.now(WIB).date()
    if await sudah_hari_ini(db, KUNCI_COBA, hari):
        return {"status": "sudah_dicoba"}
    nama_hari_ini = f"{NAMA_AWALAN} {date.fromtimestamp(int(time.time())).isoformat()}"
    client = await _klien(db)
    async with client:
        _, kampanye = await _sudah_diundang(client)
    if any(c.get("campaign_name") == nama_hari_ini for c in kampanye):
        return {"status": "sudah_hari_ini"}
    r = await rencana(db, settings.SHOPEE_UNDANGAN_PER_HARI)
    kreator = [int(k["id"]) for k in r["kreator"]][: settings.SHOPEE_UNDANGAN_PER_HARI]
    produk = [int(p["item_id"]) for p in r["produk"] if p["layak"]][:PRODUK_PER_UNDANGAN]
    if not kreator or not produk:
        return {"status": "tidak_ada", "kreator": len(kreator), "produk": len(produk)}
    hasil = {**await kirim(db, kreator, produk), "kreator": kreator, "produk": produk}
    await tandai(db, KUNCI_COBA, hari)
    return hasil


def teks_gagal(hasil: dict) -> str:
    """Owner alert for a rejected daily send; Shopee's reason in plain words where we know it."""
    galat = str(hasil.get("galat") or "")
    tawar = sorted({int(i["rate"]) for i in (hasil.get("dikirim") or {}).get("item_list") or []})
    if "minimum commission rate" in galat:
        sebab = (f"Shopee menolak komisi yang ditawarkan ({', '.join(f'{r}%' for r in tawar) or 'saat ini'}) karena "
                 "tidak lebih tinggi dari komisi terbuka produknya. Undangan khusus harus menawarkan komisi di atas "
                 "komisi terbuka.")
    else:
        sebab = f"Balasan Shopee: {galat.split('— ')[-1].strip()[:200] or 'tidak terbaca'}."
    return ("Undangan kreator Shopee otomatis tidak terkirim hari ini. " + sebab + "\n\n"
            "Selama ini belum dibetulkan, tidak ada kreator baru yang diundang di Shopee. Pengingat berikutnya "
            "paling cepat minggu depan.")


async def kabari_gagal(db: AsyncSession, hasil: dict) -> None:
    """Email + push at most once per WIB week (the Telegram line nobody reads hid 95 failures)."""
    from datetime import timedelta
    from services.jadwal_harian import sudah_hari_ini, tandai
    from services.teks_id import WIB
    from services.warta import peringatan
    hari = datetime.now(WIB).date()
    senin = hari - timedelta(days=hari.weekday())
    if not await sudah_hari_ini(db, KUNCI_KABAR, senin) and await peringatan(
            "Undangan kreator Shopee gagal", teks_gagal(hasil), url="/affiliate"):
        await tandai(db, KUNCI_KABAR, senin)
