# RetailIQ Capstone

RetailIQ is a synthetic-data capstone project. All retail source data in this
repository is generated and contains no real personal information.

## Activity 03: source ingestion

The ingestion pipeline extracts sales from `data/raw/sales.csv`, and customers,
products, and returns from `data/raw/retail_operations.db`. It validates source
schemas and business rules, quarantines rejected records, and replaces local
Parquet staging outputs in `data/processed/`. Run-specific audit reports are
written under `evidence/03_data_ingestion/`.

Use the project Python environment (Python 3.12 or newer) and install the
declared dependencies, then run:

```powershell
python -m ingestion.pipeline
python -m pytest
ruff check .
```

The ingestion command exits non-zero on extraction, schema, reconciliation, or
loading failures. Its latest audit is
`evidence/03_data_ingestion/ingestion_summary.json`; each execution also gets a
unique report under `evidence/03_data_ingestion/runs/`.

The Parquet outputs are local staging files for later integration work. This
activity does not implement the dbt, Fabric, Power BI, or AI/ML layers.

## Activities 04–05: warehouse and orchestration

Activity 04 builds the DuckDB/dbt warehouse, runs model tests and independent
financial reconciliation, and exports nine tested dimensions, facts, and
analytics datasets to `data/gold/`. The exports are local files for future
Microsoft Fabric integration; no Fabric deployment is performed.

Activity 05 orchestrates the existing project commands in dependency order:
source checks, ingestion, DuckDB source loading, dbt build, warehouse
reconciliation, Gold export, and final audit/publication. It uses the project
`.venv`, does not regenerate source data, and exits non-zero on failure. Retry
limits, backoff, timeouts, locking, run reports, local failure alerts, and
manifest-last publication are described in [docs/RUNBOOK.md](docs/RUNBOOK.md).
Failure alerts are saved locally; no email or external notification is sent.

Run the complete pipeline from the repository root with the project environment:

```powershell
python -m orchestration.pipeline
```

For example, task timeouts can be overridden with
`--timeout dbt_build=1200 --timeout ingestion=600`. Do not run
`scripts/generate_data.py` as part of routine orchestration; source datasets
are generated separately and are expected to remain synthetic.

Each run writes an audit report to `evidence/07_orchestration/runs/`. Failed
runs also write a structured local alert to
`evidence/07_orchestration/alerts/`. A Gold manifest is published only after
the staged exports, reconciliation evidence, and financial totals pass final
validation. Two-run content comparison evidence is stored at
`evidence/07_orchestration/idempotency_verification.json`.

Run automated checks from the same environment:

```powershell
python -m pytest
ruff check .
```