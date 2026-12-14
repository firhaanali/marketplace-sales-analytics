from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query, Request
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from config.settings import settings
from config.logging_config import get_logger
from deps.auth import get_client_ip, get_current_user
from deps.staging import tolak_tulis_marketplace_di_staging
from models.models import ApiSyncLog, User
from services.audit_service import log_action
from services.galat import pesan_galat

logger = get_logger(__name__)
router = APIRouter(prefix="/api/lazada", tags=["lazada-sync"])

# Menyegarkan stok adalah pekerjaan harian staf gudang, dan endpoint
# inventory/sync tiap kanal memang sudah terdaftar di area OPERASIONAL.
# Selama endpointnya menempel di router superadmin, daftar area itu
# menjanjikan akses yang penjaga role diam-diam cabut — tombol "Perbarui
# stok" akan gagal untuk staf, dan sebabnya tidak kelihatan dari halaman.
router_stok = APIRouter(prefix="/api/lazada", tags=["lazada-stok"])

_active_syncs: dict[str, dict] = {}


def _key(shop_id: str, periode: str) -> str:
    return f"lazada_{shop_id}_{periode}"


async def _run_bg(shop_id: str, periode: str):
    from config.database import AsyncSessionLocal as make_session
    from services.lazada_sync import sync_lazada_orders
    k = _key(shop_id, periode)
    _active_syncs[k] = {"status": "running", "started_at": datetime.now(timezone.utc).isoformat()}
    try:
        async with make_session() as db:
            result = await sync_lazada_orders(db=db, shop_id=shop_id, periode=periode)
        _active_syncs[k] = {
            "status":         "success",
            "finished_at":    datetime.now(timezone.utc).isoformat(),
            "orders_fetched": result.get("orders", 0),
            "records_saved":  result.get("records_saved", 0),
        }
    except Exception as e:
        logger.exception("Lazada bg sync error: %s", e)
        _active_syncs[k] = {"status": "error", "finished_at": datetime.now(timezone.utc).isoformat(), "error": pesan_galat(e)}


@router.post("/sync/start")
async def start_sync(body: dict, background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    from services.lazada_sync import get_connected_shop_ids
    shop_id = str(body.get("shop_id") or "").strip()
    periode = str(body.get("periode") or "").strip()
    if not shop_id or not periode:
        raise HTTPException(422, "shop_id dan periode (YYYY-MM) wajib")
    try:
        datetime.strptime(periode, "%Y-%m")
    except ValueError:
        raise HTTPException(400, "Format periode harus YYYY-MM")
    connected = await get_connected_shop_ids(db)
    if shop_id not in connected:
        raise HTTPException(404, f"Shop Lazada {shop_id} tidak terhubung / token expired.")
    k = _key(shop_id, periode)
    if _active_syncs.get(k, {}).get("status") == "running":
        raise HTTPException(409, "Sync sedang berjalan.")
    background_tasks.add_task(_run_bg, shop_id, periode)
    return {"message": f"Sync Lazada dimulai untuk {periode}.", "shop_id": shop_id, "periode": periode}


@router.get("/sync/status")
async def sync_status(shop_id: str = Query(...), periode: str = Query(...)):
    state = _active_syncs.get(_key(shop_id, periode))
    if not state:
        return {"status": "idle", "shop_id": shop_id, "periode": periode}
    return {"shop_id": shop_id, "periode": periode, **state}


@router.get("/sync/history")
async def sync_history(shop_id: str | None = Query(None), limit: int = Query(20, ge=1, le=100),
                       db: AsyncSession = Depends(get_db)):
    q = (select(ApiSyncLog).where(ApiSyncLog.marketplace == "lazada")
         .order_by(desc(ApiSyncLog.started_at)).limit(limit))
    if shop_id:
        q = q.where(ApiSyncLog.shop_id == shop_id)
    rows = (await db.execute(q)).scalars().all()
    return {"history": [{
        "id": r.id, "shop_id": r.shop_id, "sync_type": r.sync_type, "status": r.status,
        "periode": r.periode, "started_at": r.started_at.isoformat() if r.started_at else None,
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        "records_fetched": r.records_fetched, "records_saved": r.records_saved,
        "error_message": r.error_message,
    } for r in rows]}


@router.get("/sync/shops")
async def connected_shops(db: AsyncSession = Depends(get_db)):
    from services.lazada_sync import get_connected_shop_ids
    shop_ids = await get_connected_shop_ids(db)
    return {"shop_ids": shop_ids, "count": len(shop_ids)}


@router_stok.post("/inventory/sync")
async def trigger_lazada_inventory_sync(background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    from services.lazada_inventory import sync_lazada_inventory
    from services.lazada_sync import get_connected_shop_ids
    from config.database import AsyncSessionLocal
    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(404, "Tidak ada shop Lazada terhubung.")

    async def _bg(sid: str):
        try:
            async with AsyncSessionLocal() as bg_db:
                await sync_lazada_inventory(bg_db, sid)
        except Exception as e:
            logger.exception("Lazada inventory sync gagal shop=%s: %s", sid, e)

    for sid in shop_ids:
        background_tasks.add_task(_bg, sid)
    return {"triggered": True, "shop_ids": shop_ids}


@router.get("/probe-iklan")
async def probe_iklan(hari: int = Query(7, ge=1, le=365), db: AsyncSession = Depends(get_db)):
    """Diagnostic HANYA-BACA — laporan iklan (Sponsored Solutions) Lazada per jenis iklan.

    `getReportOverview` mewajibkan `lastStartDate/lastEndDate` (periode pembanding),
    `useRtTable` dan `bizCode`. Tidak ada yang ditulis.
    """
    from datetime import date, timedelta

    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()

    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()

    akhir = date.today() - timedelta(days=1)
    awal = akhir - timedelta(days=hari - 1)
    hasil = []
    async with client:
        for biz in ("sponsoredSearch", "sponsoredDisplay", "sponsoredAffiliate", "sponsoredProducts"):
            params = {
                "startDate": awal.isoformat(), "endDate": akhir.isoformat(),
                "lastStartDate": (awal - timedelta(days=hari)).isoformat(),
                "lastEndDate": (akhir - timedelta(days=hari)).isoformat(),
                "useRtTable": "false", "bizCode": biz,
            }
            try:
                d = await client._request("/sponsor/solutions/report/getReportOverview", params)
                ini = ((d.get("result") or {}).get("reportOverviewDetailDTO")) or {}
                hasil.append({"bizCode": biz, "status": "ADA_DATA", "periode_ini": ini})
            except Exception as e:  # noqa: BLE001 — probe: catat apa pun balasannya
                hasil.append({"bizCode": biz, "status": "DITOLAK", "pesan": pesan_galat(e)[:240]})
    return {"status": "ok", "periode": [awal.isoformat(), akhir.isoformat()], "hasil": hasil}


@router.get("/probe-affiliate-sa")
async def probe_affiliate_sa(db: AsyncSession = Depends(get_db)):
    """Diagnostic READ-ONLY: Sponsored Affiliate API (documented 27 Nov 2026; on 24 Nov the Lazada assistant said
    LazAffiliate had no API). Only the two queries: campaign status + commission per category, and the
    T&C agreement status. Nothing is changed or signed."""
    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()
    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()
    hasil = {}
    async with client:
        for nama, path in (("komisi", "/affiliate/sa/campaign/rate/query"), ("syarat", "/affiliate/sa/tc/agreement/get")):
            try:
                hasil[nama] = {"status": "ok", "data": (await client._request(path, {"param0": "{}"}, method="POST")).get("result")}
            except Exception as e:  # noqa: BLE001 — probe: record whatever comes back
                hasil[nama] = {"status": "galat", "pesan": pesan_galat(e)[:300]}
    return {"status": "ok", "hasil": hasil}


@router.post("/retur/sync")
async def sync_retur(hari: int = Query(180, ge=1, le=365), db: AsyncSession = Depends(get_db)):
    from services.lazada_sync import get_connected_shop_ids
    from services.return_sync import sync_retur_lazada

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi", "disimpan": 0}
    return await sync_retur_lazada(db, shop_ids[0], hari=hari)


@router.get("/probe-retur")
async def probe_retur(db: AsyncSession = Depends(get_db)):
    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()
    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()
    hasil: dict = {}

    async def coba(nama: str, path: str, params: dict):
        try:
            hasil[nama] = {"status": "ok", "balasan": str(await client._request(path, params))[:2500]}
        except Exception as e:  # noqa: BLE001 — probe: catat apa pun balasannya
            hasil[nama] = {"status": "galat", "pesan": pesan_galat(e)[:300]}

    async with client:
        await coba("daftar", "/reverse/getreverseordersforseller", {"page_size": "10", "page_no": "1"})
        teks = hasil["daftar"].get("balasan", "")
        import re
        rid = re.search(r"'reverse_order_id': '?(\d+)", teks)
        lid = re.search(r"'reverse_order_line_id': '?(\d+)", teks)
        if rid:
            await coba("detail", "/order/reverse/return/detail/list", {"reverse_order_id": rid.group(1)})
        if lid:
            await coba("alasan", "/order/reverse/reason/list", {"reverse_order_line_id": lid.group(1)})
    return {"status": "ok", "hasil": hasil}


@router.get("/probe-voucher")
async def probe_voucher(db: AsyncSession = Depends(get_db)):
    from services.lazada_client import LazadaClient
    from services.lazada_promotion_sync import JENIS_VOUCHER, peta_flexi, peta_voucher
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()
    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()
    hasil = []
    async with client:
        for jenis in (*JENIS_VOUCHER, "flexicombo"):
            baris: list[dict] = []
            try:
                it = client.iter_flexicombo() if jenis == "flexicombo" else client.iter_vouchers(jenis)
                async for r in it:
                    baris.append(r)
                    if len(baris) >= 50:
                        break
            except Exception as e:  # noqa: BLE001 — probe: catat apa pun balasannya
                hasil.append({"jenis": jenis, "status": "DITOLAK", "pesan": pesan_galat(e)[:240]})
                continue
            peta = [peta_flexi(r) if jenis == "flexicombo" else peta_voucher(r, jenis) for r in baris[:2]]
            per_status: dict[str, int] = {}
            for r in baris:
                per_status[str(r.get("status"))] = per_status.get(str(r.get("status")), 0) + 1
            hasil.append({"jenis": jenis, "status": "ok", "jumlah": len(baris), "per_status": per_status,
                          "berakhir_terbaru": max((str(r.get("period_end_time") or r.get("end_time") or "")
                                                  for r in baris), default=None),
                          "kunci": sorted({k for r in baris for k in r})[:60],
                          "contoh": baris[:2], "dipetakan": peta})
    return {"status": "ok", "hasil": hasil}


@router.post("/sync-promosi")
async def sync_promosi_lazada(db: AsyncSession = Depends(get_db)):
    from services.lazada_promotion_sync import sync_lazada_promotions
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    return {"status": "ok", **await sync_lazada_promotions(db, shop_ids[0])}


@router.get("/probe-kategori-listing")
async def probe_kategori_listing(db: AsyncSession = Depends(get_db)):
    """Diagnostic HANYA-BACA — kategori yang dipakai listing Lazada yang SUDAH ada, dengan
    contoh nama produk per kategori. Dasar memilih `kategori` saat publish (jangan menebak)."""
    from collections import defaultdict
    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()
    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()
    per: dict[str, dict] = defaultdict(lambda: {"jumlah": 0, "contoh": []})
    try:
        async with client:
            async for p in client.iter_products():
                k = str(p.get("primary_category") or "?")
                per[k]["jumlah"] += 1
                nama = ((p.get("attributes") or {}).get("name") or "")[:70]
                if nama and len(per[k]["contoh"]) < 6:
                    per[k]["contoh"].append(nama)
    except Exception as e:  # noqa: BLE001 — probe: catat apa pun balasannya
        return {"status": "DITOLAK", "pesan": pesan_galat(e)[:300]}
    return {"status": "ok", "kategori": dict(sorted(per.items(), key=lambda x: -x[1]["jumlah"]))}


@router.get("/probe-keuangan")
async def probe_keuangan(hari: int = Query(90, ge=1, le=180), db: AsyncSession = Depends(get_db)):
    from collections import defaultdict
    from datetime import timedelta

    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()
    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()

    akhir = datetime.now(timezone.utc)
    awal = akhir - timedelta(days=hari)
    baris: list[dict] = []
    try:
        async with client:
            async for r in client.iter_finance(awal, akhir):
                baris.append(r)
                if len(baris) >= 2000:
                    break
    except Exception as e:  # noqa: BLE001 — probe: catat apa pun balasannya
        return {"status": "DITOLAK", "pesan": pesan_galat(e)[:300]}

    per_fee: dict[str, dict] = defaultdict(lambda: {"n": 0, "jumlah": 0.0})
    for r in baris:
        k = str(r.get("fee_name") or r.get("transaction_type") or "?")
        per_fee[k]["n"] += 1
        try:
            per_fee[k]["jumlah"] += float(str(r.get("amount") or 0).replace(",", ""))
        except ValueError:
            pass
    return {"status": "ok", "periode": [awal.date().isoformat(), akhir.date().isoformat()],
            "jumlah_baris": len(baris), "kunci": sorted({k for r in baris for k in r})[:40],
            "per_fee": dict(sorted(per_fee.items(), key=lambda x: -x[1]["n"])),
            "pesanan": len({r.get("order_no") for r in baris if r.get("order_no")}),
            "contoh": baris[:3]}


@router.get("/probe-buat-produk")
async def probe_buat_produk(
    db: AsyncSession = Depends(get_db),
):
    """Diagnostic HANYA-BACA — apa saja yang diminta Lazada untuk membuat listing.

    Menaikkan produk ke Lazada bukan sekadar mengirim nama dan harga: tiap
    kategori punya atribut WAJIB sendiri, dan menebaknya berarti listing
    ditolak atau terbit dengan data salah. Yang diuji di sini semuanya baca —
    pohon kategori, atribut wajib per kategori, dan bentuk satu produk yang
    SUDAH ada sebagai contoh nyata.

    `/product/create` TIDAK dipanggil. Produk yang terlanjur terbit salah
    harus dibersihkan manual dan sempat terlihat pembeli.
    """
    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()

    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()

    hasil = []
    async with client:
        contoh_kategori = None
        try:
            d = await client._request("/products/get", {"limit": 1, "offset": 0})
            isi = (d or {}).get("data") or {}
            produk = (isi.get("products") or [])
            satu = produk[0] if produk else {}
            attrs = satu.get("attributes") or {}
            contoh_kategori = satu.get("primary_category")
            hasil.append({
                "nama": "produk yang sudah ada", "status": "HIDUP",
                "primary_category": contoh_kategori,
                # Nilai mentahnya penting: Lazada menerima "template id atau
                # image url" saat MEMBUAT, tapi bisa membalas bentuk lain saat
                # MEMBACA — dan menyalin apa adanya ditolak
                # (BIZ_PRODUCT_SIZE_CHART_NOT_LEGAL).
                "size_chart_mentah": str(attrs.get("size_chart"))[:300],
                "size_chart_type": str(attrs.get("size_chart_type"))[:80],
                "field_atas": sorted(satu.keys()),
                "atribut_terisi": sorted(attrs.keys()),
                "contoh_sku": str((satu.get("skus") or [{}])[0])[:500],
            })
        except Exception as e:
            hasil.append({"nama": "produk yang sudah ada", "status": "gagal",
                          "error": pesan_galat(e)[:220]})

        if contoh_kategori:
            try:
                d = await client._request("/category/attributes/get",
                                          {"primary_category_id": contoh_kategori})
                attrs = (d or {}).get("data") or []
                wajib = [a.get("name") for a in attrs
                         if isinstance(a, dict) and a.get("is_mandatory") in (1, "1", True)]
                hasil.append({"nama": "atribut kategori", "status": "HIDUP",
                              "kategori": contoh_kategori,
                              "total_atribut": len(attrs),
                              "wajib": wajib})
            except Exception as e:
                hasil.append({"nama": "atribut kategori", "status": "gagal",
                              "error": pesan_galat(e)[:220]})

        try:
            d = await client._request("/image/get", {})
            hasil.append({"nama": "galeri gambar", "status": "HIDUP",
                          "cuplikan": str(d)[:200]})
        except Exception as e:
            hasil.append({"nama": "galeri gambar", "status": "gagal",
                          "error": pesan_galat(e)[:220]})

    hidup = [h for h in hasil if h.get("status") == "HIDUP"]
    return {"status": "ok", "hidup": len(hidup), "dicoba": len(hasil),
            "hasil": hasil,
            "catatan": ("/product/create sengaja tidak dipanggil. Listing yang "
                        "terlanjur terbit salah harus dibersihkan manual dan "
                        "sempat terlihat pembeli.")}


def _baca_atribut(atribut: str | None) -> dict[str, str]:
    if not isinstance(atribut, str) or not atribut.strip():
        return {}
    import json
    try:
        isi = json.loads(atribut)
    except ValueError:
        raise HTTPException(status_code=400, detail="`atribut` harus JSON {\"kunci\": \"nilai\"}.")
    if not isinstance(isi, dict):
        raise HTTPException(status_code=400, detail="`atribut` harus JSON {\"kunci\": \"nilai\"}.")
    return {str(k): str(v).strip() for k, v in isi.items() if str(v).strip()}


async def _atribut_kategori(db: AsyncSession, kategori: str,
                            atribut_isi: dict[str, str], kurang: list[str],
                            judul: str = "", gambar: str = "") -> tuple[list[dict], list[dict]]:
    """Atribut wajib kategori dan saran kategori Lazada untuk judul produk.

    Gagal membaca atribut = pratinjau tertahan. Kategori di luar saran Lazada
    juga ditahan: Lazada menyuspend listing salah kategori (Miscategorisation
    Policy), dan perbaikannya justru memindah ke kategori sarannya.
    """
    from services.lazada_client import LazadaClient
    from services.lazada_publish import periksa_atribut_wajib
    from services.lazada_sync import get_connected_shop_ids as _toko_lazada

    try:
        toko = await _toko_lazada(db)
        if not toko:
            kurang.append("Lazada belum terhubung")
            return [], []
        client = await LazadaClient.from_db(db, toko[0])
        await db.commit()
        async with client:
            d = await client._request("/category/attributes/get",
                                      {"primary_category_id": kategori})
            saran, galat_saran = (await _saran_kategori(client, judul, gambar)) if judul else (None, "judul kosong")
    except Exception as e:  # noqa: BLE001 — tanpa daftar atribut, jangan terbitkan
        kurang.append(f"atribut kategori Lazada tidak terbaca: {str(e)[:150]}")
        return [], []
    rincian, masalah = periksa_atribut_wajib((d or {}).get("data") or [], atribut_isi)
    kurang.extend(masalah)
    if saran is None:
        kurang.append(f"saran kategori Lazada tidak terbaca ({galat_saran}), kategori belum bisa dipastikan")
        saran = []
    elif saran and str(kategori) not in {str(x.get("id")) for x in saran}:
        kurang.append(
            f"kategori {kategori} bukan saran Lazada untuk judul ini "
            f"(saran: {', '.join(str(x.get('id')) for x in saran)}), "
            "listing salah kategori disuspend")
    return rincian, saran


async def _saran_kategori(client, judul: str, gambar: str = "") -> tuple[list[dict] | None, str | None]:
    import asyncio as _asyncio
    for _ in range(3):
        try:
            d = await client._request("/product/category/suggestion/get",
                                      {"product_name": judul[:255], "image_url": gambar})
        except Exception as e:  # noqa: BLE001
            if "ApiCallLimit" in str(e):
                await _asyncio.sleep(1.5)
                continue
            logger.warning("saran kategori Lazada gagal: %s", str(e)[:200])
            return None, str(e)[:200]
        data = (d or {}).get("data") or {}
        daftar = data.get("categorySuggestions") if isinstance(data, dict) else data
        return [{"id": x.get("categoryId") or x.get("category_id"),
                 "nama": x.get("categoryPath") or x.get("categoryName") or x.get("name")}
                for x in (daftar or []) if isinstance(x, dict)], None
    return None, "batas laju API"


@router.get("/probe-produk")
async def probe_produk(
    filter: str = Query("deleted", description="filter Lazada: all, live, inactive, deleted, pending, rejected, sold-out"),
    db: AsyncSession = Depends(get_db),
):
    """Diagnostic HANYA-BACA — produk Lazada per filter status.

    `/products/get` tanpa filter tidak mengembalikan produk terhapus, sehingga
    di cakupan marketplace listing semacam itu tampil `TIDAK_ADA`. Probe ini
    membedakan "dihapus" dari "nonaktif" sebelum memutuskan terbit ulang.
    """
    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()
    hasil, offset = [], 0
    try:
        async with client:
            while offset < 1000:
                d = await client._request("/products/get",
                                          {"filter": filter, "offset": offset, "limit": 50})
                produk = ((d or {}).get("data") or {}).get("products") or []
                for p in produk:
                    hasil.append({
                        "item_id": p.get("item_id"),
                        "status": p.get("status"),
                        "nama": ((p.get("attributes") or {}).get("name") or "")[:80],
                        "sku": [s.get("SellerSku") for s in (p.get("skus") or [])][:12],
                    })
                if len(produk) < 50:
                    break
                offset += 50
    except Exception as e:  # noqa: BLE001 — probe: catat apa pun balasannya
        return {"status": "DITOLAK", "pesan": pesan_galat(e)[:300]}
    return {"status": "ok", "filter": filter, "jumlah": len(hasil), "produk": hasil}


@router.get("/probe-produk-detail")
async def probe_produk_detail(
    item_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    """Diagnostic HANYA-BACA — status & alasan QC satu produk Lazada.

    Listing yang Suspended tidak menjelaskan sebabnya di `/products/get`;
    sebelum menerbitkan ulang produk serupa, alasannya harus diketahui.
    """
    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()
    hasil = {}
    async with client:
        try:
            d = await client._request("/product/item/get", {"item_id": item_id})
            data = (d or {}).get("data") or {}
            attrs = data.get("attributes") or {}
            hasil["item"] = {
                "status": data.get("status"),
                "kunci_atas": sorted(data.keys()),
                "kunci_atribut": sorted(attrs.keys()),
                "lain": {k: str(v)[:300] for k, v in data.items()
                         if k not in ("attributes", "skus", "images")},
                "sku": [{k: str(v)[:120] for k, v in sk.items()
                         if k not in ("Images",)} for sk in (data.get("skus") or [])[:3]],
                "jumlah_sku": len(data.get("skus") or []),
                "seller_sku_semua": [sk.get("SellerSku") for sk in (data.get("skus") or [])],
                "harga_semua": [[sk.get("SellerSku"), sk.get("price"), sk.get("special_price"),
                                 sk.get("quantity")] for sk in (data.get("skus") or [])],
            }
            skus = [sk.get("SellerSku") for sk in (data.get("skus") or []) if sk.get("SellerSku")]
        except Exception as e:  # noqa: BLE001
            hasil["item"] = {"galat": pesan_galat(e)[:300]}
            skus = []
        if skus:
            import json as _json
            try:
                q = await client._request("/product/qc/status/get", {
                    "offset": 0, "limit": 20, "seller_skus": _json.dumps(skus[:20])})
                hasil["qc"] = str((q or {}).get("data"))[:1500]
            except Exception as e:  # noqa: BLE001
                hasil["qc"] = {"galat": pesan_galat(e)[:300]}
    return {"status": "ok", "item_id": item_id, **hasil}


async def _pratinjau_pindah(item_id: str, kategori: str, atribut: str | None,
                            db: AsyncSession) -> dict:
    from services.lazada_client import LazadaClient
    from services.lazada_publish import periksa_atribut_wajib, susun_pindah_kategori
    from services.lazada_sync import get_connected_shop_ids

    atribut_isi = _baca_atribut(atribut)
    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=400, detail="Lazada belum terhubung.")
    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()
    kurang: list[str] = []
    async with client:
        d = await client._request("/product/item/get", {"item_id": item_id})
        item = (d or {}).get("data") or {}
        if not item.get("item_id"):
            raise HTTPException(status_code=404, detail="Produk Lazada tidak ditemukan.")
        judul = (item.get("attributes") or {}).get("name") or ""
        gambar = next(iter(item.get("images") or []), "")
        try:
            a = await client._request("/category/attributes/get", {"primary_category_id": kategori})
        except Exception as e:  # noqa: BLE001
            a = None
            kurang.append(f"atribut kategori tidak terbaca: {str(e)[:150]}")
        saran, galat = await _saran_kategori(client, judul, gambar)
    wajib, masalah = periksa_atribut_wajib((a or {}).get("data") or [],
                                           {**(item.get("attributes") or {}), **atribut_isi})
    kurang.extend(masalah)
    if saran is None:
        kurang.append(f"saran kategori Lazada tidak terbaca ({galat})")
    elif str(kategori) not in {str(x.get("id")) for x in saran}:
        kurang.append(f"kategori {kategori} bukan saran Lazada untuk produk ini")
    if str(item.get("primary_category")) == str(kategori):
        kurang.append("kategori sama dengan yang sekarang")
    return {
        "item_id": item.get("item_id"),
        "judul": judul,
        "status": item.get("status"),
        "kategori_lama": item.get("primary_category"),
        "kategori_baru": kategori,
        "alasan_suspend": str(item.get("rejectReason"))[:400],
        "saran_kategori": saran or [],
        "atribut_wajib": wajib,
        "sku": [sk.get("SellerSku") for sk in (item.get("skus") or [])],
        "kurang": kurang,
        "_payload": susun_pindah_kategori(item, kategori, atribut_isi),
    }


@router.get("/pindah-kategori/pratinjau")
async def pratinjau_pindah_kategori(
    item_id: str = Query(...),
    kategori: str = Query(...),
    atribut: str | None = Query(None, description='JSON {"kunci": "nilai"}'),
    db: AsyncSession = Depends(get_db),
):
    """Pindah kategori listing Lazada yang ADA — TANPA mengubah apa pun.

    Untuk listing yang disuspend karena salah kategori. Hanya kategori dan
    atribut wajib kategori baru yang dikirim; harga, stok, gambar, judul tetap.
    """
    hasil = await _pratinjau_pindah(item_id, kategori, atribut, db)
    hasil.pop("_payload", None)
    return {"status": "ok", **hasil}


@router.post("/pindah-kategori/eksekusi",
             dependencies=[Depends(tolak_tulis_marketplace_di_staging)])
async def eksekusi_pindah_kategori(
    request: Request,
    item_id: str = Query(...),
    kategori: str = Query(...),
    atribut: str | None = Query(None),
    konfirmasi: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not konfirmasi:
        raise HTTPException(status_code=400, detail="konfirmasi=false. Lihat pratinjau dulu.")
    pra = await _pratinjau_pindah(item_id, kategori, atribut, db)
    if pra["kurang"]:
        raise HTTPException(status_code=422, detail=f"Belum lengkap: {', '.join(pra['kurang'])}")

    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids
    shop_ids = await get_connected_shop_ids(db)
    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()
    galat = None
    try:
        async with client:
            hasil = await client._request("/product/update", {"payload": pra["_payload"]},
                                          method="POST")
            sesudah = await client._request("/product/item/get", {"item_id": item_id})
    except Exception as e:  # noqa: BLE001
        galat, hasil, sesudah = str(e)[:400], None, None
    data = (sesudah or {}).get("data") or {}
    await log_action(db, user=user,
                     action="LAZADA_PINDAH_KATEGORI" if not galat else "LAZADA_PINDAH_KATEGORI_GAGAL",
                     resource_type="lazada_produk", resource_id=str(item_id),
                     detail={"dari": pra["kategori_lama"], "ke": kategori,
                             "galat": galat, "status_sesudah": data.get("status")},
                     ip_address=get_client_ip(request))
    await db.commit()
    if galat:
        raise HTTPException(status_code=502, detail=galat)
    return {"status": "ok", "item_id": item_id, "hasil_lazada": hasil,
            "sesudah": {"kategori": data.get("primary_category"), "status": data.get("status"),
                        "sub_status": data.get("subStatus")}}


async def _pratinjau_tambah_sku(item_id: str, kunci: str, hanya: str | None, db: AsyncSession) -> dict:
    """SKU TikTok yang belum ada di listing Lazada `item_id`. Tidak menulis.

    Penambahan SKU lewat `/product/update` DITOLAK Lazada (E501 "skuId is a mandatory field",
    diuji 17 Nov 2026), jadi SKU baru ditambahkan manual di Seller Center."""
    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=400, detail="Lazada belum terotorisasi.")
    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()
    async with client:
        d = await client._request("/product/item/get", {"item_id": item_id})
    item = (d or {}).get("data") or {}
    if not item:
        raise HTTPException(status_code=404, detail="Listing Lazada tidak ditemukan.")
    ada = {str(sk.get("SellerSku") or "").lower() for sk in (item.get("skus") or [])}
    gambar = [g for g in (item.get("images") or []) if isinstance(g, str) and g.startswith("http")]
    # size_chart diisi dummy: panduan ukuran sudah melekat di listing; yang dipakai di sini
    # hanya daftar varian TikTok beserta harga/dimensinya.
    pra = await pratinjau_publish(kunci=kunci, kategori=str(item.get("primary_category") or ""),
                                  atribut=None, size_chart="sudah-ada", db=db)
    boleh = {x.strip().lower() for x in (hanya or "").split(",") if x.strip()}
    baru = [s for s in (pra.get("sku") or [])
            if str(s["SellerSku"]).lower() not in ada
            and (not boleh or str(s["SellerSku"]).lower() in boleh)]
    kurang = []
    if not gambar:
        kurang.append("gambar listing Lazada tidak terbaca")
    if not baru:
        kurang.append("tidak ada SKU baru yang cocok")
    if any(not s.get("price") for s in baru):
        kurang.append("harga SKU baru belum tersedia")
    return {"item_id": item_id, "status_listing": item.get("status"),
            "sku_ada": len(ada),
            "sku_baru": [{k: s[k] for k in ("SellerSku", "color_family", "size", "price")} for s in baru],
            "kurang": kurang}


@router.get("/tambah-sku/pratinjau")
async def pratinjau_tambah_sku(item_id: str = Query(...), kunci: str = Query(...),
                               hanya: str | None = Query(None, description="koma: SellerSku yang ditambah"),
                               db: AsyncSession = Depends(get_db)):
    return await _pratinjau_tambah_sku(item_id, kunci, hanya, db)


@router.get("/probe-promo-ubah")
async def probe_promo_ubah(db: AsyncSession = Depends(get_db)):
    """Diagnostic — apakah voucher/Flexi Combo bisa diubah/dinonaktifkan lewat API. Diuji dengan ID 0
    (tidak mungkin mengubah apa pun): "parameter/ID salah" = endpoint ADA; "tidak dikenal" = tidak ada."""
    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids
    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()
    uji = (
        ("voucher_nonaktifkan_kosong", "/promotion/voucher/deactivate", {}),
        ("voucher_nonaktifkan_id", "/promotion/voucher/deactivate", {"id": "0", "voucher_type": "COLLECTIBLE_VOUCHER"}),
        ("voucher_nonaktifkan", "/promotion/voucher/deactivate", {"voucher_id": "0"}),
        ("voucher_ubah", "/promotion/voucher/update", {"voucher_id": "0"}),
        ("flexi_nonaktifkan", "/promotion/flexicombo/deactivate", {"id": "0"}),
        ("flexi_ubah", "/promotion/flexicombo/update", {"id": "0"}),
    )
    hasil = {}
    async with client:
        for nama, path, isi in uji:
            try:
                hasil[nama] = {"status": "ok", "balasan": str(await client._request(path, isi, method="POST"))[:300]}
            except Exception as e:  # noqa: BLE001 — probe: catat apa pun balasannya
                hasil[nama] = {"status": "galat", "pesan": pesan_galat(e)[:300]}
    return {"hasil": hasil}


@router.post("/nonaktifkan",
             dependencies=[Depends(tolak_tulis_marketplace_di_staging)])
async def nonaktifkan_produk(
    request: Request,
    item_id: str = Query(...),
    konfirmasi: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Nonaktifkan satu listing Lazada (bisa diaktifkan lagi di Seller Center).

    Untuk listing ganda: dua item aktif dengan SKU sama melanggar aturan
    duplikat Lazada. Item tidak dihapus — hanya disembunyikan dari pembeli.
    """
    if not konfirmasi:
        raise HTTPException(status_code=400, detail="konfirmasi=false.")
    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=400, detail="Lazada belum terhubung.")
    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()
    galat = None
    async with client:
        sebelum = ((await client._request("/product/item/get", {"item_id": item_id})) or {}).get("data") or {}
        if not sebelum.get("item_id"):
            raise HTTPException(status_code=404, detail="Produk Lazada tidak ditemukan.")
        try:
            hasil = await client._request(
                "/product/deactivate",
                {"apiRequestBody": f"<Request><Product><ItemId>{int(item_id)}</ItemId></Product></Request>"},
                method="POST")
            sesudah = ((await client._request("/product/item/get", {"item_id": item_id})) or {}).get("data") or {}
        except Exception as e:  # noqa: BLE001
            galat, hasil, sesudah = str(e)[:400], None, {}
    await log_action(db, user=user,
                     action="LAZADA_NONAKTIFKAN" if not galat else "LAZADA_NONAKTIFKAN_GAGAL",
                     resource_type="lazada_produk", resource_id=str(item_id),
                     detail={"judul": ((sebelum.get("attributes") or {}).get("name") or "")[:120],
                             "status_sebelum": sebelum.get("status"),
                             "status_sesudah": sesudah.get("status"), "galat": galat},
                     ip_address=get_client_ip(request))
    await db.commit()
    if galat:
        raise HTTPException(status_code=502, detail=galat)
    return {"status": "ok", "item_id": item_id, "hasil_lazada": hasil,
            "status_sebelum": sebelum.get("status"), "status_sesudah": sesudah.get("status")}


@router.get("/publish/pratinjau")
async def pratinjau_publish(
    kunci: str = Query(..., description="kunci produk, mis. 'aster'"),
    # Tanpa default: 21 listing yang terbit dengan default lama 42014401
    # (setelan) disuspend Lazada karena salah kategori.
    kategori: str = Query(..., description="Lazada primary_category_id"),
    atribut: str | None = Query(
        None, description='atribut kategori Lazada, JSON {"kunci": "nilai"}'),
    size_chart: str | None = Query(
        None, description="template id Lazada atau URL gambar panduan ukuran"),
    db: AsyncSession = Depends(get_db),
):
    """Susun listing Lazada dari produk TikTok — TANPA membuat apa pun.

    Listing yang terlanjur terbit salah sempat terlihat pembeli dan harus
    dibersihkan manual, jadi payloadnya dilihat dulu. Yang dipanggil hanya
    endpoint BACA di TikTok; `/product/create` Lazada tidak disentuh.

    Harga diambil dari snapshot TikTok yang sudah kita simpan — bukan dari
    tebakan, dan bukan dari harga promo yang sedang berjalan.
    """
    from sqlalchemy import select as _sel
    from models.models import TikTokStockSnapshot
    from services.lazada_publish import susun_payload, periksa_hpp_listing, _kunci
    from services.hpp_lookup import get_hpp_bulk

    kunci = (kunci or "").strip().lower()
    if not kunci:
        raise HTTPException(status_code=400, detail="kunci produk wajib diisi.")
    atribut_isi = _baca_atribut(atribut)

    rows = (await db.execute(
        _sel(TikTokStockSnapshot.tiktok_product_id,
             TikTokStockSnapshot.seller_sku,
             TikTokStockSnapshot.price,
             TikTokStockSnapshot.original_price,
             TikTokStockSnapshot.stock_available,
             TikTokStockSnapshot.product_name,
             TikTokStockSnapshot.status)
    )).all()
    cocok = [r for r in rows if _kunci(r.seller_sku) == kunci]
    if not cocok:
        raise HTTPException(
            status_code=404,
            detail=f"Tidak ada produk TikTok dengan kunci '{kunci}'.")
    # Listing TikTok lama yang sudah nonaktif/dibekukan sering berbagi kunci
    # dengan listing penggantinya. Yang disalin hanya yang aktif dijual —
    # menyalin listing mati berarti menyalin harga & varian yang sudah usang.
    aktif = [r for r in cocok
             if str(getattr(r, "status", "") or "").upper() == "ACTIVATE"]
    if aktif:
        cocok = aktif

    product_ids = {str(r.tiktok_product_id) for r in cocok if r.tiktok_product_id}
    if len(product_ids) != 1 or any(not r.tiktok_product_id for r in cocok):
        raise HTTPException(
            status_code=422,
            detail="Kunci SKU cocok dengan beberapa produk TikTok atau ID produk kosong. Periksa SKU sebelum membuat listing.")
    product_id = product_ids.pop()
    harga = {}
    for r in cocok:
        if not r.seller_sku:
            continue
        sku, nilai = str(r.seller_sku), float(r.price or 0)
        if sku in harga and harga[sku] != nilai:
            raise HTTPException(status_code=422, detail=f"SKU {sku} memiliki beberapa harga TikTok. Periksa tiap varian sebelum membuat listing.")
        harga[sku] = nilai
    # Harga coret ikut dilaporkan. Harga jual TikTok bisa jauh di bawah harga
    # listing karena promo yang sedang berjalan; menerbitkan harga listing di
    # Lazada tanpa melihat keduanya berisiko memasang harga yang tidak pernah
    # benar-benar dipakai.
    banding_harga = sorted(
        ({"seller_sku": r.seller_sku,
          "harga_listing": float(r.price or 0),
          "harga_coret": float(r.original_price or 0),
          "stok": int(r.stock_available or 0)} for r in cocok if r.seller_sku),
        key=lambda x: -x["stok"],
    )[:8]

    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=400, detail="TikTok belum terhubung.")
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()
    async with client:
        detail = await client._get(f"/product/202309/products/{product_id}", {})

    hasil = susun_payload(detail, kategori, harga, atribut_tambahan=atribut_isi)
    from services.lazada_publish import url_gambar as _url_gambar
    gambar_utama = next((u for u in (_url_gambar(g) for g in (detail.get("main_images") or [])) if u), "")
    atribut_wajib, saran_kategori = await _atribut_kategori(
        db, kategori, atribut_isi, hasil["kurang"], hasil.get("judul") or "", gambar_utama)
    if not (isinstance(size_chart, str) and size_chart.strip()):
        # Tanpa size_chart, eksekusi merakit panduan ukuran dari deskripsi.
        # Deskripsi tanpa tabel ukuran baru gagal di tengah eksekusi; di sini
        # ketahuan lebih dulu.
        from services.size_chart import baca_ukuran
        if not baca_ukuran(str(detail.get("description") or "")):
            hasil["kurang"].append(
                "panduan ukuran: deskripsi TikTok tidak memuat tabel ukuran, "
                "isi `size_chart` (template id atau URL gambar)")
    hari_ini = datetime.now(timezone(timedelta(hours=7))).date()
    sku_sumber = {item["sku_sumber"] for item in hasil["sku"]}
    hpp_map = await get_hpp_bulk(db, [(sku, hari_ini) for sku in sku_sumber], marketplace="tiktok")
    penilaian, masalah = periksa_hpp_listing(hasil["sku"], {sku: hpp_map.get((sku, hari_ini)) for sku in sku_sumber})
    hasil["kurang"].extend(masalah)
    return {
        "status": "ok",
        "_detail": detail,
        "_harga": harga,
        "_main_images": detail.get("main_images") or [],
        "kunci": kunci,
        "tiktok_product_id": product_id,
        "varian_di_tiktok": len(cocok),
        "banding_harga": banding_harga,
        "pemeriksaan_hpp": penilaian,
        "atribut_wajib": atribut_wajib,
        "saran_kategori": saran_kategori,
        "atribut_tiktok": [
            {"nama": a.get("name"),
             "nilai": [v.get("name") for v in (a.get("values") or []) if isinstance(v, dict)]}
            for a in (detail.get("product_attributes") or []) if isinstance(a, dict)],
        "atribut": atribut_isi,
        **hasil,
        "catatan": ("Belum ada yang dibuat di Lazada. Harga di atas HPP belum tentu untung: "
                    "biaya Lazada dan transaksi aktual belum diperhitungkan. Periksa `kurang`, "
                    "`berat_dipakai`, dan semua `sku` sebelum dieksekusi."),
    }


@router.post("/publish/eksekusi",
             dependencies=[Depends(tolak_tulis_marketplace_di_staging)])
async def eksekusi_publish(
    request: Request,
    kunci: str = Query(...),
    kategori: str = Query(...),
    konfirmasi: bool = Query(False, description="wajib true agar benar-benar dibuat"),
    size_chart: str | None = Query(
        None, description="template id Lazada atau URL gambar panduan ukuran"),
    atribut: str | None = Query(
        None, description='atribut kategori Lazada, JSON {"kunci": "nilai"}'),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Buat listing Lazada dari produk TikTok.

    `konfirmasi=true` wajib. Listing yang terlanjur terbit salah sempat
    terlihat pembeli dan harus dibersihkan manual, jadi satu panggilan
    sembarangan tidak boleh cukup untuk menerbitkannya.

    Stok sengaja dibuat 0. Listing baru belum pernah diperiksa manusia; kalau
    langsung berstok, kesalahan apa pun — harga, varian, gambar — langsung
    bisa dibeli. Stok diisi setelah listingnya dinyatakan benar.
    """
    if not konfirmasi:
        raise HTTPException(
            status_code=400,
            detail=("konfirmasi=false. Panggil /publish/pratinjau dulu, periksa "
                    "payloadnya, lalu ulangi dengan konfirmasi=true."))

    try:
        hasil_akhir = await _eksekusi_publish(kunci, kategori, size_chart, db, atribut)
    except HTTPException as e:
        # Percobaan yang gagal juga dicatat: tanpa jejak, pertanyaan "produk X
        # sudah terbit atau belum?" hanya bisa dijawab dengan membuka Seller
        # Center satu per satu.
        await log_action(db, user=user, action="LAZADA_PUBLISH_GAGAL",
                         resource_type="lazada_produk", resource_id=kunci,
                         detail={"kunci": kunci, "status": e.status_code,
                                 "galat": str(e.detail)[:500]},
                         ip_address=get_client_ip(request))
        await db.commit()
        raise
    await log_action(db, user=user, action="LAZADA_PUBLISH",
                     resource_type="lazada_produk", resource_id=kunci,
                     detail={"kunci": kunci, "judul": hasil_akhir.get("judul"),
                             "jumlah_sku": hasil_akhir.get("jumlah_sku"),
                             "hasil_lazada": hasil_akhir.get("hasil_lazada")},
                     ip_address=get_client_ip(request))
    await db.commit()
    return hasil_akhir


async def _eksekusi_publish(kunci: str, kategori: str, size_chart: str | None,
                            db: AsyncSession, atribut: str | None = None) -> dict:
    pra = await pratinjau_publish(kunci=kunci, kategori=kategori, atribut=atribut,
                                  size_chart=size_chart, db=db)
    if pra.get("kurang"):
        raise HTTPException(
            status_code=422,
            detail=f"Data belum lengkap: {', '.join(pra['kurang'])}")

    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=400, detail="Lazada belum terhubung.")
    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()

    from services.lazada_publish import migrasi_gambar, susun_payload

    async with client:
        # Lazada menolak URL gambar non-Lazada, jadi gambar TikTok dipindahkan
        # dulu ke CDN mereka. Ini langkah terpisah dan asinkron — bukan detail
        # yang bisa dilewati.
        from services.lazada_publish import url_gambar
        asli = [u for u in (url_gambar(g) for g in (pra.get("_main_images") or []))
                if u]
        # Error dari Lazada di langkah ini TIDAK boleh lolos sebagai 500
        # polos: pesannya justru yang paling berguna, dan tanpanya kegagalan
        # migrasi tidak bisa dibedakan dari bug kita sendiri.
        try:
            gambar = await migrasi_gambar(client, asli)
        except Exception as e:
            raise HTTPException(
                status_code=502,
                detail=f"Migrasi gambar ke Lazada gagal: {str(e)[:350]}")
        if not gambar:
            raise HTTPException(
                status_code=502,
                detail=("Gambar gagal dipindahkan ke CDN Lazada, jadi listing "
                        "tidak dibuat, Lazada menolak listing tanpa gambar "
                        "miliknya sendiri."))

        # Panduan ukuran diambil dari produk Lazada yang SUDAH ada. Lazada
        # mewajibkannya, TikTok tidak menyediakannya dalam bentuk yang bisa
        # dipakai, dan mengarang nilainya berarti menerbitkan panduan ukuran
        # yang salah ke pembeli.
        tambahan = {}
        if not size_chart:
            # Panduan ukuran dirakit dari deskripsi produk sendiri lalu
            # disajikan sebagai PNG di URL publik, karena Lazada hanya
            # menerima template id atau URL gambar — dan menariknya sebagai
            # tamu tanpa token. Ukurannya tidak dikarang: sumbernya sama
            # dengan yang dibaca pembeli di TikTok, jadi tidak mungkin
            # bertentangan dengan yang sudah terbit di sana.
            publik = str(settings.PUBLIC_BASE_URL or "").rstrip("/")
            if publik:
                size_chart = f"{publik}/panduan-ukuran/{kunci}.png"
        if size_chart:
            # Gambar panduan ukuran harus ikut dipindahkan ke CDN Lazada —
            # aturan "tidak boleh URL luar" berlaku untuk semua gambar di
            # listing, bukan hanya gambar utama.
            if size_chart.startswith("http"):
                dipindah = await migrasi_gambar(client, [size_chart])
                if not dipindah:
                    # Tanpa ini, kegagalan migrasi diam-diam mengirim URL yang
                    # sudah pasti ditolak Lazada, dan galatnya menyebut URL
                    # kita sendiri — terbaca seolah gambarnya yang rusak.
                    raise HTTPException(
                        status_code=502,
                        detail=("Gambar panduan ukuran gagal dipindahkan ke CDN "
                                "Lazada. Periksa bahwa "
                                f"{size_chart} bisa dibuka publik dan "
                                "memenuhi ukuran minimum Lazada."))
                tambahan["size_chart"] = dipindah[0]
            else:
                tambahan["size_chart"] = size_chart
        try:
            if tambahan.get("size_chart"):
                raise StopIteration
            ada = await client._request("/products/get", {"limit": 1, "offset": 0})
            daftar = ((ada or {}).get("data") or {}).get("products") or []
            atr = (daftar[0].get("attributes") or {}) if daftar else {}
            # HANYA template id-nya. Mengirim `size_chart_type` bersamaan
            # membuat Lazada menolak dengan BIZ_PRODUCT_SIZE_CHART_NOT_LEGAL —
            # tipe "manual" rupanya menuntut bentuk nilai yang berbeda,
            # sementara template id saja sudah sah.
            if atr.get("size_chart"):
                tambahan["size_chart"] = atr["size_chart"]
        except StopIteration:
            pass
        except Exception as e:
            logger.warning("panduan ukuran tidak terbaca: %s", str(e)[:140])
        if not tambahan.get("size_chart"):
            raise HTTPException(
                status_code=422,
                detail=("Lazada mewajibkan panduan ukuran. Nilai dari produk "
                        "lama ditolak karena id yang dibalas saat membaca "
                        "bukan id yang diterima saat membuat. Kirim ulang "
                        "dengan `size_chart=<template id dari Seller Center>` "
                        "atau `size_chart=<URL gambar panduan ukuran>`."))

        payload = susun_payload(pra["_detail"], kategori, pra["_harga"],
                                gambar_lazada=gambar,
                                atribut_tambahan={**pra.get("atribut", {}), **tambahan})["payload_xml"]
        try:
            hasil = await client._request("/product/create",
                                          {"payload": payload},
                                          method="POST")
        except Exception as e:
            raise HTTPException(status_code=502, detail=pesan_galat(e)[:400])

    logger.info("Lazada publish: kunci=%s hasil=%s", kunci, str(hasil)[:200])
    return {
        "status": "ok",
        "kunci": kunci,
        "judul": pra.get("judul"),
        "jumlah_sku": pra.get("jumlah_sku"),
        "hasil_lazada": hasil,
        "catatan": ("Stok sengaja 0: periksa listingnya di Seller Center "
                    "Lazada, baru isi stoknya."),
    }


@router.get("/probe-unggah-gambar")
async def probe_unggah_gambar(
    db: AsyncSession = Depends(get_db),
):
    """Diagnostic — bentuk permintaan mana yang diterima Lazada untuk gambar.

    Lazada menolak listing yang memuat URL gambar non-Lazada, jadi gambar
    harus lebih dulu masuk CDN mereka. Endpoint untuk itu tidak terdokumentasi
    publik, dan menebak satu per satu lewat alur pembuatan produk mahal: tiap
    percobaan memanggil API sungguhan dan errornya tertimbun di tengah alur.

    Probe ini mencoba beberapa bentuk SEKALI masing-masing lalu melaporkan
    balasan mentahnya, supaya yang benar bisa dipilih dari bukti, bukan dari
    tebakan berulang. Tidak ada produk yang dibuat di sini.
    """
    from xml.sax.saxutils import escape as _esc
    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        return {"status": "belum_terotorisasi"}
    await db.commit()
    client = await LazadaClient.from_db(db, shop_ids[0])
    await db.commit()

    # Gambar NYATA dari katalog TikTok. Probe sebelumnya memakai URL palsu,
    # sehingga `E304 Get Response Failed` tidak bisa dibedakan antara "format
    # salah" dan "gambarnya memang tidak ada".
    from sqlalchemy import select as _s2
    from models.models import TikTokStockSnapshot as _TS
    from services.tiktok_client import TikTokClient as _TC
    from services.tiktok_sync import get_connected_shop_ids as _tt_shops

    pid = (await db.execute(
        _s2(_TS.tiktok_product_id).where(_TS.status == "ACTIVATE").limit(1)
    )).scalar_one_or_none()
    contoh = ""
    if pid:
        tt_shops = await _tt_shops(db)
        if tt_shops:
            tc = await _TC.from_db(db, tt_shops[0])
            await db.commit()
            async with tc:
                det = await tc._get(f"/product/202309/products/{pid}", {})
            from services.lazada_publish import url_gambar as _ug
            for g in (det.get("main_images") or []):
                u = _ug(g)
                if u:
                    contoh = u
                    break
    if not contoh:
        return {"status": "tidak_ada_gambar_contoh"}
    kandidat = [
        # URL gambar TikTok memuat query param dengan `&`. Tanpa di-escape,
        # XML-nya rusak dan Lazada membalas `E005 Invalid Request Format` —
        # yang terbaca seolah formatnya yang salah, padahal strukturnya benar.
        # Itu sebabnya URL palsu (tanpa `&`) tadi lolos sampai E304.
        ("migrate · XML Image/Url (escaped)", "/image/migrate", "POST",
         {"payload": "<Request><Image><Url>" + _esc(contoh)
                     + "</Url></Image></Request>"}),
        ("migrate · XML Images/Image (escaped)", "/image/migrate", "POST",
         {"payload": "<Request><Images><Image>" + _esc(contoh)
                     + "</Image></Images></Request>"}),
        ("migrate · XML Image/Url (mentah)", "/image/migrate", "POST",
         {"payload": f"<Request><Image><Url>{contoh}</Url></Image></Request>"}),
        ("migrate · JSON images", "/image/migrate", "POST",
         {"payload": '{"images":["%s"]}' % contoh}),
        ("migrate · param images", "/image/migrate", "POST",
         {"images": contoh}),
        ("images/migrate jamak", "/images/migrate", "POST",
         {"payload": '{"images":["%s"]}' % contoh}),
        ("image/upload", "/image/upload", "POST", {"image": contoh}),
    ]

    hasil = []
    batch_id = None
    async with client:
        for nama, path, metode, params in kandidat:
            try:
                d = await client._request(path, params, method=metode)
                hasil.append({"nama": nama, "path": path, "status": "HIDUP",
                              "balasan": str(d)[:300]})
                b = ((d or {}).get("data") or {}).get("batch_id") or (d or {}).get("batch_id")
                if b and not batch_id:
                    batch_id = b
            except Exception as e:
                hasil.append({"nama": nama, "path": path, "status": "gagal",
                              "error": pesan_galat(e)[:220]})

        # Migrasi berjalan asinkron, jadi hasilnya diambil terpisah. Nama
        # endpoint itu yang belum diketahui — diuji di sini dengan batch_id
        # SUNGGUHAN, bukan ditebak di tengah alur pembuatan produk.
        if batch_id:
            import asyncio as _aio
            await _aio.sleep(4)
            for jalur in ("/images/response", "/image/response",
                          "/images/migrate/response"):
                try:
                    d = await client._request(jalur, {"batch_id": batch_id})
                    hasil.append({"nama": f"hasil via {jalur}", "path": jalur,
                                  "status": "HIDUP", "balasan": str(d)[:400]})
                except Exception as e:
                    hasil.append({"nama": f"hasil via {jalur}", "path": jalur,
                                  "status": "gagal", "error": pesan_galat(e)[:200]})

    hidup = [h for h in hasil if h["status"] == "HIDUP"]
    return {"status": "ok", "hidup": len(hidup), "dicoba": len(hasil),
            "hasil": hasil,
            "catatan": ("Bentuk yang HIDUP (atau errornya berbeda dari "
                        "'Invalid Request Format') adalah yang benar.")}
