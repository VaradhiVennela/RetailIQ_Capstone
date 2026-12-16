select
    return_id,
    sale_id,
    cast(strftime(return_date, '%Y%m%d') as integer) as return_date_key,
    return_date,
    cast(strftime(original_sale_date, '%Y%m%d') as integer) as original_sale_date_key,
    original_sale_date,
    customer_id as customer_key,
    product_id as product_key,
    return_quantity,
    refund_amount,
    return_reason
from {{ ref('int_returns_enriched') }}
