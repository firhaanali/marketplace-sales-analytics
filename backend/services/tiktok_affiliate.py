from __future__ import annotations

import math

import json
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy import select

from config.logging_config import get_logger
from config.settings import settings
from models.models import OAuthToken
from services.tiktok_affiliate_probe import SAFE_ID, SEARCHES
from services.tiktok_client import _sign

logger = get_logger(__name__)


# Only fields established by the A1 live probe and the TikTok documentation.
# LIST = list of scalars (capped). Creator avatar, categories and follower demographics are
# public marketplace info TikTok shows sellers too; open_id & region stay out.
LIST = "list"
FIELDS = {
    "kolaborasi": {
        "id": None, "status": None, "content_creator_count": None, "showcase_creator_count": None,
        "current_commission": {"rate": None, "start_time": None, "end_time": None},
        "product": {"id": None, "title": None, "status": None, "inventory": None, "main_image_url": None,
                    "original_price": {"currency": None, "minimum_amount": None, "maximum_amount": None}},
    },
    "kreator": {
        "nickname": None, "username": None, "follower_count": None,
        "avg_ec_live_uv": None, "avg_ec_video_view_count": None,
        "gmv": {"amount": None, "currency": None},
        "live_gmv": {"amount": None, "currency": None},
        "video_gmv": {"amount": None, "currency": None},
        "gmv_range": {"currency": None, "formatted_range": None, "minimum_amount": None},
        "creator_profile": {"creator_level": None},
        "avatar": {"url": None},
        "category_ids": LIST,
        "top_follower_demographics": {"age_ranges": LIST,
                                      "major_gender": {"gender": None, "percentage": None}},
    },
    "sampel": {
        "id": None, "status": None, "order_id": None, "commission_rate": None,
        "available_quantity": None, "approve_expiration_time": None, "is_approvable": None,
        "creator": {"nickname": None, "username": None, "avatar_url": None,
                    "follower_count": None, "content_count": None,
                    "ec_video_view": None, "fulfillment_percentage": None,
                    "gmv": {"amount": None, "currency": None}},
        "product": {"id": None, "sku_id": None, "sku_name": None, "title": None, "sku_image_url": None},
    },
}
INDEX = {"kolaborasi": 0, "kreator": 1, "sampel": 2}


def _safe_fields(record, fields):
    if not isinstance(record, dict):
        return {}
    cleaned = {}
    for key, rule in fields.items():
        value = record.get(key)
        if rule is None and isinstance(value, (str, int, float, bool)):
            cleaned[key] = value
        elif rule == LIST and isinstance(value, list):
            items = [v for v in value if isinstance(v, (str, int, float))][:20]
            if items:
                cleaned[key] = items
        elif isinstance(rule, dict) and isinstance(value, dict):
            nested = _safe_fields(value, rule)
            if nested:
                cleaned[key] = nested
    return cleaned


def _safe_record(kind, record):
    return _safe_fields(record, FIELDS[kind])


# Saran beri/tolak sampel. Pemenuhan = % sampel yang benar-benar dibuatkan konten oleh kreator itu —
# sinyal terkuat karena sampel = barang + ongkir yang hilang bila tak jadi konten.
PEMENUHAN_BAIK, PEMENUHAN_BURUK = 80, 50
GMV_BAIK, GMV_RENDAH = 1_000_000, 500_000          # Rupiah (GMV kreator di sampel bermata uang IDR)
PENGIKUT_KECIL = 1_000


STOK_SAMPEL_MIN = 3                                  # do not give away the last units
MIN_TERJUAL_KITA = 2                                 # pcs of OUR products via content = proven for us
# A creator who never sold for us gets no sample that needs more than this many pcs to pay back. Dec 2026:
# video-only creators sold 2–6 pcs each in 60 days, 99% of the top creator's pcs came from LIVE, and the rule
# said "beri" to a 154-views-per-video creator whose Edelweis sample needed 26 pcs.
IMPAS_MAKS_BELUM_TERBUKTI = 10


def rasio_komisi(v) -> float | None:
    """TikTok commission_rate in any of its encodings (0.1, 10, 1000) -> fraction."""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x / 10000 if x > 100 else x / 100 if x > 1 else x


def impas_pcs(hpp: float | None, harga: float | None, fee: float, komisi: float | None) -> int | None:
    """Pcs the creator must sell for the sample (its HPP) to pay for itself. 0 = never (no margin)."""
    if not hpp or not harga:
        return None
    margin = harga * (1 - fee - (komisi or 0)) - hpp
    return 0 if margin <= 0 else math.ceil(hpp / margin)


def saran_sampel(item: dict, konteks: dict | None = None) -> dict:
    c = item.get("creator") or {}
    k = konteks or {}
    def _f(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    rp = lambda x: f"Rp{x:,.0f}".replace(",", ".")  # noqa: E731
    penuh = _f(c.get("fulfillment_percentage"))
    gmv = _f((c.get("gmv") or {}).get("amount")) if (c.get("gmv") or {}).get("currency", "IDR") == "IDR" else None
    pengikut = c.get("follower_count") or 0
    alasan, plus, minus = [], 0, 0
    terjual = k.get("terjual_kita") or 0
    if terjual >= MIN_TERJUAL_KITA:
        plus += 2
        alasan.append(f"Sudah menjual produk kita {terjual} pcs (60 hari)")
    live = k.get("live_pct")
    if live is not None and live >= 50:
        plus += 1
        alasan.append(f"Jualan lewat LIVE ({live:.0f}% dari {k.get('live_sumber') or 'penjualannya'})")
    elif live is not None and live < 10:
        alasan.append(f"Hampir tidak jualan lewat LIVE ({live:.0f}%)")
    if penuh is None:
        alasan.append("Pemenuhan belum diketahui")
    elif penuh >= PEMENUHAN_BAIK:
        plus += 2
        alasan.append(f"Pemenuhan {penuh:.0f}%, hampir selalu membuat konten")
    elif penuh < PEMENUHAN_BURUK:
        minus += 2
        alasan.append(f"Pemenuhan {penuh:.0f}%, sering tidak membuat konten")
    else:
        alasan.append(f"Pemenuhan {penuh:.0f}%, kadang tidak membuat konten")
    if gmv is not None:
        if gmv >= GMV_BAIK:
            plus += 1
            alasan.append("Sudah terbukti menjual (GMV ≥ Rp 1 jt)")
        elif gmv < GMV_RENDAH and terjual < MIN_TERJUAL_KITA:
            minus += 1
            alasan.append("Penjualan kreator masih kecil (GMV < Rp 500 rb)")
    if pengikut < PENGIKUT_KECIL:
        alasan.append(f"Pengikut kecil ({pengikut:,})".replace(",", "."))
        if (gmv is None or gmv < GMV_BAIK) and terjual < MIN_TERJUAL_KITA:
            minus += 1
    stok = k.get("stok")
    if stok is not None and stok <= STOK_SAMPEL_MIN:
        minus += 2
        alasan.append(f"Stok varian ini tinggal {stok}, jangan habis untuk sampel")
    tayang = _f(c.get("ec_video_view"))
    if tayang is not None:
        alasan.append(f"Rata-rata tayangan video jualannya {tayang:,.0f}".replace(",", "."))
    if k.get("produk_pcs_30") is not None:
        alasan.append(f"Produk ini terjual {k['produk_pcs_30']} pcs di TikTok 30 hari terakhir")
    impas = k.get("impas_pcs")
    if impas == 0:
        minus += 2
        alasan.append("Produk tidak menyisakan margin setelah fee & komisi, sampel tidak akan balik modal")
    elif impas is not None:
        alasan.append(f"Biaya sampel ±{rp(k['hpp'])} (+ongkir); balik modal bila kreator menjual ≥{impas} pcs")
    berat = impas is not None and impas > IMPAS_MAKS_BELUM_TERBUKTI and terjual < MIN_TERJUAL_KITA
    if berat:
        alasan.append(f"Belum pernah menjual produk kita, padahal perlu ≥{impas} pcs untuk balik modal. Biarkan "
                      f"promosi lewat tautan dulu; kirim sampel setelah terjual minimal {MIN_TERJUAL_KITA} pcs")
    if minus - plus >= 2 or impas == 0 or berat:      # no margin, or a payback an unproven creator won't reach
        keputusan = "tolak"
    elif (plus >= 3 or (plus >= 2 and minus == 0)) and not (stok is not None and stok <= STOK_SAMPEL_MIN):
        keputusan = "beri"
    else:
        keputusan = "pertimbangkan"
    return {"keputusan": keputusan, "alasan": alasan}


async def perkaya_sampel(db, rows: list[dict]) -> None:
    from sqlalchemy import text
    from services.kreator_undangan import ekonomi_produk
    from services.tiktok_affiliate_pesanan import muat as muat_penjualan
    try:
        jual = {k["username"].lower(): k for k in (await muat_penjualan(db, 60)).get("kreator") or []}
        nama = [str((r.get("creator") or {}).get("username") or "").lower() for r in rows]
        profil = {x.username.lower(): x for x in (await db.execute(text(
            "select username, gmv, gmv_live from kreator_kandidat where lower(username) = any(:u)"),
            {"u": [n for n in nama if n]})).all()}
        ekonomi, fee, _ = await ekonomi_produk(db)
        pids = list({str((r.get("product") or {}).get("id") or "") for r in rows} - {""})
        sku_ids = list({str((r.get("product") or {}).get("sku_id") or "") for r in rows} - {""})
        stok_sku = {x.sid: int(x.stok or 0) for x in (await db.execute(text(
            "select tiktok_sku_id sid, stock_qty stok from tiktok_stock_snapshot where tiktok_sku_id = any(:s)"),
            {"s": sku_ids})).all()}
        laku = {x.pid: int(x.pcs) for x in (await db.execute(text("""
            select s.tiktok_product_id pid, coalesce(sum(c.quantity), 0) pcs
            from (select distinct tiktok_product_id, lower(seller_sku) sku from tiktok_stock_snapshot
                  where tiktok_product_id = any(:p)) s
            left join clean_sales c on lower(c.seller_sku) = s.sku and c.marketplace = 'tiktok'
                 and c.is_fake_order is not true and c.cancelled_time is null
                 and coalesce(c.paid_time, c.created_at) >= now() - interval '30 days'
            group by 1"""), {"p": pids})).all()}
    except Exception as e:  # noqa: BLE001
        logger.warning("Konteks sampel gagal: %s", str(e)[:200])
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return
    for r, u in zip(rows, nama):
        j = jual.get(u) or {}
        jenis = j.get("jenis") or {}
        konten = sum(q for t, q in jenis.items() if str(t).upper() != "LINKSHARE")
        live_pct, sumber = None, None
        if konten:
            live_pct, sumber = jenis.get("LIVE", 0) / konten * 100, "penjualan produk kita"
        elif u in profil and float(profil[u].gmv or 0) > 0:
            live_pct, sumber = float(profil[u].gmv_live or 0) / float(profil[u].gmv) * 100, "GMV kreator"
        pid = str((r.get("product") or {}).get("id") or "")
        e = ekonomi.get(pid) or {}
        konteks = {"terjual_kita": konten, "live_pct": round(live_pct) if live_pct is not None else None,
                   "live_sumber": sumber, "produk_pcs_30": laku.get(pid),
                   # The requested colour/size is what leaves the shelf, not the product total.
                   "stok": stok_sku.get(str((r.get("product") or {}).get("sku_id") or ""), e.get("stok")),
                   "stok_produk": e.get("stok"),
                   "hpp": e.get("hpp"), "harga": e.get("harga"),
                   "impas_pcs": impas_pcs(e.get("hpp"), e.get("harga"), fee, rasio_komisi(r.get("commission_rate")))}
        r["konteks"] = konteks
        r["saran"] = saran_sampel(r, konteks)


_kategori: dict = {"t": 0.0, "nama": {}}


async def _nama_kategori(db, shop_id: str) -> dict[str, str]:
    if time.time() - _kategori["t"] < 86400 and _kategori["nama"]:
        return _kategori["nama"]
    from services.tiktok_client import TikTokClient
    try:
        client = await TikTokClient.from_db(db, shop_id)
        async with client:
            data = await client._get("/product/202309/categories", {})
        nama = {str(c.get("id")): c.get("local_name") for c in data.get("categories") or []
                if c.get("id") and c.get("local_name")}
    except Exception:  # noqa: BLE001 — nama kategori pelengkap; kreator tetap tampil tanpa itu
        return {}
    _kategori.update(t=time.time(), nama=nama)
    return nama


async def cari(db, kind: str, page_token: str, page_size: int, search_key: str = "",
               filter_body: dict | None = None, dengan_id: bool = False, perkaya: bool = True):
    response = {"diambil_pada": datetime.now(timezone.utc).isoformat(), "status": "belum_terotorisasi",
                "kode_api": None, "request_id": None, "total_count": None,
                "halaman_berikutnya": None, "search_key": None, "data": []}
    rows = (await db.execute(select(OAuthToken).where(
        OAuthToken.marketplace == "tiktok", OAuthToken.is_active == True,  # noqa: E712
        OAuthToken.expires_at > datetime.now(timezone.utc),
    ).limit(2))).scalars().all()
    if len(rows) != 1:
        return response
    token = rows[0]
    if not token.shop_cipher or not token.access_token or not settings.TIKTOK_APP_KEY or not settings.TIKTOK_APP_SECRET:
        return response

    _, path, _, _, items_key = SEARCHES[INDEX[kind]]
    isi = dict(filter_body or {})
    if kind == "kreator" and search_key:
        isi["search_key"] = search_key
    body = json.dumps(isi, separators=(",", ":"))
    params = {"_path": path, "app_key": settings.TIKTOK_APP_KEY,
              "timestamp": str(int(time.time())), "shop_cipher": token.shop_cipher, "page_size": page_size}
    if page_token:
        params["page_token"] = page_token
    params["sign"] = _sign(params, settings.TIKTOK_APP_SECRET, body)
    params.pop("_path")
    try:
        async with httpx.AsyncClient(base_url=settings.TIKTOK_API_BASE, timeout=15,
                                     headers={"content-type": "application/json", "x-tts-access-token": token.access_token}) as client:
            result = await client.post(path, params=params, content=body)
        try:
            payload = result.json()
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        code = payload.get("code")
        if type(code) is int or (isinstance(code, str) and code.isdigit() and len(code) <= 12):
            response["kode_api"] = code
        if filter_body is not None and isinstance(payload.get("message"), str):
            response["pesan_api"] = payload["message"][:300]
        request_id = payload.get("request_id")
        if isinstance(request_id, str) and SAFE_ID.fullmatch(request_id):
            response["request_id"] = request_id
        if result.status_code == 429 or str(code) == "36009002":
            response["status"] = "dibatasi"
        elif result.status_code in (401, 403) or str(code) in ("105001", "105005"):
            response["status"] = "izin_ditolak"
        elif result.status_code in (400, 422):
            response["status"] = "request_tidak_valid"
        elif result.status_code >= 400 or code not in (0, "0"):
            response["status"] = "gagal"
        else:
            data = payload.get("data")
            records = data.get(items_key) if isinstance(data, dict) else None
            if not isinstance(records, list):
                response["status"] = "gagal"
                return response
            response["status"] = "sukses" if records else "kosong"
            response["data"] = [_safe_record(kind, item) for item in records]
            if dengan_id and kind == "kreator":
                # Hanya untuk pengumpul di server (undangan butuh ID ini);
                # jalur ke frontend tidak pernah memintanya.
                for bersih, mentah in zip(response["data"], records):
                    if isinstance(mentah, dict) and mentah.get("creator_open_id"):
                        bersih["creator_open_id"] = str(mentah["creator_open_id"])
            if records and not any(response["data"]):
                response["status"] = "field_tak_dikenal"
                response["data"] = []
            total = data.get("total_count")
            if type(total) is int and total >= 0:
                response["total_count"] = total
            if kind == "kreator" and isinstance(data.get("search_key"), str):
                response["search_key"] = data["search_key"]
            if kind == "sampel":
                for r in response["data"]:
                    r["saran"] = saran_sampel(r)
                if perkaya:
                    await perkaya_sampel(db, response["data"])
            if kind == "kreator" and any(r.get("category_ids") for r in response["data"]):
                nama = await _nama_kategori(db, token.shop_id)
                for r in response["data"]:
                    kat = [nama[str(i)] for i in r.get("category_ids") or [] if str(i) in nama]
                    if kat:
                        r["kategori"] = kat
            next_token = data.get("next_page_token")
            if isinstance(next_token, str):
                response["halaman_berikutnya"] = next_token
    except httpx.TimeoutException:
        response["status"] = "timeout"
    except httpx.HTTPError:
        response["status"] = "gagal"
    return response


KEPUTUSAN = {"beri": "Saran: beri sampel", "tolak": "Saran: tolak", "pertimbangkan": "Saran: pertimbangkan dulu"}


def teks_sampel(rows: list[dict]) -> str:
    """Owner email for new sample requests: who asks for what, the advice and its top reasons, the deadline."""
    from services.teks_id import tanggal
    from services.sku_baru import nama_produk

    isi = [f"Ada {len(rows)} permintaan sampel baru di TikTok:" if len(rows) > 1 else "Ada permintaan sampel baru di TikTok:"]
    for r in rows:
        c, p = r.get("creator") or {}, r.get("product") or {}
        siapa = c.get("username") or c.get("nickname") or "kreator"
        barang = nama_produk(p.get("title"), None) + (f" ({p['sku_name']})" if p.get("sku_name") else "")
        saran = r.get("saran") or {}
        isi.append("")
        isi.append(f"{siapa} minta {barang}. {KEPUTUSAN.get(saran.get('keputusan'), 'Saran: pertimbangkan dulu')}.")
        isi += [f"- {a}" for a in (saran.get("alasan") or [])[:4]]
        batas = r.get("approve_expiration_time")
        if isinstance(batas, (int, float)) and batas > 0:
            isi.append(f"Putuskan sebelum {tanggal(datetime.fromtimestamp(batas, timezone.utc), jam=True)}.")
    return "\n".join(isi)


async def kabari_sampel(db) -> list[str]:
    """Email + push once per new PENDING sample request, with the same advice the Affiliate page shows.
    The heavier context (sales, stock, break-even) is loaded only when a request has not been told yet."""
    from sqlalchemy import bindparam, text
    from services.warta import peringatan

    r = await cari(db, "sampel", "", 20, filter_body={"status": "PENDING"}, perkaya=False)
    if r["status"] not in ("sukses", "kosong"):
        logger.warning("Kabar sampel: daftar tidak terbaca (%s)", r["status"])
        return []
    rows = [x for x in r["data"] if x.get("id") and x.get("status") == "PENDING"]
    if not rows:
        return []
    kunci = {x["id"]: f"warta:sampel_tiktok:{x['id']}" for x in rows}
    sudah = set((await db.execute(
        text("select kunci from push_state where kunci in :k").bindparams(bindparam("k", expanding=True)),
        {"k": list(kunci.values())})).scalars())
    baru = [x for x in rows if kunci[x["id"]] not in sudah]
    if not baru:
        return []
    await perkaya_sampel(db, baru)
    if not await peringatan("Permintaan sampel TikTok", teks_sampel(baru), url="/affiliate?tab=sampel"):
        return []
    hari = datetime.now(timezone.utc).date().isoformat()
    for x in baru:
        await db.execute(text(
            "INSERT INTO push_state (kunci, nilai, diubah_at) VALUES (:k, :v, now()) ON CONFLICT (kunci) DO NOTHING"),
            {"k": kunci[x["id"]], "v": hari})
    await db.commit()
    return [x["id"] for x in baru]
