select
    returns.return_id,
    returns.customer_key as return_customer_key,
    sales.customer_key as sale_customer_key,
    returns.product_key as return_product_key,
    sales.product_key as sale_product_key
from {{ ref('fact_returns') }} as returns
inner join {{ ref('fact_sales') }} as sales using (sale_id)
where returns.customer_key != sales.customer_key
    or returns.product_key != sales.product_key
    or returns.original_sale_date != sales.sale_date
