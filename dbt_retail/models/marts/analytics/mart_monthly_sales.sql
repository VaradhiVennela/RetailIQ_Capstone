with returns_by_sale as (
    select
        sale_id,
        sum(return_quantity)::bigint as returned_quantity
    from {{ ref('fact_returns') }}
    group by sale_id
),
sales_by_transaction_month as (
    select
        date_trunc('month', sales.sale_date)::date as period_start_date,
        'transaction_date'::varchar as reporting_basis,
        sum(sales.gross_revenue)::decimal(18, 2) as gross_revenue,
        cast(null as decimal(18, 2)) as total_refunds,
        sum(sales.quantity)::bigint as total_sales_quantity,
        sum(coalesce(returns.returned_quantity, 0))::bigint
            as total_returned_quantity,
        cast(
            sum(coalesce(returns.returned_quantity, 0))
            as decimal(18, 6)
        ) / nullif(sum(sales.quantity), 0) as return_rate_by_quantity,
        sum(sales.gross_profit_before_returns)::decimal(18, 2)
            as gross_profit_before_returns
    from {{ ref('fact_sales') }} as sales
    left join returns_by_sale as returns on sales.sale_id = returns.sale_id
    group by 1
),
returns_by_return_month as (
    select
        date_trunc('month', return_date)::date as period_start_date,
        'return_date'::varchar as reporting_basis,
        cast(null as decimal(18, 2)) as gross_revenue,
        sum(refund_amount)::decimal(18, 2) as total_refunds,
        cast(null as bigint) as total_sales_quantity,
        sum(return_quantity)::bigint as total_returned_quantity,
        cast(null as decimal(18, 6)) as return_rate_by_quantity,
        cast(null as decimal(18, 2)) as gross_profit_before_returns
    from {{ ref('fact_returns') }}
    group by 1
)
select * from sales_by_transaction_month
union all
select * from returns_by_return_month
