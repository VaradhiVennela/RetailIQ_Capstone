select
    cast(return_id as varchar) as return_id,
    cast(sale_id as varchar) as sale_id,
    cast(return_date as date) as return_date,
    cast(return_quantity as bigint) as return_quantity,
    {{ money_decimal('refund_amount') }} as refund_amount,
    cast(return_reason as varchar) as return_reason
from {{ source('retail_raw', 'returns') }}
