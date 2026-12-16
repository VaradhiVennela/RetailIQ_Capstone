select
    returns.return_id,
    returns.sale_id,
    returns.return_date,
    returns.return_quantity,
    returns.refund_amount,
    returns.return_reason,
    sales.sale_date as original_sale_date,
    sales.customer_id,
    sales.product_id
from {{ ref('stg_returns') }} as returns
inner join {{ ref('int_sales_enriched') }} as sales
    on returns.sale_id = sales.sale_id
