# RetailIQ Synthetic Data Dictionary

The generator creates deterministic, fully synthetic data using Python's standard
library and seed `42`. No real customer or other personal information is used.
Money is stored as two-decimal text values to preserve exact decimal amounts.

## `data/raw/sales.csv`

| Column | Description |
| --- | --- |
| `sale_id` | Unique sale identifier (primary key). |
| `customer_id` | Customer identifier; references `customers.customer_id`. |
| `product_id` | Product identifier; references `products.product_id`. |
| `sale_date` | Sale date in ISO format, within 2025 and no earlier than the customer's join date. |
| `quantity` | Positive number of units purchased. |
| `unit_price` | Original per-unit selling price. |
| `gross_amount` | `quantity` multiplied by `unit_price`. |
| `payment_method` | Synthetic payment category. |

## `data/raw/retail_operations.db`

The SQLite database contains these tables. The generator enables foreign-key
enforcement on its SQLite connection; primary and foreign key relationships are
declared in the schema.

### `customers` (250 rows)

| Column | Description |
| --- | --- |
| `customer_id` | Unique customer identifier (primary key). |
| `customer_segment` | Synthetic segment label. |
| `city` | Synthetic city label. |
| `region` | Synthetic region label. |
| `join_date` | Customer join date in ISO format. |

### `products` (100 rows)

| Column | Description |
| --- | --- |
| `product_id` | Unique product identifier (primary key). |
| `product_name` | Generated synthetic product label. |
| `category` | Product category. |
| `unit_price` | Selling price per unit. |
| `unit_cost` | Cost per unit, strictly below selling price. |

### `sales` (5,000 rows)

Contains the same fields and meanings as `data/raw/sales.csv`. Customer and
product identifiers are foreign keys. Including sales enables return records to
reference their source transaction.

### `returns` (500 rows)

| Column | Description |
| --- | --- |
| `return_id` | Unique return identifier (primary key). |
| `sale_id` | Returned sale identifier (unique foreign key); each return is for a distinct sale. |
| `return_date` | Return date in ISO format, on or after the sale date. |
| `return_quantity` | Positive returned quantity, no greater than the purchased quantity. |
| `refund_amount` | `return_quantity` multiplied by the original sale unit price. |
| `return_reason` | Synthetic return reason category. |

## Generation summary

`evidence/02_data_sources/data_generation_summary.json` records the generated
row counts and the exact gross revenue, refunds, and net revenue for the run.

## Activity 04: DuckDB warehouse

The validated Parquet datasets are loaded with explicit types into the `raw`
schema of `data/warehouse/retailiq.duckdb`. dbt staging views are named
`stg_sales`, `stg_customers`, `stg_products`, and `stg_returns`; all monetary
columns use `DECIMAL(18,2)`.

### Dimensions and facts

| Model | Grain and key | Description |
| --- | --- | --- |
| `dim_customer` | One row per `customer_key` | Current synthetic customer attributes. Uses the stable customer natural key. |
| `dim_product` | One row per `product_key` | Current product attributes and documented synthetic unit price/cost. Uses the stable product natural key. |
| `dim_date` | One row per `date_key` (`YYYYMMDD`) | Continuous day-level calendar from the minimum through maximum sale or return date. Includes day, month, quarter, year, and weekend attributes. |
| `fact_sales` | One row per `sale_id` | Sale-date transaction quantities, gross revenue, cost, and gross profit before returns. |
| `fact_returns` | One row per `return_id` | Return-date refund and quantity, original sale date, and customer/product keys inherited from the originating sale. |

Customer and product dimensions use SCD Type 1/current-state attributes. The
baseline is static synthetic data and contains no historical customer or product
snapshots; adding historical version rows would imply source history that does
not exist.

### Metric definitions and date basis

- **Gross revenue:** Sum of sale quantity times original unit price, reported
  on the transaction's `sale_date`.
- **Total refunds:** Sum of return quantity times original sale unit price,
  reported on the actual `return_date`.
- **Net revenue:** Lifetime gross revenue less lifetime refunds. This
  cross-period lifetime metric is not a period-level allocation.
- **Total sales quantity:** Units purchased on transaction-date sales.
- **Total returned quantity:** Units from return transactions, on return date
  unless explicitly computed as a sale cohort.
- **Return rate by quantity:** Returned units divided by sold units. The monthly
  `transaction_date` row uses returns associated with the sales cohort; the
  monthly `return_date` row contains event refunds and returned units without
  attributing them to the sale month.
- **Gross profit before returns:** Gross revenue less quantity multiplied by
  the synthetic product unit cost; refunds are not deducted.

`mart_monthly_sales` keeps separate `transaction_date` and `return_date` rows.
Refunds are never silently shifted into the original sale month. Regional,
product, and lifetime summary marts aggregate the sales and return facts
independently before combining their respective aggregates.

The tested dimensions, facts, and marts are exported as local Parquet files
under `data/gold/`; `data/gold/manifest.json` describes each exported schema,
record count, source ingestion run ID, and financial totals. These are local
staging artifacts for later Fabric integration, not evidence of a Fabric
deployment.
