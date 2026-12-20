# RetailIQ known limitations

- The input data and fictional policies are synthetic and are not operational
  retailer data or approved business policy.
- Data Engineering outputs and Fabric upload packaging are local. Fabric
  notebook sources have not been executed in a Microsoft Fabric tenant.
- The initial OneLake transfer remains manual. Fabric pipeline runs, actual
  Delta table counts, lineage, endorsement, and cloud reconciliation are not
  evidenced by the local package manifest.
- Power BI report creation was previously reported, but the actual saved name,
  PBIX/PBIT export, visuals, and report behavior still require manual
  verification. `RPT_RetailIQ_Executive_Analytics` is a planned name, not a
  verified saved artifact.
- Regional filtering logic was tested; SSO blocked verification of native
  user-level RLS. The local assistant does not inherit Fabric RLS and is not
  production-secured.
- The offline retrieval and AI metrics apply only to their fixed synthetic
  evaluation sets. They do not prove general answer correctness, security, or
  production readiness.
- Prior Gemini evaluations encountered provider timeouts, quota exhaustion,
  and model availability errors. Persisted incomplete reports remain; no live
  baseline-versus-enhanced success is claimed.
- API costs are unavailable without actual live token counts and a verified
  pricing configuration. They are not zero by assumption.
- Performance benchmark results require separate evidence and methodology;
  no improvement claim is made here.
- GitHub Actions configuration is local until a remote repository is
  configured and a hosted run succeeds.
- This local demonstration has no identity-aware authorization, external
  alert delivery, managed secrets, or production service-level guarantees.
