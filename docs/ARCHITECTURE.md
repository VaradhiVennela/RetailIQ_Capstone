# RetailIQ Architecture — Draft

**Status:** Working technical description; not reviewed or approved.

All current business data is deterministic and synthetic. No real personal
information or production retailer data is used.

## Activity 03 to Activity 04 flow

```text
data/raw/sales.csv -------------------------+
data/raw/retail_operations.db --------------+--> Activity 03 validation
                                                   |
                                     data/processed/*.parquet
                                                   |
                         scripts/load_dbt_sources.py
                                                   |
                             DuckDB raw schema
                                                   |
               dbt staging views -> intermediate views
                                                   |
                  dimensions + transaction facts
                                                   |
                               analytics marts
                         /                     \
      warehouse_reconciliation.json       data/gold/*.parquet
                                               + manifest.json
                                                   ^
                                                   |
                                          Activity 05 orchestration
```

The persistent analytical database is `data/warehouse/retailiq.duckdb`.
`dbt_retail/profiles.yml` uses a project-root-relative path, so the documented
commands are run from the repository root on Windows or Linux.

## dbt model layers

- **Raw:** Explicitly typed replacements of the four Activity 03 Parquet
  datasets in DuckDB schema `raw`.
- **Staging:** One typed view per source table; dates are `DATE` and money is
  `DECIMAL(18,2)`.
- **Intermediate:** Enriched sales and returns. Each lookup is many-to-one on a
  validated unique key. Returns obtain customer/product keys and the original
  transaction date through the unique sale identifier.
- **Dimensions:** Current-state customer and product dimensions plus a
  continuous date dimension spanning all observed sale and return dates.
  Customer/product natural keys are used as stable dimension keys.
- **Facts:** `fact_sales` has one row per sale; `fact_returns` has one row per
  return. Both use the same customer/product keys. Refund facts retain both the
  return event date and original sale date.
- **Analytics:** Summary, monthly, regional, and product models aggregate
  sales and returns independently before combining measures.

Customer and product dimensions are Type 1. This static baseline has no source
history or effective-dated attribute snapshots, so Type 2 versions would be
fabricated historical states rather than preserved data.

## Revenue date semantics

Sales gross revenue and quantity are transaction-date metrics. Refund totals
and return quantities are return-date event metrics. The monthly model has a
`reporting_basis` column and separate rows for the two date streams; its
transaction-date return rate is a sale-cohort ratio. Lifetime net revenue is
the total gross revenue less total refunds across the complete source window,
not a per-month allocation.

## Validation and delivery

dbt schema and singular tests check key uniqueness, required values,
relationships, record counts, date and quantity constraints, calculations,
join grain, baseline reconciliation, and date-dimension coverage.
`scripts/verify_warehouse.py` independently checks source/fact/dimension counts,
keys, relationships, and baseline financial totals, then saves sanitized results
under `evidence/05_dbt_modelling/`.

`scripts/export_gold.py` exports only after it finds a successful dbt build
result. It writes the tested facts, dimensions, and marts as Parquet into
`data/gold/` and creates a manifest with schemas, counts, totals, and source
run provenance. The exports are for future Microsoft Fabric Lakehouse
integration; no cloud deployment is performed by Activity 04.

## Operational commands

Run from the repository root with the project environment active:

```powershell
python scripts/load_dbt_sources.py
dbt debug --project-dir dbt_retail --profiles-dir dbt_retail
dbt build --project-dir dbt_retail --profiles-dir dbt_retail
dbt docs generate --project-dir dbt_retail --profiles-dir dbt_retail
python scripts/verify_warehouse.py
python scripts/export_gold.py
python -m pytest
```

## Activity 05 orchestration and readiness

`python -m orchestration.pipeline` executes the existing source validation,
ingestion, DuckDB load, dbt build/tests, warehouse reconciliation, and Gold
export components sequentially. The orchestrator calls these existing
components rather than implementing a second version of their business rules.
It uses the project virtual environment and repository-relative paths, and
does not regenerate source datasets during normal execution.

Each pipeline run has a UUID and a structured report under
`evidence/07_orchestration/runs/`, including task timing, attempts, errors,
source/output counts, and financial reconciliation. Failures stop dependent
tasks, return a non-zero command status, and produce a local JSON alert under
`evidence/07_orchestration/alerts/`. Alerts are not externally delivered.
Retryable failures use at most three attempts with exponential backoff;
validation and schema failures are terminal. Task timeouts can be overridden
using repeated `--timeout TASK=SECONDS` options. An exclusive lock prevents
overlapping runs; stale locks require operator inspection rather than
automatic deletion.

Gold files are first written to a run-specific staging directory. Their
dataset set, schemas, record counts, source run ID, and financial totals are
checked against ingestion and warehouse evidence. The readiness manifest is
removed before replacing the published data and is published last, only after
all checks pass. Therefore a partial publication has no readiness manifest.
An earlier successful Gold export remains the last ready set if a failure
occurs before publication begins.

`evidence/07_orchestration/idempotency_verification.json` records the actual
comparison of two consecutive runs over unchanged synthetic sources,
including logical contents of all nine Gold datasets, key uniqueness, counts,
and baseline financial totals.

See [RUNBOOK.md](RUNBOOK.md) for execution, failure investigation, safe reruns,
and recovery steps.
