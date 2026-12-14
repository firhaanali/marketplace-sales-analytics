"""Create one TikTok voucher from a Rekomendasi Voucher setting (Promotion API 202611, POST /coupons).

WRITES TO THE STORE. Superadmin, one coupon per confirmation. TikTok published coupon writes in Nov 2026; until
then every voucher was typed by hand in Seller Center from the recommendation page. The first live create is also
the test of the Indonesian template, so every rejection is shown in full.

Guards:
- only REGULAR coupons for the three audiences the recommendation prices (new, repeat, all buyers);
- only products the recommendation marked safe (SPECIFIC_PRODUCTS), never the whole shop;
- whole-number percentage rounded down (TikTok takes no fractions), capped at the recommended Rupiah amount, or that
  fixed amount when the cap always binds at the minimum spend;
- the exact body is signed into the confirmation token, so what runs is what the preview showed;
- the title is fixed per setting and day and TikTok rejects a duplicate title, so a second click cannot create
  a second coupon; the idempotency key comes from the body, as TikTok asks for retries of an uncertain write.
"""
from __future__ import annotations

import json
import math
import uuid
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from services.teks_id import tanggal

PATH = "/promotion/202611/coupons"
SEGMEN = {"pelanggan_baru": "NEW", "pembeli_berulang": "REPEAT_CUSTOMERS", "voucher": "ALL"}
NAMA = {"NEW": "Pelanggan baru", "REPEAT_CUSTOMERS": "Pembeli berulang", "ALL": "Voucher toko"}
DURASI_HARI = 30                 # the recommendation's quota is per 30 days
MULAI_MENIT = 30                 # start ahead: TikTok rejects a start time already in the past
# Claim capacity. TikTok's SEA example uses redemption_limit, but the ID REGULAR template refused it on 14 Dec 2026:
# "InvalidParams :redemption_limit is not configurable for this market and template" (code 17029001).
KUOTA = "total_claim_limit"
# Codes where TikTok's answer leaves the outcome unknown: check Seller Center before trying again.
TIDAK_PASTI = ("36009003", "17029054")


def judul(segmen: str, potongan: str, tier_label: str, hari: datetime) -> str:
    tier = "" if tier_label == "Seluruh toko" else tier_label.split(" ")[0]
    return " ".join(x for x in (NAMA[segmen], potongan, tier, tanggal(hari)) if x)[:50]


def rupiah(n: int) -> str:
    return f"Rp{n:,}".replace(",", ".")


def potongan(persen: int, nominal: int, min_belanja: int) -> dict:
    """TikTok requires max_discount >= percentage x min_spend (17029112, 14 Dec 2026). When the recommended cap is
    below that, every qualifying basket gets exactly the cap, so a fixed amount is the same voucher."""
    if persen * min_belanja / 100 >= nominal:
        return {"type": "AMOUNT_OFF", "reduction_amount": {"amount": str(nominal), "currency": "IDR"}}
    return {"type": "PERCENT_OFF", "percentage": str(persen),
            "max_discount": {"amount": str(nominal), "currency": "IDR"}}


def maks_per_pakai(body: dict) -> int:
    d = body["discount"]
    return int((d.get("reduction_amount") or d.get("max_discount") or {}).get("amount") or 0)


def susun_body(kode: str, s: dict, product_ids: list[str], mulai: int) -> dict:
    """Pure: one recommendation setting -> Create Coupon body. Raises ValueError when it cannot be a coupon."""
    if kode not in SEGMEN:
        raise ValueError("Alat voucher ini belum bisa dibuat dari aplikasi")
    persen = int(math.floor(float(s.get("pct") or 0) + 1e-9))
    if persen < 1:
        raise ValueError("Potongan di bawah 1%, tidak ada yang bisa dibuat")
    nominal, min_belanja = int(s.get("nominal") or 0), int(s.get("min_belanja") or 0)
    kuota, per_pembeli = int(s.get("kuota_30hari") or 0), int(s.get("batas_per_pembeli") or 1)
    if nominal < 100 or min_belanja <= 0 or kuota < 1:
        raise ValueError("Pengaturan saran tidak lengkap (potongan, min. belanja, atau kuota)")
    if not product_ids:
        raise ValueError("Tidak ada produk TikTok aktif untuk voucher ini")
    segmen = SEGMEN[kode]
    if segmen == "NEW":
        per_pembeli = 1               # TikTok: new-buyer coupons require exactly one claim per buyer
    selesai = mulai + DURASI_HARI * 86400
    diskon = potongan(persen, nominal, min_belanja)
    label = rupiah(nominal) if diskon["type"] == "AMOUNT_OFF" else f"{persen}%"
    return {
        "title": judul(segmen, label, s.get("tier_label") or "", datetime.fromtimestamp(mulai, timezone.utc)),
        "display_type": "REGULAR",
        "target_buyer_segment": segmen,
        "product_scope": "SPECIFIC_PRODUCTS",
        "product_ids": sorted(set(product_ids)),
        "discount": diskon,
        "threshold": {"type": "MIN_SPEND", "min_spend": {"amount": str(min_belanja), "currency": "IDR"}},
        "claim_duration": {"start_time": mulai, "end_time": selesai},
        "redemption_duration": {"type": "ABSOLUTE", "start_time": mulai, "end_time": selesai},
        "usage_limits": {KUOTA: kuota, "single_buyer_claim_limit": per_pembeli},
    }


def kunci_idempoten(body: dict) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "tiktok-coupon:" + json.dumps(body, sort_keys=True)))


async def _produk_tiktok(db: AsyncSession, nama: list[str]) -> dict[str, list[str]]:
    rows = (await db.execute(text("""
        select distinct lower(split_part(seller_sku, '-', 1)) produk, tiktok_product_id pid
        from tiktok_stock_snapshot
        where status = 'ACTIVATE' and tiktok_product_id is not null
          and lower(split_part(seller_sku, '-', 1)) = any(:p)
    """), {"p": [n.lower() for n in nama]})).all()
    peta: dict[str, list[str]] = {}
    for r in rows:
        peta.setdefault(r.produk, []).append(str(r.pid))
    return peta


async def pratinjau(db: AsyncSession, kode: str, tier_label: str, sekarang: datetime | None = None) -> dict:
    """Recompute the TikTok recommendation and build the coupon for one (tool, price tier) setting."""
    from services.voucher_rekomendasi import laporan

    if kode not in SEGMEN:
        raise ValueError("Alat voucher ini belum bisa dibuat dari aplikasi")
    lap = await laporan(db, "tiktok")
    t = next((x for x in lap.get("tindakan") or []
              if x.get("kode") == kode and x["jenis"] in ("buat", "kuota")), None)
    s = next((p for p in (t or {}).get("pengaturan") or [] if p.get("tier_label") == tier_label), None)
    if not s:
        raise LookupError("Saran voucher ini sudah tidak ada. Muat ulang halaman Rekomendasi Voucher.")
    peta = await _produk_tiktok(db, s.get("diikutkan") or [])
    ids = [pid for n in s.get("diikutkan") or [] for pid in peta.get(n.lower(), [])]
    sekarang = sekarang or datetime.now(timezone.utc)
    mulai = (int(sekarang.timestamp()) // 60 + MULAI_MENIT) * 60
    body = susun_body(kode, s, ids, mulai)
    return {
        "body": body,
        "alat": t.get("alat") or t.get("judul"),
        "tier_label": tier_label,
        "produk": [n for n in s.get("diikutkan") or [] if n.lower() in peta],
        "tidak_ditemukan": [n for n in s.get("diikutkan") or [] if n.lower() not in peta],
        "mulai": datetime.fromtimestamp(body["claim_duration"]["start_time"], timezone.utc).isoformat(),
        "selesai": datetime.fromtimestamp(body["claim_duration"]["end_time"], timezone.utc).isoformat(),
        "biaya_maks": int(body["usage_limits"][KUOTA]) * maks_per_pakai(body),
        "pct_saran": s.get("pct"),
    }


def tidak_pasti(pesan: str) -> bool:
    return any(f"code={k}" in pesan for k in TIDAK_PASTI) or "HTTP 5" in pesan


async def buat(client, body: dict) -> dict:
    """POST the coupon, then read it back. Caller holds `async with client` and logs the audit entry."""
    data = await client._post(PATH, body, {"idempotency_key": kunci_idempoten(body)})
    coupon_id = str(data.get("coupon_id") or "")
    if not coupon_id:
        raise ValueError("TikTok tidak mengembalikan coupon_id")
    try:
        detail = await client.get_coupon(coupon_id)
    except Exception as e:  # noqa: BLE001 — the coupon exists; a failed read-back must not hide that
        detail = {"galat_baca_ulang": str(e)[:300]}
    return {"coupon_id": coupon_id, "baca_ulang": detail}
