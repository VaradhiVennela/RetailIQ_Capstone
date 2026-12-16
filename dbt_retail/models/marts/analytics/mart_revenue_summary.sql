with sales_totals as (
    select
        count(*) as sale_count,
        sum(gross_revenue)::decimal(18, 2) as gross_revenue_transaction_date,
        sum(quantity)::bigint as total_sales_quantity,
        sum(gross_profit_before_returns)::decimal(18, 2)
            as gross_profit_before_returns
    from {{ ref('fact_sales') }}
),
return_totals as (
    select
        count(*) as return_count,
        sum(refund_amount)::decimal(18, 2) as total_refunds_return_date,
        sum(return_quantity)::bigint as total_returned_quantity
    from {{ ref('fact_returns') }}
)
select
    sales_totals.sale_count,
    return_totals.return_count,
    sales_totals.gross_revenue_transaction_date,
    return_totals.total_refunds_return_date,
    cast(
        sales_totals.gross_revenue_transaction_date
        - return_totals.total_refunds_return_date
        as decimal(18, 2)
    ) as net_revenue_lifetime,
    sales_totals.total_sales_quantity,
    return_totals.total_returned_quantity,
    cast(
        return_totals.total_returned_quantity
        as decimal(18, 6)
    ) / nullif(sales_totals.total_sales_quantity, 0) as return_rate_by_quantity,
    sales_totals.gross_profit_before_returns
from sales_totals
cross join return_totals
