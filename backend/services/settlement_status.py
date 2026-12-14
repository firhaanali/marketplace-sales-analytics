from sqlalchemy import and_, case, func

def ekspresi_settlement_status(baru, lama):
    """Nilai settlement_status setelah upsert. 'lunas' menang; 'dibatalkan' hanya
    menggantikan 'belum_turun'; selain itu nilai lama dipertahankan."""
    return case(
        (baru == "lunas", baru),
        (and_(baru == "dibatalkan", lama == "belum_turun"), baru),
        else_=lama,
    )


def bukan_batal(kolom_order_status):
    """Kondisi SQL: order_status BUKAN batal/cancel (NULL dianggap bukan batal).

    Dipakai pembaca `settlement_status = 'belum_turun'` yang tak boleh ikut
    memproses order batal (rekonsiliasi income, sheet Pending ekspor)."""
    k = func.coalesce(kolom_order_status, "")
    return and_(~k.ilike("%batal%"), ~k.ilike("%cancel%"))
