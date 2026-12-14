"""
Sinkronisasi permintaan retur — alasan + foto bukti pembeli.

`return_losses` menjawab BERAPA kerugiannya. Tabel ini menjawab KENAPA
barang diretur, dan menyediakan foto yang diunggah pembeli berdampingan
dengan foto produk asli. Tanpa itu, membedakan retur jujur dari
penyalahgunaan harus dilakukan satu per satu di Seller Center — tidak
mungkin dilakukan kalau jumlahnya banyak.

Nama field TIDAK ditebak dari dokumentasi: dipastikan lewat probe read-only
atas retur nyata (`/api/shopee/write/probe-retur`). Yang terbukti ada:
`image`, `buyer_videos`, `reason`, `text_reason`, `item[].images`,
`seller_proof`, `return_seller_due_date`.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import CleanSales, ReturnRequest

logger = get_logger(__name__)

# Shopee menolak rentang > 15 hari dengan `error_param`. Kendala yang sama
# seperti `get_all_cpc_ads_daily_performance`.
JENDELA_HARI = 15
UKURAN_HALAMAN = 50


def _dt(ts) -> datetime | None:
    try:
        n = int(ts or 0)
    except (TypeError, ValueError):
        return None
    # Batas masuk akal 2020-2100; nol dan nilai sentinel dibuang.
    return datetime.fromtimestamp(n, tz=timezone.utc) if 1577836800 < n < 4102444800 else None


def _daftar_gambar(nilai) -> list[str]:
    if isinstance(nilai, list):
        return [str(x) for x in nilai if x]
    return [str(nilai)] if nilai else []


def _dari_shopee(d: dict) -> dict:
    item = (d.get("item") or [])
    produk = item[0] if item else {}
    # Foto produk asli ikut disimpan supaya perbandingan "foto pembeli vs
    # barang asli" bisa disajikan tanpa panggilan API tambahan saat dibuka.
    foto_produk: list[str] = []
    for it in item:
        foto_produk.extend(_daftar_gambar(it.get("images")))
    return {
        "marketplace": "shopee",
        "return_sn": str(d.get("return_sn") or ""),
        "order_id": str(d.get("order_sn") or ""),
        "status": d.get("status"),
        "reason": d.get("reason"),
        "text_reason": d.get("text_reason") or d.get("reassessed_request_reason"),
        "refund_amount": d.get("refund_amount"),
        "buyer_username": ((d.get("user") or {}).get("username") or None),
        "images": _daftar_gambar(d.get("image")),
        "buyer_videos": _daftar_gambar(d.get("buyer_videos")),
        "product_images": foto_produk[:8],
        "product_name": produk.get("name"),
        "seller_proof_status": ((d.get("seller_proof") or {}).get("seller_proof_status")
                               if isinstance(d.get("seller_proof"), dict)
                               else d.get("seller_proof_status")),
        "seller_due_date": _dt(d.get("return_seller_due_date")),
        "needs_logistics": d.get("needs_logistics"),
        "create_time": _dt(d.get("create_time")),
        "update_time": _dt(d.get("update_time")),
        "raw": d,
    }


async def sync_retur_shopee(db: AsyncSession, shop_id: str, hari: int = 90,
                            ambil_detail: bool = True) -> dict:
    from services.shopee_client import ShopeeClient

    client = await ShopeeClient.from_db(db, shop_id)

    sampai = int(datetime.now(timezone.utc).timestamp())
    batas_awal = int((datetime.now(timezone.utc) - timedelta(days=hari)).timestamp())

    mentah: list[dict] = []
    jendela = 0
    terisi_kirim = 0
    async with client:
        akhir = sampai
        while akhir > batas_awal:
            awal = max(batas_awal, akhir - JENDELA_HARI * 86400)
            jendela += 1
            halaman = 0
            while True:
                data = await client._get("/api/v2/returns/get_return_list", {
                    "page_no": halaman, "page_size": UKURAN_HALAMAN,
                    "create_time_from": awal, "create_time_to": akhir,
                })
                isi = (data or {}).get("response") or data or {}
                batch = isi.get("return") or isi.get("return_list") or []
                mentah.extend(batch)
                # `more` tidak selalu ada; berhenti juga saat halaman tak penuh.
                if not isi.get("more") or len(batch) < UKURAN_HALAMAN:
                    break
                halaman += 1
            akhir = awal - 1

        baris = []
        for r in mentah:
            sn = str(r.get("return_sn") or "")
            if not sn:
                continue
            rinci = r
            if ambil_detail:
                try:
                    d = await client._get("/api/v2/returns/get_return_detail",
                                          {"return_sn": sn})
                    rinci = (d or {}).get("response") or rinci
                except Exception as e:
                    # Detail gagal bukan alasan membuang barisnya — data
                    # daftar sudah memuat alasan dan foto pembeli.
                    logger.warning("detail retur %s gagal: %s", sn, str(e)[:120])
            b = _dari_shopee(rinci)

            # Waktu terima diambil dari tracking, bukan dari order detail:
            # `get_order_detail` TIDAK punya field waktu penerimaan sama
            # sekali (hanya create/pay/update dan `ship_by_date` yang itu
            # tenggat). Satu-satunya sumbernya adalah peristiwa DELIVERED di
            # `get_tracking_info`. Hanya dipanggil untuk order yang DIRETUR,
            # bukan semua order — di situlah "barang telanjur sampai"
            # menentukan sesuatu, dan jumlah panggilannya tetap kecil.
            try:
                t = await client._get("/api/v2/logistics/get_tracking_info",
                                      {"order_sn": b["order_id"]})
                peristiwa = ((t or {}).get("response") or {}).get("tracking_info") or []
                # Urutan TERBARU DI DEPAN; cari peristiwa DELIVERED mana pun.
                sampai = next((e for e in peristiwa
                               if str(e.get("logistics_status")) == "DELIVERED"), None)
                if sampai:
                    b["raw"] = dict(b["raw"] or {}, _pengiriman={
                        "delivered_time": sampai.get("update_time"),
                        "keterangan": sampai.get("description"),
                    })
                    waktu = _dt(sampai.get("update_time"))
                    if waktu:
                        # Hanya mengisi yang masih kosong — stempel yang sudah
                        # ada tidak boleh ditimpa oleh pembacaan belakangan.
                        await db.execute(
                            update(CleanSales)
                            .where(CleanSales.order_id == b["order_id"],
                                   CleanSales.delivered_time.is_(None))
                            .values(delivered_time=waktu)
                        )
                        terisi_kirim += 1
            except Exception as e:
                logger.warning("tracking %s gagal: %s", b["order_id"], str(e)[:120])

            baris.append(b)

    if not baris:
        return {"status": "ok", "ditemukan": 0, "disimpan": 0,
                "jendela_15hari": jendela, "waktu_terima_terisi": 0}

    stmt = pg_insert(ReturnRequest).values(baris)
    kolom = [c for c in baris[0] if c not in ("marketplace", "return_sn")]
    stmt = stmt.on_conflict_do_update(
        index_elements=["marketplace", "return_sn"],
        set_={c: getattr(stmt.excluded, c) for c in kolom}
             | {"updated_at": datetime.now(timezone.utc)},
    )
    await db.execute(stmt)
    await db.commit()

    return {"status": "ok", "ditemukan": len(mentah), "disimpan": len(baris),
            "jendela_15hari": jendela, "waktu_terima_terisi": terisi_kirim}


def _angka(nilai) -> float | None:
    if isinstance(nilai, dict):
        nilai = nilai.get("refund_total") or nilai.get("refund_subtotal")
    try:
        return float(nilai)
    except (TypeError, ValueError):
        return None


def _dari_tiktok(d: dict, catatan: list[dict] | None) -> dict:
    item = d.get("return_line_items") or []
    foto_produk: list[str] = []
    for it in item:
        gb = (it or {}).get("product_image") or {}
        if gb.get("url"):
            foto_produk.append(str(gb["url"]))
    satu = item[0] if item else {}

    # TikTok TIDAK memberi foto bukti pembeli — tidak di returns/search, tidak
    # di return_line_items (yang ada di sana foto PRODUK), dan tidak di
    # returns/records (diperiksa, nol field gambar). Yang diberikannya justru
    # tidak dipunyai Shopee: riwayat sengketa — siapa mengajukan, siapa
    # menolak, dan apakah pembeli menariknya kembali.
    return {
        "marketplace": "tiktok",
        "return_sn": str(d.get("return_id") or ""),
        "order_id": str(d.get("order_id") or ""),
        "status": d.get("return_status"),
        "reason": d.get("return_reason"),
        "text_reason": d.get("return_reason_text"),
        "refund_amount": _angka(d.get("refund_amount")),
        "buyer_username": None,          # API hanya memberi user_id terenkripsi
        "images": [],
        "buyer_videos": [],
        "product_images": foto_produk[:8],
        "product_name": satu.get("product_name"),
        "seller_proof_status": None,
        "seller_due_date": None,
        "needs_logistics": None,
        "create_time": _dt(d.get("create_time")),
        "update_time": _dt(d.get("update_time")),
        "raw": dict(d, _riwayat=catatan or []),
    }


async def sync_retur_tiktok(db: AsyncSession, shop_id: str, hari: int = 180,
                            mulai_hari_lalu: int | None = None,
                            ambil_riwayat: bool = True) -> dict:
    from services.tiktok_client import TikTokClient

    client = await TikTokClient.from_db(db, shop_id)

    skrg = datetime.now(timezone.utc)
    sampai = int((skrg - timedelta(days=mulai_hari_lalu)).timestamp()
                 if mulai_hari_lalu else skrg.timestamp())
    sejak = int((skrg - timedelta(days=(mulai_hari_lalu or 0) + hari)).timestamp())

    mentah: list[dict] = []
    async with client:
        token = None
        for _ in range(40):                      # batas aman, bukan target
            params = {"page_size": 50}
            if token:
                params["page_token"] = token
            data = await client._post("/return_refund/202309/returns/search",
                                      {"create_time_ge": sejak,
                                       "create_time_lt": sampai}, params)
            batch = (data or {}).get("return_orders") or (data or {}).get("returns") or []
            mentah.extend(batch)
            token = (data or {}).get("next_page_token")
            if not batch or not token:
                break

        baris = []
        for r in mentah:
            rid = str(r.get("return_id") or "")
            if not rid:
                continue
            riwayat = None
            if ambil_riwayat:
                try:
                    d2 = await client._get(
                        f"/return_refund/202309/returns/{rid}/records", {})
                    riwayat = (d2 or {}).get("records") or []
                except Exception as e:
                    logger.warning("riwayat retur %s gagal: %s", rid, str(e)[:120])
            baris.append(_dari_tiktok(r, riwayat))

    if not baris:
        return {"status": "ok", "ditemukan": 0, "disimpan": 0,
                "jendela": [sejak, sampai]}

    stmt = pg_insert(ReturnRequest).values(baris)
    kolom = [c for c in baris[0] if c not in ("marketplace", "return_sn")]
    stmt = stmt.on_conflict_do_update(
        index_elements=["marketplace", "return_sn"],
        set_={c: getattr(stmt.excluded, c) for c in kolom}
             | {"updated_at": datetime.now(timezone.utc)},
    )
    await db.execute(stmt)
    await db.commit()
    return {"status": "ok", "ditemukan": len(mentah), "disimpan": len(baris),
            "jendela": [sejak, sampai]}


# ── Lazada (Reverse API) ─────────────────────────────────────────────────────
# Bentuk dari probe baca 24 Nov 2026 (/reverse/getreverseordersforseller): satu reverse_order berisi
# reverse_order_lines; harga & refund dalam satuan sen (19990000 = Rp199.900), waktu dalam detik.
# Hanya BACA: setujui/tolak retur Lazada belum dibangun sampai ada retur yang menunggu untuk diuji.

def _rp_lazada(nilai) -> float | None:
    n = _angka(nilai)
    return round(n / 100, 2) if n is not None else None


def _dari_lazada(d: dict) -> dict:
    baris = d.get("reverse_order_lines") or []
    satu = baris[0] if baris else {}
    dibuat = [x.get("return_order_line_gmt_create") for x in baris if x.get("return_order_line_gmt_create")]
    diubah = [x.get("return_order_line_gmt_modified") for x in baris if x.get("return_order_line_gmt_modified")]
    refund = sum(_rp_lazada(x.get("refund_amount")) or 0 for x in baris)
    return {
        "marketplace": "lazada",
        "return_sn": str(d.get("reverse_order_id") or ""),
        "order_id": str(d.get("trade_order_id") or ""),
        "status": satu.get("reverse_status"),
        "reason": str(satu.get("reason_code") or "") or None,
        "text_reason": satu.get("reason_text"),
        "refund_amount": round(refund, 2),
        "buyer_username": None,
        "images": [],
        "buyer_videos": [],
        "product_images": [],
        "product_name": ", ".join(str(x.get("seller_sku_id")) for x in baris if x.get("seller_sku_id")) or None,
        "seller_proof_status": "dispute" if any(x.get("is_dispute") for x in baris) else None,
        "seller_due_date": None,
        "needs_logistics": d.get("shipping_type") not in (None, "", "NO_RETURN"),
        "create_time": _dt(min(dibuat)) if dibuat else None,
        "update_time": _dt(max(diubah)) if diubah else None,
        "raw": d,
    }


async def sync_retur_lazada(db: AsyncSession, shop_id: str, hari: int = 90) -> dict:
    from services.lazada_client import LazadaClient

    batas = datetime.now(timezone.utc) - timedelta(days=hari)
    client = await LazadaClient.from_db(db, shop_id)
    mentah: list[dict] = []
    async with client:
        for halaman in range(1, 21):                 # batas aman, bukan target
            d = await client._request("/reverse/getreverseordersforseller",
                                      {"page_size": "50", "page_no": str(halaman)})
            hasil = (d or {}).get("result") or {}
            batch = hasil.get("items") or []
            mentah.extend(batch)
            if len(batch) < 50 or len(mentah) >= int(hasil.get("total") or 0):
                break
    baris = [b for b in (_dari_lazada(r) for r in mentah)
             if b["return_sn"] and (b["create_time"] is None or b["create_time"] >= batas)]
    if not baris:
        return {"status": "ok", "ditemukan": len(mentah), "disimpan": 0}
    stmt = pg_insert(ReturnRequest).values(baris)
    kolom = [c for c in baris[0] if c not in ("marketplace", "return_sn")]
    stmt = stmt.on_conflict_do_update(
        index_elements=["marketplace", "return_sn"],
        set_={c: getattr(stmt.excluded, c) for c in kolom} | {"updated_at": datetime.now(timezone.utc)},
    )
    await db.execute(stmt)
    await db.commit()
    return {"status": "ok", "ditemukan": len(mentah), "disimpan": len(baris)}
