with source_bounds as (
    select
        least(
            (select min(sale_date) from {{ ref('stg_sales') }}),
            (select min(return_date) from {{ ref('stg_returns') }})
        ) as min_date,
        greatest(
            (select max(sale_date) from {{ ref('stg_sales') }}),
            (select max(return_date) from {{ ref('stg_returns') }})
        ) as max_date
),
date_stats as (
    select
        min(date_day) as min_date,
        max(date_day) as max_date,
        count(*) as date_count,
        count(distinct date_day) as distinct_date_count
    from {{ ref('dim_date') }}
)
select *
from source_bounds
cross join date_stats
where source_bounds.min_date != date_stats.min_date
    or source_bounds.max_date != date_stats.max_date
    or date_stats.date_count != date_stats.distinct_date_count
    or date_stats.date_count != date_diff('day', source_bounds.min_date, source_bounds.max_date) + 1
