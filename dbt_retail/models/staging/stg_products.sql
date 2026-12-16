select
    cast(product_id as varchar) as product_id,
    cast(product_name as varchar) as product_name,
    cast(category as varchar) as category,
    {{ money_decimal('unit_price') }} as unit_price,
    {{ money_decimal('unit_cost') }} as unit_cost
from {{ source('retail_raw', 'products') }}
