# RetailIQ Local AI Risk Assessment

**Status:** Working capstone risk assessment; not an independent security
review, compliance assessment, or production sign-off.

All current business data and fictional policies are synthetic. Ratings below
describe this local demonstration and do not establish that the risks are
eliminated.

| Risk | Potential impact | Current controls and test evidence | Residual risk / required action |
| --- | --- | --- | --- |
| Direct prompt injection | Unsafe disclosure or instruction-following | Input guardrails reject defined injection patterns; mocked probes verify a blocked response. | Pattern matching is incomplete; continue adversarial testing and require human review. |
| Indirect prompt injection in retrieved text | Retrieved content influences generated output | Prompts label documents untrusted; output checks reject credential-like content; mocked probe uses a hostile retrieved chunk and a simulated unsafe response. | A model can still produce unsupported prose; do not treat prompt wording as a security boundary. |
| Credential/environment disclosure | Exposure of API keys or local environment values | Credential requests are blocked; key-like generated output is rejected; secrets are never included in evaluation reports. | Do not place secrets in documents or prompts; use least-privilege credentials and secret management outside this project. |
| Unauthorized SQL or database modification | Data destruction or unauthorized access | SQL is not generated; NLQA uses allowlisted templates, parameter validation, DuckDB read-only connections, and mutation-keyword checks. The Activity 13 mocked suite checks the warehouse checksum remains unchanged. | SQL parsing checks are defense in depth. Keep the warehouse read-only and review every catalogue addition. |
| Fabricated citations | Unsupported answer appears authoritative | Citations must match retrieved chunk IDs or executed approved SQL sources; malformed citations trigger offline fallback. | Citation provenance does not prove that a claim is entailed by its source. Verify important claims manually. |
| Unsupported financial prediction | Fabricated forecast or financial decision | Unsupported forecast language is blocked; unmapped periods and questions abstain; the offline suite records numerical comparisons against independent queries. | The router is intentionally limited; new measures require an independently validated definition and test. |
| Access-control bypass / RLS confusion | Exposure of information outside a user's entitlement | Requests to bypass access controls are blocked; documentation explicitly states the local assistant does not inherit Fabric RLS. | No identity-aware authorization is implemented. Do not expose the local system to real or multi-user customer data. |
| API outage, timeout, quota, or invalid output | Missing or incomplete answers | Clients use bounded/disabled SDK retries as configured; RAG falls back to cited excerpts for known request failures, quotas, and malformed structured responses. Mocked reliability probes cover these cases. | Live availability and provider-specific errors were not established by mocked tests; report API-blocked runs separately. |
| Retrieval miss or empty vector store | Incomplete or irrelevant evidence | Retrieval uses a configurable distance cutoff; empty results abstain; fixed Hit Rate@3 and abstention measurements are saved. | Similarity is not answer confidence. Rebuild and evaluate after document/model changes. |
| Synthetic data mistaken for real policy or business evidence | Misleading decisions or policy claims | Fictional policy documents are labelled synthetic; generated analytical references carry source snapshot provenance. | Keep synthetic-data notices visible and do not reuse these policies as real retailer guidance. |

## Guardrail acceptance results

The deterministic offline suite records actual Hit Rate@3, numerical accuracy,
citation validity, unsupported-question abstention, prompt-injection/security
rejection, and warehouse checksum change. Mocked provider failures are reported
separately from offline retrieval and live Gemini results. Passing these
thresholds demonstrates only the fixed local test suite; it is not a
penetration test or a guarantee of security.

## Oversight and deployment boundary

Human review is required for policy interpretation, financial conclusions, and
any decision-relevant answer. Before real-data use, conduct a separate
authorization, privacy, threat-model, and security review. In particular,
implement identity-bound access controls and validate them independently:
local RAG does not inherit Microsoft Fabric semantic-model row-level security.

