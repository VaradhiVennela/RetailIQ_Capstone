# RetailIQ Risk Assessment — Draft

**Status:** Draft for project discussion; no reviewer approval is claimed.

| Risk | Impact | Mitigation in this activity |
| --- | --- | --- |
| Synthetic-only baseline mistaken for production data | Incorrect decisions or claims | Label the baseline and generated outputs as synthetic; avoid claiming real-world coverage. |
| Monetary precision loss | Incorrect revenue, refund, or margin totals | Use DECIMAL in DuckDB/dbt, decimal Parquet inputs, and exact baseline reconciliation. |
| Join fan-out | Inflated financial measures | Preserve transaction grain, use unique natural keys, pre-aggregate separate facts, and test model grain and reconciliation. |
| Refund attributed to sale period | Misleading monthly reporting | Keep return date and original sale date; separate monthly transaction-date and return-date rows. |
| Source or model drift | Missing or duplicated records | Validate exact baseline counts, key integrity, and source-to-target reconciliation. |
| Local warehouse or output files accidentally committed | Repository bloat or unintended data exposure | Ignore generated DuckDB, Parquet, dbt target/package directories, and local logs; keep sanitized evidence. |
| Local outputs mistaken for cloud deployment | Misrepresented project status | Document Gold files as local Fabric integration inputs; no Fabric deployment is performed here. |
| Current-state dimensions used for historical analysis | Inaccurate historical attributes | Document Type 1 scope and the lack of historical synthetic snapshots; do not imply Type 2 history. |

Residual risks and review status remain open for project stakeholders.
