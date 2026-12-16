select
    cast(customer_id as varchar) as customer_id,
    cast(customer_segment as varchar) as customer_segment,
    cast(city as varchar) as city,
    cast(region as varchar) as region,
    cast(join_date as date) as join_date
from {{ source('retail_raw', 'customers') }}
