with actual as (
    select
        (select sum(gross_amount)::decimal(18, 2)
         from {{ source('retail_raw', 'sales') }}) as source_gross,
        (select sum(gross_revenue)::decimal(18, 2)
         from {{ ref('fact_sales') }}) as fact_gross,
        (select sum(refund_amount)::decimal(18, 2)
         from {{ source('retail_raw', 'returns') }}) as source_refunds,
        (select sum(refund_amount)::decimal(18, 2)
         from {{ ref('fact_returns') }}) as fact_refunds,
        (select net_revenue_lifetime from {{ ref('mart_revenue_summary') }})
            as mart_net
)
select *
from actual
where source_gross != 6756895.91
    or fact_gross != source_gross
    or source_refunds != 424108.86
    or fact_refunds != source_refunds
    or mart_net != source_gross - source_refunds
    or mart_net != 6332787.05
