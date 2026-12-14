"""Prakiraan arus kas: uang masuk per minggu dari pesanan yang belum cair,
dikurangi pengeluaran rutin.

Semua angka diturunkan dari realisasi, bukan tebakan tetap:
- rasio settlement/net_sales dan jeda bayar-ke-cair per marketplace dari order LUNAS,
- peluang pesanan terbuka benar-benar cair per marketplace x COD dari order yang sudah final.
Saldo rekening tidak diketahui sistem, jadi yang dihitung hanya arus (masuk - keluar).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import CleanSales, RecurringExpense
from services.status_pesanan import STATUS_BUCKET

MINGGU = 4  # p90 jeda cair ~12 hari: lewat 2-3 minggu hanya penjualan baru yang belum ada
MIN_SAMPEL = 30
# Shopee/Lazada sell far less than TikTok; a median lag from 10 settled orders is still better than
# leaving the channel out of the forecast entirely. Flagged as small sample in `asumsi`.
MIN_SAMPEL_JEDA = 10
# Pesanan yang lewat jauh dari perkiraan cair bukan "sebentar lagi masuk": biasanya
# income belum diunggah / sengketa. Dilaporkan terpisah, tidak masuk prakiraan.
BATAS_TERLAMBAT_HARI = 14
RIWAYAT_HARI = 120
_REF = func.coalesce(CleanSales.paid_time, CleanSales.created_at)
_COD = func.coalesce(CleanSales.payment_method, "").ilike("%cash on%") | \
       func.coalesce(CleanSales.payment_method, "").ilike("%cod%") | \
       func.coalesce(CleanSales.payment_method, "").ilike("%bayar di tempat%")


async def _jeda_dan_rasio(db: AsyncSession) -> dict[str, dict]:
    rows = (await db.execute(text("""
        select marketplace,
               count(*) as n,
               percentile_cont(0.5) within group (order by lag) as p50,
               percentile_cont(0.9) within group (order by lag) as p90,
               sum(settlement_amount) / nullif(sum(net_sales), 0) as rasio
        from (
          select marketplace, net_sales, settlement_amount,
                 extract(epoch from settled_time - coalesce(paid_time, created_at)) / 86400 as lag
          from clean_sales
          where settlement_status = 'lunas' and is_fake_order = false
            and net_sales > 0 and settlement_amount > 0
            and settled_time is not null
            and settled_time >= now() - make_interval(days => :h)
        ) s
        where lag between 0 and 90
        group by marketplace
    """), {"h": RIWAYAT_HARI})).all()
    return {r.marketplace: {"n": int(r.n), "jeda_hari": float(r.p50), "p90": float(r.p90), "rasio": float(r.rasio),
                            "sampel_kecil": r.n < MIN_SAMPEL}
            for r in rows if r.n >= MIN_SAMPEL_JEDA}


async def _peluang_cair(db: AsyncSession) -> dict[tuple[str, bool], float]:
    batas = datetime.now(timezone.utc) - timedelta(days=90)
    rows = (await db.execute(
        select(CleanSales.marketplace, _COD.label("cod"), STATUS_BUCKET.label("b"),
               func.count().label("n"))
        .where(CleanSales.is_fake_order.is_(False), _REF >= batas)
        .group_by(CleanSales.marketplace, "cod", "b")
    )).all()
    agg: dict[tuple[str, bool], list[int]] = defaultdict(lambda: [0, 0])
    for r in rows:
        k = (r.marketplace, bool(r.cod))
        if r.b == "selesai":
            agg[k][0] += r.n
        elif r.b in ("dibatalkan", "retur"):
            agg[k][1] += r.n
    return {k: v[0] / (v[0] + v[1]) for k, v in agg.items() if v[0] + v[1] >= MIN_SAMPEL}


async def _paket_per_qty_28_hari(db: AsyncSession) -> dict[int, int]:
    rows = (await db.execute(text("""
        select qty, count(*) as n from (
            select marketplace, order_id, sum(quantity) as qty from clean_sales
            where shipped_time >= now() - interval '28 days'
            group by marketplace, order_id
        ) p group by qty"""))).all()
    return {int(r.qty or 1): int(r.n) for r in rows}


async def _pengeluaran(db: AsyncSession, awal: date) -> tuple[list[float], float]:
    """Pengeluaran rutin per minggu (berdasar tanggal potong) + total yang tak bertanggal.
    Kemasan per paket (nominal = harga per kantong) diprakirakan dari paket terkirim 28 hari terakhir,
    dibagi rata per minggu; bukan biaya tetap tanpa tanggal."""
    from services.biaya_kemasan import biaya, cocok
    items = (await db.execute(
        select(RecurringExpense).where(RecurringExpense.aktif.is_(True))
    )).scalars().all()
    per_minggu = [0.0] * MINGGU
    tanpa_tanggal = 0.0
    paket = None
    for e in items:
        if e.dasar == "per_paket":
            if paket is None:
                paket = await _paket_per_qty_28_hari(db)
            n = sum(v for q, v in paket.items() if cocok(q, e.qty_min, e.qty_max))
            mingguan = biaya(n, float(e.harga_pak or 0), int(e.isi_pak or 1), float(e.rusak_pct or 0)) / 4
            per_minggu = [x + mingguan for x in per_minggu]
            continue
        nominal = float(e.nominal or 0)
        if not e.tanggal_potong:
            tanpa_tanggal += nominal
            continue
        for i in range(MINGGU):
            for d in range(7):
                tgl = awal + timedelta(days=i * 7 + d)
                if tgl.day == min(e.tanggal_potong, 28):
                    per_minggu[i] += nominal
    return per_minggu, tanpa_tanggal


async def prakiraan(db: AsyncSession, hari_ini: date | None = None) -> dict:
    awal = hari_ini or datetime.now(timezone.utc).date()
    jeda = await _jeda_dan_rasio(db)
    peluang = await _peluang_cair(db)

    rows = (await db.execute(
        select(CleanSales.marketplace, _COD.label("cod"), STATUS_BUCKET.label("b"),
               func.date(_REF).label("tgl"), func.sum(CleanSales.net_sales).label("ns"),
               func.count().label("n"))
        .where(CleanSales.is_fake_order.is_(False),
               CleanSales.settlement_status == "belum_turun")
        .group_by(CleanSales.marketplace, "cod", "b", "tgl")
    )).all()

    masuk = [defaultdict(float) for _ in range(MINGGU)]
    terlambat = defaultdict(float)
    macet = defaultdict(float)
    di_luar = defaultdict(float)
    dilewati: dict[str, float] = defaultdict(float)
    # Older than the history window = never going to settle on its own (e.g. order export uploaded
    # without its income file). Not money on the way; reported apart so it doesn't swamp "macet".
    data_lama: dict[str, dict] = defaultdict(lambda: {"n": 0, "net_sales": 0.0, "bulan": set()})
    batas_lama = awal - timedelta(days=RIWAYAT_HARI)
    for r in rows:
        if r.b not in ("diproses", "dikirim", "selesai") or not r.ns or r.tgl is None:
            continue
        if r.tgl < batas_lama:
            d = data_lama[r.marketplace]
            d["n"] += int(r.n)
            d["net_sales"] += float(r.ns)
            d["bulan"].add(r.tgl.strftime("%Y-%m"))
            continue
        j = jeda.get(r.marketplace)
        if not j:
            dilewati[r.marketplace] += float(r.ns)
            continue
        p = 1.0 if r.b == "selesai" else peluang.get((r.marketplace, bool(r.cod)), 0.6)
        nilai = float(r.ns) * j["rasio"] * p
        tgl_cair = r.tgl + timedelta(days=round(j["jeda_hari"]))
        if tgl_cair < awal - timedelta(days=BATAS_TERLAMBAT_HARI):
            macet[r.marketplace] += nilai
            continue
        if tgl_cair < awal:
            terlambat[r.marketplace] += nilai
            masuk[0][r.marketplace] += nilai / 2
            masuk[1][r.marketplace] += nilai / 2
            continue
        idx = (tgl_cair - awal).days // 7
        if idx >= MINGGU:
            di_luar[r.marketplace] += nilai
        else:
            masuk[idx][r.marketplace] += nilai

    keluar, tanpa_tanggal = await _pengeluaran(db, awal)
    minggu = []
    for i in range(MINGGU):
        total_masuk = sum(masuk[i].values())
        minggu.append({
            "mulai": (awal + timedelta(days=i * 7)).isoformat(),
            "selesai": (awal + timedelta(days=i * 7 + 6)).isoformat(),
            "masuk": round(total_masuk),
            "masuk_per_marketplace": {k: round(v) for k, v in masuk[i].items()},
            "keluar_rutin": round(keluar[i]),
            "arus_bersih": round(total_masuk - keluar[i]),
        })
    return {
        "minggu": minggu,
        "terlambat_per_marketplace": {k: round(v) for k, v in terlambat.items()},
        "macet_per_marketplace": {k: round(v) for k, v in macet.items()},
        "di_luar_jangkauan": {k: round(v) for k, v in di_luar.items()},
        "pengeluaran_tanpa_tanggal": round(tanpa_tanggal),
        "data_lama_tanpa_cair": {k: {"n": v["n"], "net_sales": round(v["net_sales"]), "bulan": sorted(v["bulan"])}
                                 for k, v in data_lama.items()},
        "asumsi": {
            "jeda_hari_dan_rasio": {k: {**v, "jeda_hari": round(v["jeda_hari"], 1), "p90": round(v["p90"], 1),
                                        "rasio": round(v["rasio"], 3)} for k, v in jeda.items()},
            "peluang_cair": {f"{k[0]}{'/cod' if k[1] else ''}": round(v, 3)
                             for k, v in peluang.items()},
            "net_sales_tanpa_data": {k: round(v) for k, v in dilewati.items()},
        },
    }
