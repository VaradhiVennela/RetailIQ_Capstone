# Revenue definitions

## Gross revenue

Gross revenue is the sum of `fact_sales.gross_revenue` and is reported on the
sale transaction date. At source grain, gross sales amount equals quantity
multiplied by the original unit selling price.

## Refunds and net revenue

Refunds are summed from `fact_returns.refund_amount` on the return event date.
The lifetime net revenue measure is lifetime gross revenue minus lifetime
refunds across the complete source window. It is not a monthly allocation.
Monthly sales and refund measures use separate date-basis rows.
