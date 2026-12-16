with counts as (
    select 'sales' as table_name, 5000 as expected_count,
        (select count(*) from {{ source('retail_raw', 'sales') }}) as source_count,
        (select count(*) from {{ ref('stg_sales') }}) as staging_count,
        (select count(*) from {{ ref('int_sales_enriched') }}) as intermediate_count,
        (select count(*) from {{ ref('fact_sales') }}) as target_count
    union all
    select 'customers', 250,
        (select count(*) from {{ source('retail_raw', 'customers') }}),
        (select count(*) from {{ ref('stg_customers') }}),
        (select count(*) from {{ ref('dim_customer') }}),
        (select count(*) from {{ ref('dim_customer') }})
    union all
    select 'products', 100,
        (select count(*) from {{ source('retail_raw', 'products') }}),
        (select count(*) from {{ ref('stg_products') }}),
        (select count(*) from {{ ref('dim_product') }}),
        (select count(*) from {{ ref('dim_product') }})
    union all
    select 'returns', 500,
        (select count(*) from {{ source('retail_raw', 'returns') }}),
        (select count(*) from {{ ref('stg_returns') }}),
        (select count(*) from {{ ref('int_returns_enriched') }}),
        (select count(*) from {{ ref('fact_returns') }})
)
select *
from counts
where expected_count != source_count
    or expected_count != staging_count
    or expected_count != intermediate_count
    or expected_count != target_count
