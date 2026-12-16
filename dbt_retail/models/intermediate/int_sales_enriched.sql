select
    sales.sale_id,
    sales.customer_id,
    sales.product_id,
    sales.sale_date,
    sales.quantity,
    sales.unit_price,
    sales.gross_amount,
    sales.payment_method,
    customers.customer_segment,
    customers.city,
    customers.region,
    customers.join_date,
    products.product_name,
    products.category,
    products.unit_cost,
    cast(sales.quantity * products.unit_cost as decimal(18, 2)) as sales_cost,
    cast(sales.gross_amount - sales.quantity * products.unit_cost as decimal(18, 2))
        as gross_profit_before_returns
from {{ ref('stg_sales') }} as sales
inner join {{ ref('stg_customers') }} as customers
    on sales.customer_id = customers.customer_id
inner join {{ ref('stg_products') }} as products
    on sales.product_id = products.product_id
