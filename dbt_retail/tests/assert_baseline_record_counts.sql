with expected as (
    select 'sales' as table_name, 5000 as expected_count
    union all select 'customers', 250
    union all select 'products', 100
    union all select 'returns', 500
),
actual as (
    select 'sales' as table_name, count(*) as actual_count
    from {{ source('retail_raw', 'sales') }}
    union all
    select 'customers', count(*) from {{ source('retail_raw', 'customers') }}
    union all
    select 'products', count(*) from {{ source('retail_raw', 'products') }}
    union all
    select 'returns', count(*) from {{ source('retail_raw', 'returns') }}
)
select expected.table_name, expected.expected_count, actual.actual_count
from expected
inner join actual using (table_name)
where expected.expected_count != actual.actual_count
