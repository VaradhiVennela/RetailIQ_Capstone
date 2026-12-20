# RetailIQ security and governance

## Data classification

The repository uses deterministic synthetic customer, product, sales, return,
and policy data. It contains no production retailer or real personal data.
Fictional operational policies are labelled synthetic demonstration policies.
Do not replace them with actual company policies without authorization and
review.

## Local controls

- `.env`, private keys, local token-price configuration, Python caches,
  generated source/warehouse data, local vector storage, and monitoring logs
  are excluded from Git.
- NLQA chooses an approved query ID and validated parameters; it does not
  execute model-generated SQL. Templates are parameterized and DuckDB opens in
  read-only mode.
- RAG treats retrieved documents as untrusted evidence, validates structured
  output and citations, blocks the defined unsafe request classes, and
  abstains when evidence or a deterministic analytical mapping is absent.
- Monitoring omits raw prompts and credential values. Estimated API cost
  remains unavailable unless actual tokens and explicitly verified prices
  exist.
- Docker runs as a non-root user and mounts Gold, warehouse, and knowledge
  inputs read-only.

These are defense-in-depth controls for a synthetic local capstone. They do
not constitute a penetration test, identity system, privacy assessment, or
production authorization boundary.

## Fabric governance and RLS

The local assistant does **not** inherit Microsoft Fabric semantic-model RLS.
Regional filtering logic was tested, but native user-level enforcement was
blocked by SSO and has not been verified. Local guardrails are not a substitute
for identity-bound authorization. Do not expose the local assistant to real
customer data or describe it as production-secured.

Fabric role definitions, effective identity tests, lineage, endorsement, and
Power BI access controls require manual review in the actual Fabric tenant.
No cloud execution or reviewer sign-off is claimed by this repository.

## Secret handling

Keep actual API keys in a local ignored `.env` or approved secret manager.
Never paste secrets into prompts, source files, screenshots, logs, or
evaluation reports. The tracked `.env.example` contains configuration names
and placeholders only. Do not configure unverified token prices.
