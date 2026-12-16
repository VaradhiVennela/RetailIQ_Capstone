select 'sale_date_or_customer_join_date' as failed_check, sales.sale_id as record_id
from {{ ref('fact_sales') }} as sales
inner join {{ ref('dim_customer') }} as customer
    on sales.customer_key = customer.customer_key
where sales.sale_date < date '2025-01-01'
    or sales.sale_date > date '2025-12-31'
    or customer.join_date > sales.sale_date

union all

select 'return_date_before_sale', returns.return_id
from {{ ref('fact_returns') }} as returns
where returns.return_date < returns.original_sale_date
