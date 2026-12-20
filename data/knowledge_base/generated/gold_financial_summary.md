# Validated Gold reference: mart_revenue_summary

Source table: mart_revenue_summary
Snapshot fingerprint: sha256:f42c205831d666659a57d16749480b5f5f4e8b9340c2686c43046bb931d86620
Generated at UTC: 2026-12-18T10:35:35.761443+00:00
Source pipeline run ID: 7c3dd06f-08a5-4a49-a061-224e887426e3

This reference is generated from the validated one-row `mart_revenue_summary` Gold table. Values are read from that Parquet snapshot; they are synthetic demonstration data.

- Sales transactions: 5000
- Return events: 500
- Gross revenue on transaction dates: 6756895.91
- Refunds on return event dates: 424108.86
- Lifetime net revenue: 6332787.05

Lifetime net revenue is gross revenue less refunds over the full source window; it is not a monthly allocation.
