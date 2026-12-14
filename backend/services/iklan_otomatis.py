"""Pengatur iklan produk Shopee harian: nilai → rencana → (bila saklar menyala) jeda.

Bawaan SIMULASI (`IKLAN_OTOMATIS_AKTIF=false`): rencana hanya dilaporkan ke
Telegram. Saat menyala, yang dieksekusi otomatis HANYA menjeda kampanye rugi /
stok habis / lewat budget — tindakan yang menghentikan pengeluaran. Menyalakan
kampanye baru tetap saran: membuat iklan membelanjakan uang, dan endpoint
pembuatnya belum pernah dibuktikan ke toko.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings
from services.merek import nama_model

logger = get_logger(__name__)


def _polos(teks: str) -> str:
    return re.sub(r"[_*\[\]`]", " ", teks or "")[:40]


def pesan(shop_id: str, saldo: float | None, rencana: dict, dieksekusi: list[dict], aktif: bool) -> str | None:
    aksi = [a for a in rencana["aksi"] if a["aksi"] != "pertahankan"]
    if not aksi and not dieksekusi:
        return None
    baris = [f"Iklan Shopee {shop_id}, {'OTOMATIS' if aktif else 'SIMULASI (belum ada yang diubah)'}",
             f"Budget Rp{rencana['budget_harian']:,.0f}/hari, saldo iklan "
             f"{'tidak terbaca' if saldo is None else f'Rp{saldo:,.0f}'}"]
    if saldo is not None and saldo <= 0:
        baris.append("Saldo iklan Rp0: iklan tidak akan tayang sampai diisi.")
    for a in aksi[:12]:
        tanda = {"jeda": "JEDA", "nyalakan": "SARAN NYALAKAN"}[a["aksi"]]
        baris.append(f"- {tanda}: {_polos(a['nama'])}, {a['alasan']}")
    if dieksekusi:
        ok = sum(1 for d in dieksekusi if d["berhasil"])
        baris.append(f"Dijeda otomatis: {ok}/{len(dieksekusi)} kampanye.")
    return "\n".join(baris).replace(",", ".")


async def saldo_iklan(client) -> float | None:
    """Shopee ads balance (prepaid); None when it can't be read."""
    try:
        b = await client._get("/api/v2/ads/get_total_balance")
        return float((b.get("response") or {}).get("total_balance") or 0)
    except Exception as e:  # noqa: BLE001
        logger.warning("Saldo iklan Shopee tak terbaca: %s", str(e)[:120])
        return None


def _nama_pendek(nama: str | None) -> str:
    """"TOKO CONTOH Magnolia | Kemeja Brokat ..." -> "Magnolia"."""
    return nama_model(nama) or "tanpa nama"


def teks_saldo_habis(kampanye: list[dict]) -> str | None:
    """Owner alert when ads are meant to run (a campaign set to running) but the balance is empty.
    13 Dec 2026: Shopee ads showed nothing from 24 Nov while the only warning sat in Telegram."""
    jalan = [k for k in kampanye if k.get("berjalan")]
    if not jalan:
        return None   # every campaign paused: ads are off on purpose
    nama = sorted({_nama_pendek(k.get("nama")) for k in jalan})
    belanja = f"{sum(float(k.get('biaya') or 0) for k in kampanye):,.0f}".replace(",", ".")
    return (f"Saldo iklan Shopee Rp0, jadi iklan yang statusnya berjalan tidak tayang: {', '.join(nama[:8])}"
            f"{' dan lainnya' if len(nama) > 8 else ''}. Belanja iklan Shopee 7 hari terakhir Rp{belanja}.\n\n"
            "Kalau iklan Shopee memang mau jalan, isi saldo di Seller Center, menu Iklan Shopee. Kalau sengaja "
            "dihentikan, pesan ini bisa diabaikan; pengingat berikutnya paling cepat minggu depan.")


async def _jeda(client, campaign_id: int) -> dict:
    hari = datetime.now(timezone.utc).strftime("%Y%m%d")
    try:
        await client._post("/api/v2/ads/edit_manual_product_ads", {
            "reference_id": f"auto-{campaign_id}-{hari}", "campaign_id": campaign_id,
            "edit_action": "pause"})
        s = await client.get_ads_campaign_settings([campaign_id])
        daftar = (s.get("response") or {}).get("campaign_list") or [{}]
        status = ((daftar[0].get("common_info") or {}).get("campaign_status") or "").lower()
        return {"campaign_id": campaign_id, "berhasil": status == "paused", "status": status}
    except Exception as e:  # noqa: BLE001
        return {"campaign_id": campaign_id, "berhasil": False, "galat": str(e)[:200]}


async def _kabari_saldo_habis(db: AsyncSession, sid: str, kampanye: list[dict]) -> None:
    """Email + push at most once per WIB week (the daily run would otherwise repeat it every day)."""
    from datetime import timedelta
    from services.jadwal_harian import sudah_hari_ini, tandai
    from services.warta import peringatan
    teks = teks_saldo_habis(kampanye)
    if not teks:
        return
    hari = datetime.now(timezone(timedelta(hours=7))).date()
    senin, kunci = hari - timedelta(days=hari.weekday()), f"warta:iklan_saldo_shopee:{sid}"
    if not await sudah_hari_ini(db, kunci, senin) and await peringatan("Saldo iklan Shopee habis", teks, url="/iklan"):
        await tandai(db, kunci, senin)


async def jalankan(db: AsyncSession, kabari: bool = True) -> dict:
    from api.shopee_write import ads_rencana
    from services.audit_service import log_action
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids
    from services.telegram_notify import send_telegram_message

    aktif = bool(settings.IKLAN_OTOMATIS_AKTIF)
    hasil = {}
    for sid in await get_connected_shop_ids(db):
        r = await ads_rencana(shop_id=sid, days=7,
                              budget_harian=settings.IKLAN_BUDGET_HARIAN_SHOPEE, db=db)
        if r.get("status") != "ok":
            hasil[sid] = {"galat": str(r.get("error"))[:200]}
            continue
        dieksekusi = []
        client = await ShopeeClient.from_db(db, sid)
        async with client:
            saldo = await saldo_iklan(client)
            if aktif:
                for a in r["rencana"]["aksi"]:
                    if a["aksi"] == "jeda" and a.get("campaign_id"):
                        dieksekusi.append({**await _jeda(client, int(a["campaign_id"])),
                                           "alasan": a["alasan"], "nama": a.get("nama")})
        if dieksekusi:
            await log_action(db, user=None, action="SHOPEE_IKLAN_JEDA_OTOMATIS",
                             resource_type="shopee_iklan", resource_id=str(sid),
                             detail={"dieksekusi": dieksekusi})
            await db.commit()
        teks = pesan(sid, saldo, r["rencana"], dieksekusi, aktif)
        if kabari and teks:
            await send_telegram_message(teks, parse_mode="")
        if kabari and saldo is not None and saldo <= 0:
            await _kabari_saldo_habis(db, sid, r.get("kampanye") or [])
        if kabari and dieksekusi:
            from services.warta import peringatan
            ok = [d for d in dieksekusi if d.get("berhasil")]
            baris = "\n".join(f"• {_polos(d.get('nama') or str(d.get('campaign_id')))}: {d['alasan']}" for d in dieksekusi[:10])
            await peringatan("Iklan Shopee dijeda otomatis",
                             f"{len(ok)} dari {len(dieksekusi)} kampanye iklan Shopee dijeda otomatis karena rugi:\n{baris}"
                             "\n\nNyalakan lagi di Seller Center kalau ada yang ingin tetap jalan.", url="/iklan")
        diusulkan = []
        if kabari and not aktif:
            # Automation off: each pause becomes a one-tap proposal (Telegram when enabled, else dashboard).
            from api.telegram_webhook import kirim_usulan
            from services import aksi_iklan_shopee
            for u in await aksi_iklan_shopee.usulkan(db, sid, r["rencana"]):
                u["terkirim"] = await kirim_usulan(db, u["id"], u)
                diusulkan.append(u["id"])
        hasil[sid] = {"aktif": aktif, "saldo": saldo, "rencana": r["rencana"],
                      "dieksekusi": dieksekusi, "diusulkan": diusulkan}
    return hasil
