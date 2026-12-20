# Reporting guidelines

Use transaction dates for sales revenue, sales cost, and units sold. Use
return event dates for refunds and return-event measures. The monthly mart
distinguishes these streams with `transaction_date` and `return_date` basis
values.

Keep the documented grain in view: `fact_sales` is one row per sale,
`fact_returns` is one row per return, and `mart_monthly_sales` is one row per
month and reporting basis. Sales and returns are aggregated independently
before they are combined in analytics models.

Use exact decimal monetary columns for currency. State whether a metric is
lifetime, transaction-date, return-date, or sale-cohort based. If the
available query catalogue or validated evidence does not support a requested
figure, report it as unavailable instead of estimating it.
