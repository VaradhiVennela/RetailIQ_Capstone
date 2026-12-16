select 'non_positive_sale_quantity' as failed_check, sale_id as record_id
from {{ ref('fact_sales') }}
where quantity <= 0

union all

select 'non_positive_return_quantity', return_id
from {{ ref('fact_returns') }}
where return_quantity <= 0

union all

select 'return_quantity_exceeds_sale', returns.return_id
from {{ ref('fact_returns') }} as returns
inner join {{ ref('fact_sales') }} as sales using (sale_id)
where returns.return_quantity > sales.quantity

union all

select 'product_cost_not_below_price', product_key
from {{ ref('dim_product') }}
where unit_cost >= unit_price
