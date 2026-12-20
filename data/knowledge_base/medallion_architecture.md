# Medallion architecture

The project prepares original CSV and SQLite values as Fabric Bronze inputs,
validated Activity 03 Parquet as Silver comparison references, and existing
dbt-tested Parquet exports as Gold inputs. The local package records hashes,
schemas, counts, source mappings, and reconciliation results.

The PySpark sources under `fabric/notebooks/` are intended for a Fabric
Lakehouse session. Local preparation does not upload files to OneLake and
does not execute those notebooks. The Gold export originates from the
existing tested dbt models; the preparation script does not independently
recalculate those models.

Flat table names use `bronze_`, `silver_`, and `gold_` prefixes. For a
schema-enabled Lakehouse SQL endpoint, the architecture documentation directs
users to qualify tables with `dbo.` when needed.
