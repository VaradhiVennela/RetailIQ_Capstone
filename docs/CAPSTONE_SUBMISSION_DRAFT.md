# RetailIQ capstone submission — draft

**Draft for review against the official submission form.** This is not a
reviewer sign-off, Fabric certification, or proof of cloud deployment. Confirm
every attachment against the final evidence index before submitting.

## 1. Project details

- **Project:** RetailIQ — AI-Powered Retail Intelligence Platform
- **Student:** Varadhi Vennela
- **Tracks:** BI Data Engineering (DE11/DE12), BI Microsoft Fabric
  (FB11/FB12), and secondary AIML GenAI (AI11/AI12)
- **Repository:** one integrated RetailIQ capstone repository

## 2. Problem statement

Retail reporting depends on trustworthy source data, reusable business
definitions, and clear reporting-date semantics. This capstone demonstrates
how a synthetic retail dataset can be validated, modelled into an analytical
warehouse, and queried with conventional BI and constrained local AI
interfaces. The challenge is to retain lineage, exact currency, and explicit
limitations across local engineering and planned Fabric/Power BI integration.

## 3. Use case and solution

The demonstration covers sales, customers, products, returns, gross revenue,
refunds, net revenue, and policy/document questions. The solution uses a
deterministic synthetic source generator; Python ingestion and quarantine;
DuckDB and dbt; a staged Fabric package and PySpark notebook sources; an
approved-query NLQA path; local Chroma retrieval; structured AI evaluations;
JSONL monitoring; and Docker/CI automation.

## 4. How the solution works

1. Synthetic CSV and SQLite inputs are validated and staged as typed Parquet.
2. Orchestration loads DuckDB sources, builds dbt models/tests, reconciles
   totals, and publishes Gold files with a readiness manifest.
3. Fabric preparation packages Bronze inputs, Silver references, and Gold
   files. Notebook sources are provided for later Fabric execution.
4. NLQA selects only approved query IDs and validated parameters; fixed SQL
   templates execute read-only. RAG returns cited offline evidence or optional
   Gemini wording; unsupported requests abstain.
5. Offline evaluation, guardrail tests, tracing, and CI use synthetic data.

## 5. Testing and actual results

Insert the latest values from [testing_and_results.md](testing_and_results.md)
and [final_validation.md](../evidence/19_final_validation/final_validation.md)
after reviewing the reports. Do not replace blocked or unverified statuses
with a passing claim.

The current verified synthetic baseline is gross revenue `6756895.91`,
refunds `424108.86`, and net revenue `6332787.05`. The baseline contains
5,000 sales, 250 customers, 100 products, and 500 returns; the nine Gold
datasets contain 6,345 rows. Offline RAG/AI metrics and test counts are
recorded as measured reports, not generalized accuracy guarantees.

## 6. Risks, limitations, and AI use

The business data and fictional policies are synthetic. Gemini is optional;
prior live evaluations were blocked by provider errors/quota and are not
reported as a successful baseline-versus-enhanced comparison. Local RAG does
not inherit Fabric RLS. Regional filter logic is not evidence of effective
user-level security; SSO blocked that verification. Fabric execution, Power BI
visuals, actual report name, lineage/endorsement, and performance benchmarks
require manual evidence. AI was used for development assistance and is
documented in [AI_USAGE_LOG.md](AI_USAGE_LOG.md).

## 7. Business value and learning outcomes

The project demonstrates a reproducible pattern for data-quality gates,
financial reconciliation, dimensional modelling, independent evaluation, and
traceable AI answers. The synthetic demonstration supports learning about
these techniques; it does not claim realized revenue, savings, forecast
improvement, or production business impact.

## 8. Execution instructions and attachments

See [README.md](../README.md), [RUNBOOK.md](RUNBOOK.md), and
[deployment.md](deployment.md) for setup and execution. Candidate attachments:

- Evidence inventory and activity reports listed in
  [EVIDENCE_INDEX.md](../evidence/EVIDENCE_INDEX.md).
- Official Fabric/Power BI exports and screenshots still to be supplied or
  manually verified.
- The final CI run URL and downloaded artifacts once GitHub Actions has run
  from the connected remote repository.

This draft must be reconciled with the official template and available
screenshots before submission.
