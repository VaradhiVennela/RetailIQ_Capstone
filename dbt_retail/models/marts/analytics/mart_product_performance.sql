with sales_by_product as (
    select
        product_key,
        sum(gross_revenue)::decimal(18, 2) as gross_revenue_transaction_date,
        sum(quantity)::bigint as total_sales_quantity,
        sum(gross_profit_before_returns)::decimal(18, 2)
            as gross_profit_before_returns
    from {{ ref('fact_sales') }}
    group by product_key
),
returns_by_product as (
    select
        product_key,
        sum(refund_amount)::decimal(18, 2) as total_refunds_return_date,
        sum(return_quantity)::bigint as total_returned_quantity
    from {{ ref('fact_returns') }}
    group by product_key
)
select
    product.product_key,
    product.product_id,
    product.product_name,
    product.category,
    product.unit_price,
    product.unit_cost,
    coalesce(sales.gross_revenue_transaction_date, 0)::decimal(18, 2)
        as gross_revenue_transaction_date,
    coalesce(returns.total_refunds_return_date, 0)::decimal(18, 2)
        as total_refunds_return_date,
    coalesce(sales.total_sales_quantity, 0)::bigint as total_sales_quantity,
    coalesce(returns.total_returned_quantity, 0)::bigint
        as total_returned_quantity,
    cast(coalesce(returns.total_returned_quantity, 0) as decimal(18, 6))
        / nullif(sales.total_sales_quantity, 0) as return_rate_by_quantity,
    coalesce(sales.gross_profit_before_returns, 0)::decimal(18, 2)
        as gross_profit_before_returns
from {{ ref('dim_product') }} as product
left join sales_by_product as sales using (product_key)
left join returns_by_product as returns using (product_key)
