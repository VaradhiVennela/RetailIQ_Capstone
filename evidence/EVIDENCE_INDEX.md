# RetailIQ Evidence Index

Generated from the current repository evidence tree on 2026-12-20T06:14:25.429486+00:00.
The index inventories existing artifacts; source files and local manifests do not prove cloud execution or reviewer approval.

- Manifest: [evidence_manifest.csv](evidence_manifest.csv)
- Inventory rows: 94
- Status counts: BLOCKED 4, NOT_VERIFIED 57, PASS 33

## Empty evidence folders

- `evidence/01_project_setup` — no persisted evidence files.
- `evidence/08_semantic_model` — no persisted evidence files.
- `evidence/09_powerbi_dashboard` — no persisted evidence files.
- `evidence/10_security_governance` — no persisted evidence files.
- `evidence/11_rag_pipeline` — no persisted evidence files.
- `evidence/12_ai_evaluation` — no persisted evidence files.
- `evidence/13_monitoring` — no persisted evidence files.
- `evidence/15_ci_cd` — no persisted evidence files.
- `evidence/16_performance` — no persisted evidence files.
- `evidence/17_error_resolution` — no persisted evidence files.
- `evidence/18_final_validation` — no persisted evidence files.

## Manual evidence checklist

- [ ] Fabric OneLake location and successful Bronze/Silver/Gold pipeline run, including Delta table counts and quarantine checks.
- [ ] Fabric semantic model `SM_RetailIQ`: model diagram, five-table star schema, six relationships, and fifteen measures.
- [ ] Power BI report: actual saved report name, page screenshots, visuals, filters, and exported report file.
- [ ] RLS: role definitions plus a real identity-level test showing allowed and denied regional rows. Regional filter logic alone is not RLS proof; the known SSO limitation remains.
- [ ] Fabric lineage and endorsement screenshots or exports.
- [ ] Performance benchmark setup, actual measurements, and comparison methodology.
- [ ] GitHub Actions successful run and uploaded artifacts after a remote is configured.
- [ ] Docker image/build, health, and post-restart persistence evidence file or screenshots; previous execution output was reused for this validation.
- [ ] Any instructor-provided rubric, reviewer feedback, or sign-off; none is inferred by this repository.

See `docs/CAPSTONE_SUBMISSION_DRAFT.md` for the submission checklist and `docs/TECHNICAL_PREPARATION_DRAFT.md` for viva preparation.
