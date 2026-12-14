"""
Rasio settlement REALISASI per tingkat komisi affiliate.

Merakit settlement dari komponen fee selalu meleset: ia melewatkan subsidi
platform yang benar-benar cair, sehingga laba terbaca terlalu rendah dan harga
rekomendasi terlalu tinggi. Aturannya sama dengan `laba_kotor` di CLAUDE.md —
**anchor ke `settlement_amount`, jangan dirakit ulang dari komponen**.

Dipakai bersama oleh Kalkulator Harga (`/analysis/fee-defaults`) dan mesin
Peluang supaya keduanya tidak pernah memberi angka yang berbeda.
"""
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# Di bawah ini satu order aneh (harga bocor, retur sebagian) sudah cukup
# menggeser rata-ratanya, jadi bucketnya tidak dipercaya.
MIN_SAMPEL = 10


async def rasio_settlement(db: AsyncSession, marketplace: str,
                           bulan: list[str]) -> list[dict]:
    """Rasio settlement per bucket komisi affiliate, dari order yang LUNAS.

    Order `belum_turun` ber-settlement 0; ikut dihitung, mereka menyeret
    rasionya ke bawah sebanding porsinya, bukan mencerminkan struktur fee.
    """
    if not bulan:
        return []
    rows = (await db.execute(text("""
        with b as (
          select net_sales,
                 settlement_amount,
                 round(-affiliate_commission / net_sales * 100) as aff
          from clean_sales
          where marketplace = :mp
            and is_fake_order = false
            and net_sales > 0
            and settlement_amount > 0
            and bulan = any(:bulan)
        )
        select case when aff <= 2 then 0
                    when aff < 13 then 10
                    when aff < 18 then 15
                    else 20 end                              as aff,
               count(*)                                      as n,
               sum(settlement_amount) / sum(net_sales) * 100 as settle_pct
        from b
        group by 1
        order by 1
    """), {"mp": marketplace, "bulan": bulan})).all()
    return [
        {"aff": int(r.aff), "n": int(r.n), "settle_pct": round(float(r.settle_pct), 2)}
        for r in rows
    ]


def pilih_rasio(rows: list[dict], aff_pct: float) -> float | None:
    """Rasio untuk tingkat komisi tertentu, dari bucket terdekat yang cukup data.

    Seri dimenangkan komisi yang lebih tinggi — tebakan yang lebih konservatif. Tanpa bucket yang cukup
    tetapi total sampel cukup: rasio bucket terendah.
    """
    layak = [r for r in rows if r["n"] >= MIN_SAMPEL]
    if not layak:
        # Low-volume store (Shopee: 14 settled orders in 3 months, split 6/8 — 26 Nov 2026): no bucket
        # is trustworthy alone, but together they are. Take the LOWEST bucket ratio — the conservative
        # guess (higher breakeven price), never an average that a cheap bucket could pull up.
        if sum(r["n"] for r in rows) >= MIN_SAMPEL:
            return min(r["settle_pct"] for r in rows) / 100.0
        return None
    best = min(layak, key=lambda r: (abs(r["aff"] - aff_pct), -r["aff"]))
    return best["settle_pct"] / 100.0


async def bulan_terakhir(db: AsyncSession, marketplace: str, n: int = 3) -> list[str]:
    """`n` bulan terakhir yang ada datanya.

    Bulan berjalan sendirian terlalu tipis — baru terisi sebagian, jadi rasionya
    goyah tiap kali ada order masuk.
    """
    rows = (await db.execute(text("""
        select distinct bulan from clean_sales
        where marketplace = :mp and is_fake_order = false and net_sales > 0
        order by bulan desc limit :n
    """), {"mp": marketplace, "n": n})).all()
    return [r[0] for r in rows]
