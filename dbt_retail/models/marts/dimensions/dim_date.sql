with source_dates as (
    select sale_date as date_day from {{ ref('stg_sales') }}
    union all
    select return_date as date_day from {{ ref('stg_returns') }}
),
date_bounds as (
    select min(date_day) as min_date, max(date_day) as max_date
    from source_dates
),
calendar as (
    select cast(generated_date as date) as date_day
    from date_bounds,
        lateral generate_series(
            min_date,
            max_date,
            interval '1 day'
        ) as dates(generated_date)
)
select
    cast(strftime(date_day, '%Y%m%d') as integer) as date_key,
    date_day,
    extract(day from date_day)::integer as day_of_month,
    extract(dayofweek from date_day)::integer as day_of_week,
    strftime(date_day, '%A') as day_name,
    extract(month from date_day)::integer as month_number,
    strftime(date_day, '%B') as month_name,
    extract(quarter from date_day)::integer as quarter_number,
    extract(year from date_day)::integer as year_number,
    extract(dayofyear from date_day)::integer as day_of_year,
    extract(dayofweek from date_day) in (0, 6) as is_weekend
from calendar
