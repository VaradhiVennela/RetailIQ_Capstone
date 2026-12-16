with sales_by_region as (
    select
        customer.region,
        sum(sales.gross_revenue)::decimal(18, 2) as gross_revenue_transaction_date,
        sum(sales.quantity)::bigint as total_sales_quantity,
        sum(sales.gross_profit_before_returns)::decimal(18, 2)
            as gross_profit_before_returns
    from {{ ref('fact_sales') }} as sales
    inner join {{ ref('dim_customer') }} as customer
        on sales.customer_key = customer.customer_key
    group by customer.region
),
returns_by_region as (
    select
        customer.region,
        sum(returns.refund_amount)::decimal(18, 2) as total_refunds_return_date,
        sum(returns.return_quantity)::bigint as total_returned_quantity
    from {{ ref('fact_returns') }} as returns
    inner join {{ ref('dim_customer') }} as customer
        on returns.customer_key = customer.customer_key
    group by customer.region
)
select
    coalesce(sales.region, returns.region) as region,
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
from sales_by_region as sales
full outer join returns_by_region as returns using (region)
