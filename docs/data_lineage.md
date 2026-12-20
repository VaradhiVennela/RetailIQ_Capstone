# RetailIQ data lineage

All business records and fictional policy content are synthetic. The
deterministic source generator uses seed 42. The detailed source columns and
metric definitions are in [DATA_DICTIONARY.md](DATA_DICTIONARY.md).

## Local analytical path

```text
data/raw/sales.csv
data/raw/retail_operations.db
    -> ingestion extraction, validation, quarantine and audit
data/processed/*.parquet
    -> DuckDB raw schema
    -> dbt staging and intermediate models
    -> dbt facts, dimensions and analytics marts
data/gold/*.parquet + data/gold/manifest.json
    -> NLQA approved query templates / Gold-derived RAG references
```

The current source counts are 5,000 sales, 250 customers, 100 products, and
500 returns (5,850 source rows when each source table is counted once).
The Gold export contains nine datasets and 6,345 rows. Ingestion audits,
orchestration run reports, warehouse reconciliation, the Gold manifest, and
the two-run logical-content comparison record the local lineage and financial
reconciliation.

Sales revenue and quantity are attributed to transaction date. Refunds and
returned quantities are attributed to return-event date. The monthly mart
keeps these reporting bases separate; lifetime net revenue is gross revenue
minus refunds over the full dataset, not a month-level allocation.

## Fabric preparation boundary

`scripts/prepare_fabric_upload.py` builds a local package containing original
synthetic Bronze inputs, Silver reference Parquet, Gold exports, checksums,
counts, and source-run provenance. Four PySpark notebook sources implement
Bronze ingestion, Silver validation/quarantine, Gold publication, and
cross-layer validation.

The initial OneLake transfer and notebook execution remain manual. The local
manifest does not prove that Bronze, Silver, quarantine, or Gold Delta tables
were created in Fabric. Cloud lineage, endorsement, and Power BI consumption
must be evidenced in the target service.

Gold-derived knowledge references include their source table, snapshot
fingerprint, generation timestamp, and pipeline provenance. Vector chunks
retain document and section metadata; assistant traces identify request and
execution stages without storing raw prompts by default.
