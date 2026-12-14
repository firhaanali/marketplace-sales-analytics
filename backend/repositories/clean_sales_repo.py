from sqlalchemy import select, update, case, func, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import CleanSales
from services.key_helpers import kunci_lama_ke_baru
from services.settlement_status import bukan_batal, ekspresi_settlement_status
from services.pipeline.utils import clean_str, to_utc


async def get_distinct_bulan_marketplace(
    db: AsyncSession,
    bulan: str | None = None,
    marketplace: str | None = None,
) -> list[tuple[str, str]]:
    q = select(CleanSales.bulan, CleanSales.marketplace).distinct()
    if bulan:
        q = q.where(CleanSales.bulan == bulan)
    if marketplace:
        q = q.where(CleanSales.marketplace == marketplace)
    q = q.where(CleanSales.bulan.isnot(None), CleanSales.marketplace.isnot(None))
    rows = (await db.execute(q)).all()
    return [(r.bulan, r.marketplace) for r in rows]


async def get_pending_clean_sales_by_order_ids(
    db: AsyncSession,
    order_ids: list[str],
):
    rows = (
        await db.execute(
            select(CleanSales).where(
                CleanSales.order_id.in_(order_ids),
                CleanSales.settlement_status == "belum_turun",
                # Order batal yang telanjur 'belum_turun' tidak boleh direkonsiliasi
                # menjadi 'lunas' (settlement 0, tak pernah bisa diturunkan kembali).
                bukan_batal(CleanSales.order_status),
            )
        )
    ).scalars().all()

    return rows


async def update_clean_sales_settlement(
    db: AsyncSession,
    order_item_key: str,
    inc,
    bobot: float,
):
    await db.execute(
        update(CleanSales)
        .where(CleanSales.order_item_key == order_item_key)
        .values(
            settlement_status="lunas",
            total_fees=round(float(inc.get("total_fees", 0) or 0) * bobot, 2),
            platform_discounts=round(float(inc.get("platform_discounts", 0) or 0) * bobot, 2),
            settlement_amount=round(float(inc.get("settlement_amount", 0) or 0) * bobot, 2),
            platform_commission=round(float(inc.get("platform_commission", 0) or 0) * bobot, 2),
            affiliate_commission=round(float(inc.get("affiliate_commission", 0) or 0) * bobot, 2),
            fee_platform=round(float(inc.get("fee_platform", 0) or 0) * bobot, 2),
            fee_dynamic=round(float(inc.get("fee_dynamic", 0) or 0) * bobot, 2),
            fee_cashback=round(float(inc.get("fee_cashback", 0) or 0) * bobot, 2),
            fee_opf=round(float(inc.get("fee_opf", 0) or 0) * bobot, 2),
            settled_time=to_utc(inc.get("settled_time")),
        )
    )


def _rincian(v):
    return v if isinstance(v, dict) else None


async def upsert_clean_sales(
    db: AsyncSession,
    df,
    on_progress=None,
    shop_id: str | None = None,
):
    """shop_id: toko asal SEMUA baris df (sync API selalu tahu). None = pakai
    kolom df["shop_id"] kalau ada; nilai lama di DB tidak pernah dihapus."""
    # Safety net: drop duplicate order_item_key sebelum insert.
    # Seharusnya sudah bersih dari joiner, tapi ini mencegah
    # CardinalityViolationError kalau ada kasus edge yg terlewat.
    if df.duplicated(subset=["order_item_key"]).any():
        df = df.drop_duplicates(subset=["order_item_key"], keep="last")

    rows = []

    for _, row in df.iterrows():
        rows.append({
            "order_item_key": clean_str(row.get("order_item_key")),
            "order_id": clean_str(row.get("order_id")),
            "seller_sku": clean_str(row.get("seller_sku")),
            "variation": clean_str(row.get("variation")),
            "product_name": clean_str(row.get("product_name")),
            "quantity": int(row.get("quantity", 1) or 1),
            "marketplace": clean_str(row.get("marketplace")),
            "shop_id": shop_id or clean_str(row.get("shop_id")),

            "net_sales": row.get("net_sales"),
            "handling_fee": row.get("handling_fee", 0) or 0,

            "order_status": clean_str(row.get("order_status")),
            "settlement_status": clean_str(row.get("settlement_status")) or "belum_turun",

            "total_fees": row.get("total_fees") or 0,
            "platform_discounts": row.get("platform_discounts") or 0,
            "settlement_amount": row.get("settlement_amount") or 0,
            "platform_commission": row.get("platform_commission") or 0,
            "affiliate_commission": row.get("affiliate_commission") or 0,
            "fee_platform": row.get("fee_platform") or 0,
            "fee_dynamic": row.get("fee_dynamic") or 0,
            "fee_cashback": row.get("fee_cashback") or 0,
            "fee_opf": row.get("fee_opf") or 0,
            "rincian_biaya": _rincian(row.get("rincian_biaya")),

            "paid_time": to_utc(row.get("paid_time")),
            "settled_time": to_utc(row.get("settled_time")),
            "bulan": clean_str(row.get("bulan")),

            "buyer_username": clean_str(row.get("buyer_username")),
            "buyer_user_id":  clean_str(row.get("buyer_user_id")),
            "is_fake_order": False,

            "tiktok_sku_id":     clean_str(row.get("tiktok_sku_id")),
            "tiktok_product_id": clean_str(row.get("tiktok_product_id")),

            "order_substatus": clean_str(row.get("order_substatus")),
            "cancelation_return_type": clean_str(row.get("cancelation_return_type")),
            "payment_method": clean_str(row.get("payment_method")),

            "cancel_by": clean_str(row.get("cancel_by")),
            "cancel_reason": clean_str(row.get("cancel_reason")),

            "fulfillment_type": clean_str(row.get("fulfillment_type")),
            "warehouse_name": clean_str(row.get("warehouse_name")),
            "tracking_id": clean_str(row.get("tracking_id")),
            "delivery_option": clean_str(row.get("delivery_option")),
            "shipping_provider_name": clean_str(row.get("shipping_provider_name")),

            "recipient_name": clean_str(row.get("recipient_name")),
            "recipient_phone": clean_str(row.get("recipient_phone")),
            "zipcode": clean_str(row.get("zipcode")),
            "country": clean_str(row.get("country")),
            "province": clean_str(row.get("province")),
            "city": clean_str(row.get("city")),
            "district": clean_str(row.get("district")),
            "village": clean_str(row.get("village")),
            "detail_address": clean_str(row.get("detail_address")),
            "additional_address_info": clean_str(row.get("additional_address_info")),

            "address_key": clean_str(row.get("address_key")),
            "phone_key": clean_str(row.get("phone_key")),
            "recipient_key": clean_str(row.get("recipient_key")),

            "order_amount": row.get("order_amount") or 0,
            "original_shipping_fee": row.get("original_shipping_fee") or 0,
            "shipping_fee_after_discount": row.get("shipping_fee_after_discount") or 0,
            "shipping_fee_seller_discount": row.get("shipping_fee_seller_discount") or 0,
            "shipping_fee_platform_discount": row.get("shipping_fee_platform_discount") or 0,

            "rts_time": to_utc(row.get("rts_time")),
            "shipped_time": to_utc(row.get("shipped_time")),
            "delivered_time": to_utc(row.get("delivered_time")),
            "cancelled_time": to_utc(row.get("cancelled_time")),

            # TENGGAT (ship-by). Menambah kolom baru butuh DUA tempat: daftar
            # kunci di sini yang MEMBANGUN ULANG tiap baris, dan `update_cols`
            # di bawah. Kolom yang hanya ditambahkan di salah satunya hilang
            # tanpa galat apa pun — nilainya dipetakan dengan benar lalu
            # dibuang diam-diam sebelum sampai ke DB.
            "shipping_due_time": to_utc(row.get("shipping_due_time")),
            "cancel_sla_time": to_utc(row.get("cancel_sla_time")),
            "kanal_asal": clean_str(row.get("kanal_asal")),
        })

    if not rows:
        return

    peta = kunci_lama_ke_baru(rows)
    if peta:
        # Ganti kunci baris manual lama ke kunci API agar upsert menimpanya
        # (aturan pertahankan-nilai-settlement di bawah tetap berlaku).
        await db.execute(
            text("""
                UPDATE clean_sales c SET order_item_key = v.baru
                FROM unnest(CAST(:lama AS text[]), CAST(:baru AS text[])) AS v(lama, baru)
                WHERE c.order_item_key = v.lama
                  AND NOT EXISTS (SELECT 1 FROM clean_sales x WHERE x.order_item_key = v.baru)
            """),
            {"lama": list(peta.keys()), "baru": list(peta.values())},
        )

    batch_size = 100
    total_rows = len(rows)
    processed = 0
    last_progress = -1

    # Kolom yang hanya boleh ditimpa kalau data baru punya settlement (settlement_status="lunas").
    # Kalau API sync (belum settlement), nilai lama dari manual upload dipertahankan.
    _SETTLEMENT_COLS = {
        "settlement_status", "total_fees", "platform_discounts", "settlement_amount",
        "platform_commission", "affiliate_commission",
        "fee_platform", "fee_dynamic", "fee_cashback", "fee_opf",
        "rincian_biaya", "settled_time",
    }

    update_cols = [
        "order_status",
        "settlement_status",
        "quantity",
        "net_sales",
        "handling_fee",
        "total_fees",
        "platform_discounts",
        "settlement_amount",
        "platform_commission",
        "affiliate_commission",
        "fee_platform",
        "fee_dynamic",
        "fee_cashback",
        "fee_opf",
        "rincian_biaya",
        "paid_time",
        "settled_time",
        "bulan",
        "buyer_username",
        "buyer_user_id",
        "tiktok_sku_id",
        "tiktok_product_id",
        "updated_at",
        "shop_id",

        "order_substatus",
        "cancelation_return_type",
        "payment_method",
        "cancel_by",
        "cancel_reason",

        "fulfillment_type",
        "warehouse_name",
        "tracking_id",
        "delivery_option",
        "shipping_provider_name",

        "recipient_name",
        "recipient_phone",
        "zipcode",
        "country",
        "province",
        "city",
        "district",
        "village",
        "detail_address",
        "additional_address_info",

        "address_key",
        "phone_key",
        "recipient_key",

        "order_amount",
        "original_shipping_fee",
        "shipping_fee_after_discount",
        "shipping_fee_seller_discount",
        "shipping_fee_platform_discount",

        "rts_time",
        "shipping_due_time",
        "cancel_sla_time",
        "shipped_time",
        "delivered_time",
        "cancelled_time",
        "kanal_asal",
    ]

    for i in range(0, total_rows, batch_size):
        batch = rows[i:i + batch_size]

        stmt = pg_insert(CleanSales).values(batch)

        set_dict = {}
        for col in update_cols:
            excluded_val = getattr(stmt.excluded, col)
            if col == "settlement_status":
                # Order yang tersimpan 'belum_turun' lalu dibatalkan pembeli
                # harus ikut menjadi 'dibatalkan'. Tanpa ini order_status
                # berubah tapi settlement_status tetap 'belum_turun' (490 baris
                # di prod per 2026-10-30), sehingga order batal ikut terhitung
                # pending. 'lunas' tidak pernah diturunkan menjadi 'dibatalkan'.
                set_dict[col] = ekspresi_settlement_status(
                    stmt.excluded.settlement_status, CleanSales.settlement_status)
            elif col == "platform_discounts":
                # Diskon platform sudah diketahui sejak pesanan dibuat (item pesanan TikTok);
                # dipakai laba estimasi sebelum cair. Angka statement (lunas) selalu menang dan
                # tidak ditimpa lagi oleh data yang belum cair; nilai 0/kosong tidak menghapus.
                set_dict[col] = case(
                    (stmt.excluded.settlement_status == "lunas", excluded_val),
                    (CleanSales.settlement_status == "lunas", CleanSales.platform_discounts),
                    else_=func.coalesce(func.nullif(excluded_val, 0), CleanSales.platform_discounts),
                )
            elif col == "rincian_biaya":
                # Upload income manual tidak membawa rincian → jangan hapus hasil sinkron API.
                set_dict[col] = case(
                    (stmt.excluded.settlement_status == "lunas",
                     func.coalesce(excluded_val, CleanSales.rincian_biaya)),
                    else_=CleanSales.rincian_biaya,
                )
            elif col in _SETTLEMENT_COLS:
                set_dict[col] = case(
                    (stmt.excluded.settlement_status == "lunas", excluded_val),
                    else_=getattr(CleanSales, col),
                )
            elif col in ("shop_id", "buyer_user_id", "tiktok_sku_id", "tiktok_product_id",
                         "rts_time", "shipped_time", "delivered_time",
                         "cancelled_time", "shipping_due_time", "cancel_sla_time",
                         "tracking_id", "shipping_provider_name",
                         "delivery_option", "cancel_by", "cancel_reason", "kanal_asal"):
                # COALESCE: jangan timpa nilai yang sudah pernah disimpan.
                # - shop_id: upload manual tak tahu tokonya, API tahu
                # - resi/kurir/alasan batal: sync Shopee & Lazada dulu mengirim
                #   None untuk semuanya, sehingga setiap sync MENGHAPUS no. resi
                #   hasil upload Excel. Nilai baru yang terisi tetap menang.
                # - buyer_user_id: upload manual tidak punya, API punya
                # - tiktok_sku_id/product_id: manual punya sku_id, API punya keduanya
                # - stempel waktu kejadian: sekali barang tercatat terkirim,
                #   itu tidak bisa jadi "belum terkirim" lagi. Sebelum ini
                #   keempatnya ditimpa langsung, sehingga satu sync yang tidak
                #   membawa nilai (mis. pesanan yang belum sampai, atau sumber
                #   yang tidak punya field itu) MENGHAPUS riwayat pengiriman
                #   hasil upload manual — dan deteksi yang bersandar padanya
                #   jadi sunyi, bukan salah.
                set_dict[col] = func.coalesce(excluded_val, getattr(CleanSales, col))
            else:
                set_dict[col] = excluded_val

        stmt = stmt.on_conflict_do_update(
            index_elements=["order_item_key"],
            set_=set_dict,
        )

        await db.execute(stmt)

        processed += len(batch)

        if on_progress:
            progress = 40 + int((processed / total_rows) * 30)

            if progress >= last_progress + 2 or processed == total_rows:
                last_progress = progress
                on_progress(
                    progress,
                    f"{processed}/{total_rows} baris transaksi disimpan",
                )