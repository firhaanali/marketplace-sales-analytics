from sqlalchemy import (
    Column, String, Integer, Numeric, Date, DateTime, Boolean,
    Text, BigInteger, ForeignKey, UniqueConstraint, Index
)
from sqlalchemy.sql import func
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.declarative import declarative_base
from datetime import datetime

Base = declarative_base()


class MasterSKU(Base):
    __tablename__ = "master_sku"

    seller_sku   = Column(String, primary_key=True)
    nama_produk  = Column(String, nullable=False)
    variasi      = Column(String)
    kategori     = Column(String)
    marketplace  = Column(String, nullable=True)   # NULL = semua; 'tiktok' | 'shopee'
    status_aktif = Column(Boolean, default=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())
    updated_at   = Column(DateTime(timezone=True), onupdate=func.now())


class MasterHPPHistory(Base):
    __tablename__ = "master_hpp_history"
    __table_args__ = (
        UniqueConstraint("seller_sku", "berlaku_dari", name="uq_hpp_sku_tanggal"),
    )

    id           = Column(Integer, primary_key=True, autoincrement=True)
    seller_sku   = Column(String, ForeignKey("master_sku.seller_sku"), nullable=False)
    hpp          = Column(Numeric(14, 2), nullable=False)
    berlaku_dari = Column(Date, nullable=False)
    catatan      = Column(Text)
    dibuat_oleh  = Column(String)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())


class RawUpload(Base):
    __tablename__ = "raw_upload"

    id           = Column(Integer, primary_key=True, autoincrement=True)
    tipe         = Column(String, nullable=False)
    marketplace  = Column(String, nullable=False)
    filename     = Column(String, nullable=False)
    filepath     = Column(String, nullable=False)
    periode      = Column(String)
    jumlah_baris = Column(Integer)
    uploaded_at  = Column(DateTime(timezone=True), server_default=func.now())


class CleanSales(Base):
    __tablename__ = "clean_sales"
    __table_args__ = (
        Index("ix_clean_sales_bulan", "bulan"),
        Index("ix_clean_sales_seller_sku", "seller_sku"),
        Index("ix_clean_sales_settlement", "settlement_status"),
        Index("ix_clean_sales_fake", "is_fake_order"),
        Index("ix_clean_sales_buyer", "buyer_username"),
        Index("ix_clean_sales_payment_method", "payment_method"),
        Index("ix_clean_sales_cancel_reason", "cancel_reason"),
        Index("ix_clean_sales_tracking_id", "tracking_id"),
        Index("ix_clean_sales_address_key", "address_key"),
        Index("ix_clean_sales_phone_key", "phone_key"),
    )

    order_item_key    = Column(String, primary_key=True)
    order_id          = Column(String, nullable=False, index=True)
    seller_sku        = Column(String, nullable=False)
    variation         = Column(String)
    product_name      = Column(String)
    quantity          = Column(Integer, default=1)
    marketplace       = Column(String, nullable=False)
    shop_id           = Column(String(100))   # NULL = tak diketahui (upload manual, >1 toko)

    net_sales         = Column(Numeric(14, 2))
    handling_fee      = Column(Numeric(14, 2), default=0)

    order_status      = Column(String)
    settlement_status = Column(String, default="belum_turun")

    total_fees            = Column(Numeric(14, 2))
    platform_discounts    = Column(Numeric(14, 2))
    settlement_amount     = Column(Numeric(14, 2))
    platform_commission   = Column(Numeric(14, 2), default=0)
    affiliate_commission  = Column(Numeric(14, 2), default=0)

    fee_platform  = Column(Numeric(14, 2), default=0)
    fee_dynamic   = Column(Numeric(14, 2), default=0)
    fee_cashback  = Column(Numeric(14, 2), default=0)
    fee_opf       = Column(Numeric(14, 2), default=0)
    # {"pendapatan": n, "biaya": {kode: nilai negatif}} per item — services/rincian_biaya.py
    rincian_biaya = Column(JSONB(none_as_null=True))

    paid_time         = Column(DateTime(timezone=True))
    settled_time      = Column(DateTime(timezone=True))
    bulan             = Column(String)

    buyer_username    = Column(String)
    buyer_user_id     = Column(String)
    is_fake_order     = Column(Boolean, default=False, nullable=False)

    tiktok_sku_id      = Column(String)
    tiktok_product_id  = Column(String)

    raw_upload_id     = Column(Integer, ForeignKey("raw_upload.id"))
    created_at        = Column(DateTime(timezone=True), server_default=func.now())
    updated_at        = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    order_substatus             = Column(String)
    cancelation_return_type     = Column(String)
    payment_method              = Column(String)

    cancel_by                   = Column(String)
    cancel_reason               = Column(Text)

    fulfillment_type            = Column(String)
    warehouse_name              = Column(String)
    tracking_id                 = Column(String)
    delivery_option             = Column(String)
    shipping_provider_name      = Column(String)

    recipient_name              = Column(String)
    recipient_phone             = Column(String)
    zipcode                     = Column(String)
    country                     = Column(String)
    province                    = Column(String)
    city                        = Column(String)
    district                    = Column(String)
    village                     = Column(String)
    detail_address              = Column(Text)
    additional_address_info     = Column(Text)

    address_key                 = Column(String)
    phone_key                   = Column(String)
    recipient_key               = Column(String)

    order_amount                = Column(Numeric(14, 2))
    original_shipping_fee       = Column(Numeric(14, 2))
    shipping_fee_after_discount = Column(Numeric(14, 2))
    shipping_fee_seller_discount = Column(Numeric(14, 2))
    shipping_fee_platform_discount = Column(Numeric(14, 2))

    rts_time                    = Column(DateTime(timezone=True))
    shipped_time                = Column(DateTime(timezone=True))
    delivered_time              = Column(DateTime(timezone=True))
    cancelled_time              = Column(DateTime(timezone=True))

    # TENGGAT, bukan kejadian. Dipisah dari empat kolom di atas karena artinya
    # berlawanan: yang di atas "sudah terjadi", yang ini "harus terjadi
    # sebelum". Memetakan tenggat sebagai kejadian pernah hampir terjadi dan
    # akan menandai barang "sudah sampai" padahal baru dijadwalkan.
    shipping_due_time           = Column(DateTime(timezone=True))
    cancel_sla_time             = Column(DateTime(timezone=True))

    kanal_asal                  = Column(String)


class SalesProfitFact(Base):
    __tablename__ = "sales_profit_fact"
    __table_args__ = (
        UniqueConstraint("bulan", "seller_sku", "marketplace", name="uq_profit_bulan_sku"),
    )

    id            = Column(Integer, primary_key=True, autoincrement=True)
    bulan         = Column(String, nullable=False)
    seller_sku    = Column(String, nullable=False)
    marketplace   = Column(String, nullable=False)
    nama_produk   = Column(String)

    qty           = Column(Integer, default=0)
    net_sales     = Column(Numeric(14, 2), default=0)
    total_fees    = Column(Numeric(14, 2), default=0)
    platform_disc = Column(Numeric(14, 2), default=0)
    handling_fee  = Column(Numeric(14, 2), default=0)
    hpp_per_unit  = Column(Numeric(14, 2))
    hpp_total     = Column(Numeric(14, 2), default=0)

    laba_kotor    = Column(Numeric(14, 2), default=0)
    laba_bersih   = Column(Numeric(14, 2), default=0)
    margin_pct    = Column(Numeric(10, 2))

    jumlah_order  = Column(Integer, default=0)
    jumlah_pending = Column(Integer, default=0)

    calculated_at = Column(DateTime(timezone=True), server_default=func.now())


class TikTokStockSnapshot(Base):
    __tablename__ = "tiktok_stock_snapshot"

    tiktok_sku_id       = Column(String, primary_key=True)
    tiktok_product_id   = Column(String, nullable=False)
    seller_sku          = Column(String)
    product_name        = Column(String)
    stock_qty           = Column(Integer, nullable=False)
    stock_committed     = Column(Integer)
    stock_available     = Column(Integer)
    price               = Column(Numeric)
    original_price      = Column(Numeric)
    status              = Column(String)
    audit_reasons       = Column(Text)
    shop_id             = Column(String(100))
    # [{warehouse_id, quantity}] — wajib utk update_inventory. none_as_null:
    # None harus jadi NULL SQL (bukan JSON null) supaya COALESCE di upsert
    # mempertahankan rincian lama.
    gudang              = Column(JSONB(none_as_null=True))
    fetched_at          = Column(DateTime(timezone=True), server_default=func.now())


class SKUAlias(Base):
    __tablename__ = "sku_alias"
    __table_args__ = (
        UniqueConstraint("alias_sku", "marketplace", name="uq_sku_alias_marketplace"),
        Index("ix_sku_alias_lookup", "alias_sku", "marketplace"),
        Index("ix_sku_alias_canonical", "canonical_sku"),
    )

    id            = Column(Integer, primary_key=True, autoincrement=True)
    alias_sku     = Column(String, nullable=False)
    canonical_sku = Column(String, nullable=False)
    marketplace   = Column(String, nullable=False)
    source        = Column(String, nullable=False, default="manual")
    confidence    = Column(Numeric(5, 2))
    created_at    = Column(DateTime(timezone=True), server_default=func.now())
    created_by    = Column(String)


class ShopeeStockSnapshot(Base):
    __tablename__ = "shopee_stock_snapshot"

    shopee_model_id     = Column(BigInteger, primary_key=True)
    shopee_item_id      = Column(BigInteger, nullable=False)
    seller_sku          = Column(String)
    product_name        = Column(String)
    stock_qty           = Column(Integer, nullable=False)
    stock_reserved      = Column(Integer)
    stock_available     = Column(Integer)
    price               = Column(Numeric)
    original_price      = Column(Numeric)
    status              = Column(String)
    shop_id             = Column(String(100))
    fetched_at          = Column(DateTime(timezone=True), server_default=func.now())


class AdsCost(Base):
    __tablename__ = "ads_cost"
    __table_args__ = (
        UniqueConstraint("bulan", "marketplace", "tipe", "shop_id", name="uq_ads_cost_bulan"),
    )

    id           = Column(Integer, primary_key=True)
    bulan        = Column(String, nullable=False)
    marketplace  = Column(String, nullable=False)
    tipe         = Column(String, nullable=False)
    shop_id      = Column(String(100), nullable=False, default="", server_default="")  # '' = tak diketahui
    jumlah       = Column(Integer, nullable=False)
    total_amount = Column(Numeric(14, 2), nullable=False)
    raw_detail   = Column(JSONB)
    created_at   = Column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at   = Column(DateTime(timezone=True), default=datetime.utcnow)


class ReturnLosses(Base):
    __tablename__ = "return_losses"
    __table_args__ = (
        UniqueConstraint("order_id", "marketplace", name="uq_return_order"),
    )

    id               = Column(Integer, primary_key=True)
    bulan            = Column(String, nullable=False)
    marketplace      = Column(String, nullable=False)
    order_id         = Column(String, nullable=False)
    shop_id          = Column(String(100))
    seller_sku       = Column(String)
    tipe_retur       = Column(String, nullable=False)

    refund_subtotal  = Column(Numeric(14, 2), default=0)
    fees_tetap       = Column(Numeric(14, 2), default=0)
    settlement_retur = Column(Numeric(14, 2), default=0)
    kerugian_komisi  = Column(Numeric(14, 2), default=0)
    kerugian_total   = Column(Numeric(14, 2), default=0)

    created_at       = Column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at       = Column(DateTime(timezone=True), default=datetime.utcnow)


class FakeAccount(Base):
    __tablename__ = "fake_accounts"
    __table_args__ = (
        UniqueConstraint("pola_username", "marketplace", name="uq_fake_account"),
    )

    id            = Column(Integer, primary_key=True, autoincrement=True)
    pola_username = Column(String, nullable=False)
    keterangan    = Column(String)
    marketplace   = Column(String, nullable=False, default="tiktok")
    aktif         = Column(Boolean, nullable=False, default=True)
    created_at    = Column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at    = Column(DateTime(timezone=True), default=datetime.utcnow)


class RecurringExpense(Base):
    __tablename__ = "recurring_expenses"
 
    id             = Column(Integer, primary_key=True, autoincrement=True)
    nama           = Column(String, nullable=False)
    kategori       = Column(String, nullable=False, default="operasional")
    nominal        = Column(Numeric(14, 2), nullable=False)
    tanggal_potong = Column(Integer)
    catatan        = Column(Text)
    aktif          = Column(Boolean, nullable=False, default=True)
    # dasar='per_paket' (migrasi 065): nominal = jumlah paket terkirim x harga_pak/isi_pak x (1 + rusak_pct%),
    # hanya paket berisi qty_min..qty_max barang. Dihitung services/biaya_kemasan.py.
    dasar          = Column(String, nullable=False, default="bulanan", server_default="bulanan")
    harga_pak      = Column(Numeric(14, 2))
    isi_pak        = Column(Integer)
    rusak_pct      = Column(Numeric(5, 2), nullable=False, default=0, server_default="0")
    qty_min        = Column(Integer)
    qty_max        = Column(Integer)
    created_at     = Column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at     = Column(DateTime(timezone=True), default=datetime.utcnow)
 
 
class ExpenseLog(Base):
    __tablename__ = "expense_logs"
 
    id                   = Column(Integer, primary_key=True, autoincrement=True)
    bulan                = Column(String, nullable=False)
    nama                 = Column(String, nullable=False)
    kategori             = Column(String, nullable=False, default="operasional")
    nominal              = Column(Numeric(14, 2), nullable=False)
    tanggal              = Column(Date)
    catatan              = Column(Text)
    sumber               = Column(String, nullable=False, default="manual")
    recurring_expense_id = Column(Integer, ForeignKey("recurring_expenses.id"), nullable=True)
    created_at           = Column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at           = Column(DateTime(timezone=True), default=datetime.utcnow)

class PipelineRun(Base):
    __tablename__ = "pipeline_runs"
    __table_args__ = (
        Index("ix_pipeline_runs_job_id", "job_id"),
        Index("ix_pipeline_runs_periode", "periode"),
        Index("ix_pipeline_runs_status", "status"),
        Index("ix_pipeline_runs_marketplace", "marketplace"),
        Index("ix_pipeline_runs_created_at", "created_at"),
    )

    id = Column(Integer, primary_key=True)

    job_id = Column(String(64))
    run_type = Column(String(32), nullable=False, default="upload")
    source = Column(String(32), nullable=False, default="manual_upload")
    marketplace = Column(String(64), nullable=False, default="tiktok")
    periode = Column(String(16))

    status = Column(String(32), nullable=False, default="queued")

    pesanan_filepath = Column(Text)
    income_filepath = Column(Text)
    pesanan_filename = Column(Text)
    income_filename = Column(Text)

    total_transaksi = Column(Integer, default=0)
    profit_terhitung = Column(Integer, default=0)
    pending_settlement = Column(Integer, default=0)
    jumlah_fake_order = Column(Integer, default=0)
    jumlah_fake_item = Column(Integer, default=0)
    total_gmv_ads = Column(Numeric(14, 2), default=0)
    total_return_loss = Column(Numeric(14, 2), default=0)

    summary_json = Column(JSONB)
    errors_json = Column(JSONB)

    started_at = Column(DateTime(timezone=True))
    finished_at = Column(DateTime(timezone=True))

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class OAuthToken(Base):
    __tablename__ = "oauth_tokens"
    __table_args__ = (
        UniqueConstraint("marketplace", "shop_id", name="uq_oauth_marketplace_shop"),
        Index("ix_oauth_tokens_marketplace", "marketplace"),
        Index("ix_oauth_tokens_active", "is_active"),
    )

    id                  = Column(Integer, primary_key=True, autoincrement=True)
    marketplace         = Column(String(50), nullable=False)
    shop_id             = Column(String(100), nullable=False)
    shop_name           = Column(String(200))
    shop_cipher         = Column(Text)
    shop_code           = Column(Text)
    last_synced_at      = Column(DateTime(timezone=True), nullable=True)
    access_token        = Column(Text, nullable=False)
    refresh_token       = Column(Text)
    token_type          = Column(String(50), default="bearer")
    expires_at          = Column(DateTime(timezone=True))
    refresh_expires_at  = Column(DateTime(timezone=True))
    scope               = Column(Text)
    raw_response        = Column(JSONB)
    is_active           = Column(Boolean, nullable=False, default=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())
    updated_at          = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ApiSyncLog(Base):
    __tablename__ = "api_sync_log"
    __table_args__ = (
        Index("ix_sync_log_marketplace", "marketplace", "shop_id"),
        Index("ix_sync_log_status", "status"),
    )

    id              = Column(Integer, primary_key=True, autoincrement=True)
    marketplace     = Column(String(50), nullable=False)
    shop_id         = Column(String(100), nullable=False)
    sync_type       = Column(String(50), nullable=False)
    status          = Column(String(20), nullable=False)
    started_at      = Column(DateTime(timezone=True), server_default=func.now())
    finished_at     = Column(DateTime(timezone=True))
    records_fetched = Column(Integer, default=0)
    records_saved   = Column(Integer, default=0)
    error_message   = Column(Text)
    periode         = Column(String(50))
    meta            = Column(JSONB)


class PipelineRunStep(Base):
    __tablename__ = "pipeline_run_steps"
    __table_args__ = (
        Index("ix_pipeline_run_steps_run_id", "run_id"),
    )

    id = Column(Integer, primary_key=True)

    run_id = Column(Integer, ForeignKey("pipeline_runs.id", ondelete="CASCADE"), nullable=False)

    nama = Column(String(255), nullable=False)
    status = Column(String(32), nullable=False)
    detail = Column(Text)
    progress = Column(Integer)
    meta_json = Column(JSONB)

    created_at = Column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        Index("ix_users_username",  "username"),
        Index("ix_users_role",      "role"),
        Index("ix_users_is_active", "is_active"),
    )

    id            = Column(Integer, primary_key=True, autoincrement=True)
    username      = Column(String(100), nullable=False, unique=True)
    email         = Column(String(200))
    password_hash = Column(String(200), nullable=False)
    role          = Column(String(50), nullable=False, default="viewer")
    akses         = Column(ARRAY(Text), nullable=False,
                           server_default=text("ARRAY['bisnis','operasional']"))
    izin          = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))   # services/izin.py
    is_active     = Column(Boolean, nullable=False, default=True)
    last_login    = Column(DateTime(timezone=True))
    created_at    = Column(DateTime(timezone=True), server_default=func.now())
    updated_at    = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_user_id",       "user_id"),
        Index("ix_audit_logs_action",        "action"),
        Index("ix_audit_logs_resource_type", "resource_type"),
        Index("ix_audit_logs_created_at",    "created_at"),
    )

    id                = Column(BigInteger, primary_key=True, autoincrement=True)
    user_id           = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    username_snapshot = Column(String(100))
    action            = Column(String(100), nullable=False)
    resource_type     = Column(String(100))
    resource_id       = Column(String(200))
    detail            = Column(JSONB)
    ip_address        = Column(String(50))
    created_at        = Column(DateTime(timezone=True), server_default=func.now())


class Promotion(Base):
    __tablename__ = "promotions"
    __table_args__ = (
        Index("ix_promotions_berakhir_at", "berakhir_at"),
        Index("ix_promotions_is_active",   "is_active"),
    )

    id                 = Column(Integer, primary_key=True, autoincrement=True)
    nama               = Column(String(255), nullable=False)
    tipe               = Column(String(50), nullable=False)   # diskon | flash_sale | campaign | voucher
    marketplace        = Column(String(50))                   # tiktok | shopee | None = semua
    diskon_pct         = Column(Numeric(5, 2))                # persen diskon tetap ATAU batas bawah range
    diskon_pct_max     = Column(Numeric(5, 2))                # batas atas range %; NULL = tetap (bukan range)
    diskon_nominal     = Column(Numeric(14, 2))               # nominal diskon Rp tetap ATAU batas bawah range
    diskon_nominal_max = Column(Numeric(14, 2))               # batas atas range nominal Rp; NULL = tetap
    komisi_pct         = Column(Numeric(5, 2), nullable=False, default=10.0)
    mulai_at           = Column(DateTime(timezone=True), nullable=False)
    berakhir_at        = Column(DateTime(timezone=True), nullable=False)
    notif_hari_sebelum    = Column(Integer, nullable=False, default=3)
    keterangan            = Column(Text)
    min_belanja           = Column(Numeric(14, 2))
    kuota_penggunaan      = Column(Integer)
    batas_klaim_per_user  = Column(Integer)
    is_active             = Column(Boolean, nullable=False, default=True)
    external_id        = Column(String(100))
    source             = Column(String(32), nullable=False, default="manual")
    synced_products    = Column(JSONB)
    synced_products_at = Column(DateTime(timezone=True))
    created_at         = Column(DateTime(timezone=True), server_default=func.now())
    updated_at         = Column(DateTime(timezone=True), onupdate=func.now())


class PromotionProduct(Base):
    __tablename__ = "promotion_products"
    __table_args__ = (
        UniqueConstraint("promotion_id", "seller_sku", name="uq_promo_product_sku"),
        Index("ix_promo_products_promotion_id", "promotion_id"),
    )

    id            = Column(Integer, primary_key=True, autoincrement=True)
    promotion_id  = Column(Integer, ForeignKey("promotions.id", ondelete="CASCADE"), nullable=False)
    seller_sku    = Column(String(255), nullable=False)
    nama_produk   = Column(String(255))
    harga_normal  = Column(Numeric(14, 2), nullable=False)
    harga_promo   = Column(Numeric(14, 2), nullable=False)
    komisi_pct    = Column(Numeric(5, 2))        # None = ikut default campaign
    hpp           = Column(Numeric(14, 2))
    created_at    = Column(DateTime(timezone=True), server_default=func.now())
    updated_at    = Column(DateTime(timezone=True), onupdate=func.now())


class ListingIssueLog(Base):
    __tablename__ = "listing_issue_log"
    __table_args__ = (
        UniqueConstraint("marketplace", "product_id", "status",
                         name="uq_listing_issue"),
    )

    id          = Column(Integer, primary_key=True, autoincrement=True)
    marketplace = Column(String, nullable=False)
    product_id  = Column(String, nullable=False)
    status      = Column(String, nullable=False)
    reasons     = Column(Text)
    notified_at = Column(DateTime(timezone=True), server_default=func.now())


class BroadcastReminderLog(Base):
    __tablename__ = "broadcast_reminder_log"

    id          = Column(Integer, primary_key=True, autoincrement=True)
    sent_date   = Column(Date, nullable=False, unique=True)
    scheme_key  = Column(String)
    created_at  = Column(DateTime(timezone=True), server_default=func.now())


class LazadaStockSnapshot(Base):
    __tablename__ = "lazada_stock_snapshot"

    lazada_sku_id    = Column(String, primary_key=True)
    lazada_item_id   = Column(String, nullable=False)
    seller_sku       = Column(String)
    product_name     = Column(String)
    stock_qty        = Column(Integer, nullable=False, default=0)
    stock_available  = Column(Integer)
    price            = Column(Numeric)
    original_price   = Column(Numeric)
    status           = Column(String)
    shop_id          = Column(String(100))
    fetched_at       = Column(DateTime(timezone=True), server_default=func.now())


class StokRencana(Base):
    __tablename__ = "stok_rencana"

    seller_sku       = Column(Text, primary_key=True)
    stok_target      = Column(Integer, nullable=False)
    stok_saat_dibuat = Column(JSONB)
    diubah_oleh      = Column(Text)
    diubah_at        = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class StokGudangMutasi(Base):
    """Buku mutasi stok gudang (stok induk) — gerakan MANUAL saja; penjualan
    dibaca dari clean_sales. Append-only. Lihat migrasi 049 dan
    services/stok_gudang.py."""
    __tablename__ = "stok_gudang_mutasi"

    id          = Column(BigInteger, primary_key=True, autoincrement=True)
    seller_sku  = Column(Text, nullable=False)
    jenis       = Column(Text, nullable=False)   # opname | masuk | keluar | retur_masuk
    qty         = Column(Integer, nullable=False)  # opname absolut; lainnya bertanda
    ref         = Column(Text)                   # retur_masuk: "marketplace:order_id"
    catatan     = Column(Text)
    dibuat_oleh = Column(Text)
    dibuat_at   = Column(DateTime(timezone=True), nullable=False,
                         server_default=text("clock_timestamp()"))


class StokKirimLog(Base):
    __tablename__ = "stok_kirim_log"

    id          = Column(BigInteger, primary_key=True, autoincrement=True)
    dibuat_at   = Column(DateTime(timezone=True), nullable=False,
                         server_default=text("clock_timestamp()"))
    sumber      = Column(Text, nullable=False)
    oleh        = Column(Text)
    seller_sku  = Column(Text, nullable=False)
    kanal       = Column(Text, nullable=False)
    marketplace = Column(Text, nullable=False)
    shop_id     = Column(Text)
    produk_id   = Column(Text)
    varian_id   = Column(Text)
    dari        = Column(Integer)
    menjadi     = Column(Integer, nullable=False)
    status      = Column(Text, nullable=False)
    pesan       = Column(Text)


class PromoEksperimen(Base):
    __tablename__ = "promo_eksperimen"

    id          = Column(BigInteger, primary_key=True, autoincrement=True)
    dibuat_at   = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    dibuat_oleh = Column(Text)
    jenis       = Column(Text, nullable=False)
    marketplace = Column(Text, nullable=False)
    shop_id     = Column(Text)
    external_id = Column(Text)
    nama        = Column(Text, nullable=False)
    mulai_at    = Column(DateTime(timezone=True), nullable=False)
    berakhir_at = Column(DateTime(timezone=True), nullable=False)
    skus        = Column(JSONB, nullable=False)
    tujuan      = Column(Text)
    catatan     = Column(Text)


class ReturnRequest(Base):
    """Permintaan retur dari marketplace — alasan + foto bukti pembeli.

    Terpisah dari `ReturnLosses` karena beda sumber dan beda umur: kerugian
    dihitung dari statement settlement (final), sedangkan baris ini berasal
    dari API retur dan statusnya masih berubah selama sengketa berjalan.
    """
    __tablename__ = "return_requests"
    __table_args__ = (
        UniqueConstraint("marketplace", "return_sn", name="uq_return_request"),
    )

    id                  = Column(Integer, primary_key=True)
    marketplace         = Column(String(20), nullable=False)
    return_sn           = Column(String(64), nullable=False)
    order_id            = Column(String(64), nullable=False, index=True)

    status              = Column(String(40))
    reason              = Column(String(80))
    text_reason         = Column(Text)
    refund_amount       = Column(Numeric(14, 2))
    buyer_username      = Column(String(120))

    images              = Column(JSONB)
    buyer_videos        = Column(JSONB)
    product_images      = Column(JSONB)
    product_name        = Column(Text)

    seller_proof_status = Column(String(40))
    seller_due_date     = Column(DateTime(timezone=True))
    needs_logistics     = Column(Boolean)

    create_time         = Column(DateTime(timezone=True))
    update_time         = Column(DateTime(timezone=True))
    raw                 = Column(JSONB)

    created_at          = Column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at          = Column(DateTime(timezone=True), default=datetime.utcnow)
