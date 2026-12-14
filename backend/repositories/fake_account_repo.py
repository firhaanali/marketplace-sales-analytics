import pandas as pd
from sqlalchemy import select, update, distinct
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import CleanSales, FakeAccount


async def propagate_fake_by_user_id(
    db: AsyncSession,
    marketplace: str | None = None,
) -> int:
    """Setelah pattern-match menandai sebagian baris fake (biasanya yang punya
    masked username dari upload manual), propagasi flag ke SEMUA baris yang
    punya buyer_user_id sama — termasuk baris hasil API sync yang tadinya
    tidak match karena buyer_username-nya hanya user_id numerik.

    Inilah jembatan antara data manual (kaya username readable) dengan data API
    (hanya kasih user_id terenkripsi).
    """
    q = select(distinct(CleanSales.buyer_user_id)).where(
        CleanSales.is_fake_order == True,
        CleanSales.buyer_user_id.isnot(None),
    )
    if marketplace:
        q = q.where(CleanSales.marketplace == marketplace)
    fake_uids = (await db.execute(q)).scalars().all()
    fake_uids = [u for u in fake_uids if u]
    if not fake_uids:
        return 0

    upd = update(CleanSales).where(
        CleanSales.buyer_user_id.in_(fake_uids),
        CleanSales.is_fake_order == False,
    )
    if marketplace:
        upd = upd.where(CleanSales.marketplace == marketplace)
    result = await db.execute(upd.values(is_fake_order=True))
    return result.rowcount


async def get_active_fake_patterns(
    db: AsyncSession,
    marketplace: str,
) -> list[str]:
    rows = (
        await db.execute(
            select(FakeAccount.pola_username).where(
                FakeAccount.aktif == True,
                FakeAccount.marketplace.in_([marketplace, "all"]),
            )
        )
    ).scalars().all()

    return [str(x).strip() for x in rows if x]


def apply_fake_flags_df(
    df: pd.DataFrame,
    fake_patterns: list[str],
) -> pd.DataFrame:
    df = df.copy()

    if "buyer_username" not in df.columns:
        df["is_fake_order"] = False
        return df

    if not fake_patterns:
        df["is_fake_order"] = False
        return df

    normalized_patterns = {p.casefold() for p in fake_patterns}

    usernames = (
        df["buyer_username"]
        .fillna("")
        .astype(str)
        .str.strip()
        .str.casefold()
    )

    df["is_fake_order"] = usernames.isin(normalized_patterns)

    return df


async def mark_fake_orders(
    db: AsyncSession,
    marketplace: str,
) -> int:
    fake_rows = (
        await db.execute(
            select(FakeAccount).where(
                FakeAccount.aktif == True,
                FakeAccount.marketplace.in_([marketplace, "all"]),
            )
        )
    ).scalars().all()

    if not fake_rows:
        return 0

    total_marked = 0

    for fake in fake_rows:
        pola = (fake.pola_username or "").strip()
        if not pola:
            continue
        if pola.isdigit() and len(pola) >= 10:
            match = CleanSales.buyer_user_id == pola
        else:
            match = CleanSales.buyer_username.ilike(pola)
        result = await db.execute(
            update(CleanSales)
            .where(
                CleanSales.marketplace == marketplace,
                match,
                CleanSales.is_fake_order == False,
            )
            .values(is_fake_order=True)
        )

        total_marked += result.rowcount

    return total_marked