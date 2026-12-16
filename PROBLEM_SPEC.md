# RetailIQ Problem Specification — Draft

**Status:** Draft for project discussion; no reviewer approval is claimed.

## Problem

RetailIQ is a capstone for demonstrating a reproducible retail data workflow:
synthetic source creation, validation and staging, dimensional modelling,
warehouse reconciliation, and preparation of local Gold datasets for future
analytics platform integration.

## Scope of Activity 04

Activity 04 loads the accepted Activity 03 Parquet outputs into a persistent
DuckDB raw schema, builds dbt staging/intermediate/dimensional/analytical
models, checks quality and baseline reconciliation, exports tested Gold Parquet
datasets, and records sanitized evidence.

## Synthetic baseline

The baseline contains 5,000 sales, 250 customers, 100 products, and 500
returns. Expected financial totals are gross revenue `6756895.91`, refunds
`424108.86`, and net revenue `6332787.05`. All records are generated; no real
customer data is in scope.

## Out of scope

Activity 04 does not deploy to Microsoft Fabric, create Power BI reports, or
implement AI/ML features. Those are future project activities.
