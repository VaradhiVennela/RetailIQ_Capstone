with grain_counts as (
    select
        (select count(*) from {{ ref('stg_sales') }}) as source_sales,
        (select count(*) from {{ ref('int_sales_enriched') }}) as enriched_sales,
        (select count(distinct sale_id) from {{ ref('int_sales_enriched') }})
            as distinct_enriched_sales,
        (select count(*) from {{ ref('fact_sales') }}) as fact_sales,
        (select count(*) from {{ ref('stg_returns') }}) as source_returns,
        (select count(*) from {{ ref('int_returns_enriched') }}) as enriched_returns,
        (select count(distinct return_id) from {{ ref('int_returns_enriched') }})
            as distinct_enriched_returns,
        (select count(*) from {{ ref('fact_returns') }}) as fact_returns
)
select *
from grain_counts
where source_sales != enriched_sales
    or source_sales != distinct_enriched_sales
    or source_sales != fact_sales
    or source_returns != enriched_returns
    or source_returns != distinct_enriched_returns
    or source_returns != fact_returns
