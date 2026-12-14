ALTER TABLE clean_sales
ADD COLUMN IF NOT EXISTS order_substatus VARCHAR,
ADD COLUMN IF NOT EXISTS cancelation_return_type VARCHAR,
ADD COLUMN IF NOT EXISTS payment_method VARCHAR,

ADD COLUMN IF NOT EXISTS cancel_by VARCHAR,
ADD COLUMN IF NOT EXISTS cancel_reason TEXT,

ADD COLUMN IF NOT EXISTS fulfillment_type VARCHAR,
ADD COLUMN IF NOT EXISTS warehouse_name VARCHAR,
ADD COLUMN IF NOT EXISTS tracking_id VARCHAR,
ADD COLUMN IF NOT EXISTS delivery_option VARCHAR,
ADD COLUMN IF NOT EXISTS shipping_provider_name VARCHAR,

ADD COLUMN IF NOT EXISTS recipient_name VARCHAR,
ADD COLUMN IF NOT EXISTS recipient_phone VARCHAR,
ADD COLUMN IF NOT EXISTS zipcode VARCHAR,
ADD COLUMN IF NOT EXISTS country VARCHAR,
ADD COLUMN IF NOT EXISTS province VARCHAR,
ADD COLUMN IF NOT EXISTS city VARCHAR,
ADD COLUMN IF NOT EXISTS district VARCHAR,
ADD COLUMN IF NOT EXISTS village VARCHAR,
ADD COLUMN IF NOT EXISTS detail_address TEXT,
ADD COLUMN IF NOT EXISTS additional_address_info TEXT,

ADD COLUMN IF NOT EXISTS address_key VARCHAR,
ADD COLUMN IF NOT EXISTS phone_key VARCHAR,
ADD COLUMN IF NOT EXISTS recipient_key VARCHAR,

ADD COLUMN IF NOT EXISTS order_amount NUMERIC(14, 2),
ADD COLUMN IF NOT EXISTS original_shipping_fee NUMERIC(14, 2),
ADD COLUMN IF NOT EXISTS shipping_fee_after_discount NUMERIC(14, 2),
ADD COLUMN IF NOT EXISTS shipping_fee_seller_discount NUMERIC(14, 2),
ADD COLUMN IF NOT EXISTS shipping_fee_platform_discount NUMERIC(14, 2),

ADD COLUMN IF NOT EXISTS rts_time TIMESTAMPTZ,
ADD COLUMN IF NOT EXISTS shipped_time TIMESTAMPTZ,
ADD COLUMN IF NOT EXISTS delivered_time TIMESTAMPTZ,
ADD COLUMN IF NOT EXISTS cancelled_time TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS ix_clean_sales_payment_method
ON clean_sales(payment_method);

CREATE INDEX IF NOT EXISTS ix_clean_sales_cancel_reason
ON clean_sales(cancel_reason);

CREATE INDEX IF NOT EXISTS ix_clean_sales_tracking_id
ON clean_sales(tracking_id);

CREATE INDEX IF NOT EXISTS ix_clean_sales_address_key
ON clean_sales(address_key);

CREATE INDEX IF NOT EXISTS ix_clean_sales_phone_key
ON clean_sales(phone_key);