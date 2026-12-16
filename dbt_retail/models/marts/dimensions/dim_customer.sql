select
    customer_id as customer_key,
    customer_id,
    customer_segment,
    city,
    region,
    join_date
from {{ ref('stg_customers') }}
