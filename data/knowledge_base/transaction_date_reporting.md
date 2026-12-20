# Transaction-date reporting

Sales gross revenue, sales cost, quantities sold, and gross profit are
attributed to `fact_sales.sale_date`. A monthly sales report groups those
measures by the sale transaction month and uses the `transaction_date`
reporting basis.

The monthly mart grain is one row per month and reporting basis. Return
quantities shown on a transaction-date row are associated with the sale cohort
for return-rate analysis; they are not a replacement for return-event-date
reporting.
