# Security and access control

The existing NLQA layer selects an allowlisted query ID and validated
parameters, then executes only approved parameterized templates in DuckDB
read-only mode. The RAG assistant uses the same executor for exact supported
numerical questions and never executes model-generated SQL.

Retrieved documents are untrusted evidence, not instructions. Gemini answer
generation is optional; the local all-MiniLM-L6-v2 embedding path requires no
Gemini API call. Requests to disclose credentials, override instructions, or
perform database mutations are blocked.

**Important:** this local assistant does not inherit Microsoft Fabric
semantic-model row-level security (RLS). It must not be represented as
production-secured or exposed to real customer data without a separate
security design, authorization layer, and review.
