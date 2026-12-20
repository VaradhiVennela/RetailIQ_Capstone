# RetailIQ Local AI Model Card

**Status:** Capstone documentation; not a certification or reviewer approval.

## System overview

RetailIQ combines two existing local AI paths:

- The NLQA query selector can use Gemini to choose a query ID and parameters
  from the approved catalogue. Its answer values are calculated by static,
  parameterized SQL in read-only DuckDB mode.
- The RAG assistant uses local Chroma retrieval and can optionally use Gemini
  to write prose grounded in retrieved chunks. Offline mode returns cited
  source excerpts and makes no Gemini request.
- Activity 13 evaluates retrieval, deterministic analytical answers,
  unsupported-question abstention, and security guardrails. Its offline
  acceptance mode does not call Gemini.

## Models and configuration

| Component | Configuration |
| --- | --- |
| Embeddings | ChromaDB `all-MiniLM-L6-v2` ONNX embedding function, executed locally; 384-dimensional vectors. |
| Vector index | ChromaDB persistent collection `retailiq_knowledge`, cosine distance, default top-k 3, configured chunk limit 180 tokenizer tokens, abstention distance 0.65. |
| Gemini model | Selected with `GEMINI_MODEL`; no model name is hardcoded or claimed available for every API project. |
| Gemini credentials | `GEMINI_API_KEY`, read only by the optional clients; never stored in evaluation reports. |
| Structured outputs | JSON responses validated by the existing Pydantic models. NLQA selects only allowlisted query IDs and parameters; RAG citations must match retrieved chunks. |
| Generation | Temperature 0; Gemini HTTP timeout 30,000 ms. NLQA allows at most two total attempts for transient failures; RAG answer generation does not enable an additional retry loop. |

The local embedding model is not fine-tuned. Business documents and reference
data are synthetic or project-authored technical descriptions. Gold-derived
documents record their source tables, snapshot fingerprints, generation times,
and source pipeline run.

## Intended use

The system is a local capstone demonstration for synthetic business data,
retrieval, approved analytical queries, and defensive testing. Use validated
Gold outputs for analytical references. Human reviewers should verify
definitions, date bases, source citations, and any decision-relevant output.

## Limitations and risks

- Retrieval similarity is not a probability that an answer is correct.
- Offline mode returns excerpts, not a synthesized or independently verified
  natural-language answer.
- Gemini output can be unavailable, quota-blocked, malformed, incomplete, or
  wrong. Pydantic and citation validation do not replace human review.
- The deterministic query router supports only its explicitly implemented
  questions and filters. Unsupported measures and periods must remain
  unavailable rather than estimated.
- A local DuckDB/Chroma installation is not an authorization boundary.
  **The local assistant does not inherit Microsoft Fabric semantic-model
  row-level security (RLS).**
- The assistant is not production-secured and must not be used with real
  customer data or exposed as an authorized production service.

## Human oversight

This is not an automated decision system. A project owner must review
responses, citations, policy text, and data provenance before using any result
outside the synthetic demonstration. Human review and a separate security
design are required before considering a real-data deployment.

