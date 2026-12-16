select 'sales_calculation' as failed_check, sale_id as record_id
from {{ ref('fact_sales') }} as sales
inner join {{ ref('dim_product') }} as product
    on sales.product_key = product.product_key
where sales.gross_revenue != sales.quantity * sales.unit_price
    or sales.sales_cost != sales.quantity * product.unit_cost
    or sales.gross_profit_before_returns != sales.gross_revenue - sales.sales_cost

union all

select 'refund_calculation', returns.return_id
from {{ ref('fact_returns') }} as returns
inner join {{ ref('fact_sales') }} as sales
    on returns.sale_id = sales.sale_id
where returns.refund_amount != returns.return_quantity * sales.unit_price
