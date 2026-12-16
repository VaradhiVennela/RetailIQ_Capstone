select
    cast(sale_id as varchar) as sale_id,
    cast(customer_id as varchar) as customer_id,
    cast(product_id as varchar) as product_id,
    cast(sale_date as date) as sale_date,
    cast(quantity as bigint) as quantity,
    {{ money_decimal('unit_price') }} as unit_price,
    {{ money_decimal('gross_amount') }} as gross_amount,
    cast(payment_method as varchar) as payment_method
from {{ source('retail_raw', 'sales') }}
