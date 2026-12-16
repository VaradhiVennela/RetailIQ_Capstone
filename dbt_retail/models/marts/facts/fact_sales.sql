select
    sale_id,
    cast(strftime(sale_date, '%Y%m%d') as integer) as date_key,
    sale_date,
    customer_id as customer_key,
    product_id as product_key,
    quantity,
    unit_price,
    gross_amount as gross_revenue,
    sales_cost,
    gross_profit_before_returns,
    payment_method
from {{ ref('int_sales_enriched') }}
