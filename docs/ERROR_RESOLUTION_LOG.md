# Error Resolution Log

## ERR-001 — Activity 03 ingestion implementation missing

- **Observed:** Repository inspection found no ingestion modules or ingestion
  tests, so there was no pipeline to extract, validate, quarantine, or stage the
  synthetic source data.
- **Root cause:** Activity 03 had not yet been implemented in the workspace.
- **Resolution:** Added standard ingestion modules, row-level validation and
  quarantine, atomic Parquet staging replacement, reconciliation/audit reports,
  and isolated tests using synthetic fixtures.
- **Verification:** Two baseline ingestion runs completed with 5,850 accepted
  and 0 rejected records each. All four source counts reconciled, generated
  Parquet contents remained logically consistent, and gross revenue, refunds,
  and net revenue matched the clean synthetic baseline. Pytest passed 23 tests;
  Ruff passed.

## ERR-002 — Previous AI04 virtual environment reference

- **Observed:** A warning indicated that a previous AI04 virtual environment
  reference remained in `VIRTUAL_ENV`.
- **Root cause:** The shell retained a stale virtual-environment reference after
  an earlier environment setup.
- **Resolution:** Removed `VIRTUAL_ENV` using PowerShell.
- **Verification:** Subsequent ingestion execution completed without the
  virtual-environment warning.

## ERR-003 — `uv run pytest tests/ -v` could not import `ingestion`

- **Observed:** `uv run pytest tests/ -v` failed with
  `ModuleNotFoundError: No module named 'ingestion'`.
- **Root cause:** The original uv/pytest launcher did not place or expose the
  project package import path correctly for direct pytest invocation. The
  launcher import-path issue was not permanently corrected.
- **Resolution:** Used `uv run python -m pytest tests/ -v`, which executed pytest
  through the project Python module and preserved access to the repository
  package.
- **Verification:** All 23 tests passed in 0.95 seconds.

## ERR-004 — TOML configuration entered in PowerShell

- **Observed:** TOML configuration text was entered directly into PowerShell,
  producing `TypeNotFound` and `CommandNotFoundException` errors.
- **Root cause:** Configuration-file syntax was mistaken for a PowerShell
  command. TOML belongs in configuration files such as `pyproject.toml`, not as
  a line executed in the terminal.
- **Resolution:** Explained the distinction and did not add or change
  application configuration.
- **Verification:** No configuration changes were necessary.

## ERR-005 — Unsupported dbt project `docs` configuration

- **Observed:** The first `dbt debug --project-dir dbt_retail
  --profiles-dir dbt_retail` reported that top-level `docs` was an unexpected
  property in `dbt_project.yml`.
- **Root cause:** A documentation setting not supported by the installed dbt
  Core project schema was included, although `dbt docs generate` is an explicit
  built-in dbt command.
- **Resolution:** Removed the unsupported `docs` block. Kept documentation
  generation enabled through dbt's standard command and model descriptions.
- **Verification:** Reran `dbt debug`; project and DuckDB connection checks
  passed. `dbt docs generate` completed and wrote the catalog.

## ERR-006 — Ruff findings in Activity 04 support scripts

- **Observed:** Ruff reported import-ordering and UTC-style findings, plus a
  broad exception handler in the warehouse verifier.
- **Root cause:** Initial script formatting did not meet repository Ruff rules,
  and the verifier's first error-reporting handler caught `Exception`.
- **Resolution:** Applied safe import/UTC fixes and limited the verifier handler
  to expected DuckDB, filesystem, JSON, and value/type errors.
- **Verification:** `ruff check .` passed.

## ERR-007 — Gold export did not recognize dbt 1.12 successful test status

- **Observed:** The first Gold export stopped with `dbt run results contain no
  successful test results`.
- **Root cause:** The export gate recognized dbt test statuses `pass` and
  `warn`, but the installed dbt Core 1.12 run results used `success`.
- **Resolution:** Updated the gate to require test nodes, accept successful
  `success`/`pass`/`warn` statuses, and reject unsuccessful nodes.
- **Verification:** Re-ran Gold export successfully for all nine dimensions,
  facts, and marts; output counts and manifest financial totals matched the
  warehouse.

## ERR-008 — Initial Gold logical-content comparison used mismatched types

- **Observed:** The first export comparison reported differences for date and
  decimal columns even though printed values were the same.
- **Root cause:** The verification-only comparison mixed Parquet Python dates
  with DuckDB pandas timestamps, then used `fetchdf()` which converted DuckDB
  DECIMAL columns to floating-point values.
- **Resolution:** Normalized date values to ISO strings and compared DuckDB
  Arrow results, preserving exact Decimal values.
- **Verification:** All nine exported Parquet datasets then matched their
  DuckDB relations logically; manifest record counts and primary-key
  uniqueness checks passed.

## ERR-009 — Final evidence check expected an unrequired manifest field

- **Observed:** A final verification snippet raised `KeyError: 'manifest_path'`
  after its other warehouse, model/test, and export-count assertions passed.
- **Root cause:** The check expected a convenience `manifest_path` property to
  be embedded in the manifest JSON. The manifest itself records the dataset
  paths; its own location is `data/gold/manifest.json` and is not specified as a
  manifest field.
- **Resolution:** Corrected the verification to check the known manifest file
  path directly rather than expect an unrequired JSON property.
- **Verification:** The corrected evidence check passed for all nine exports,
  15 dbt models, 100 data tests, warehouse reconciliation, and financial totals.

## ERR-010 — Orchestration audit writer used the wrong run ID field

- **Observed:** The first orchestration test run produced six failures when
  saving reports, all with `KeyError: 'run_id'`.
- **Root cause:** Pipeline report payloads identify the run as
  `pipeline_run_id`, while the audit writer looked up `run_id`.
- **Resolution:** Updated the report writer to use the report's
  `pipeline_run_id`.
- **Verification:** All orchestration tests passed, including saved-audit
  assertions. Two end-to-end runs also wrote distinct run reports successfully.

## ERR-011 — Ruff findings in orchestration closure and CLI

- **Observed:** Ruff reported a loop-variable closure capture (`B023`), then
  an undefined `Path` name after the orchestration CLI added a `--root`
  argument.
- **Root cause:** The task callback closed over the loop's task variables, and
  the CLI used `Path` without importing it.
- **Resolution:** Bound the callback's action and task name as default
  arguments and imported `pathlib.Path`.
- **Verification:** `ruff check orchestration scripts/export_gold.py
  tests/test_orchestration.py` passed.

## ERR-012 — Final Gold validation omitted the date dimension

- **Observed:** A pre-execution review found that final staged-output
  validation compared the nine exported datasets against a fixed-count mapping
  that intentionally excluded the dynamically sized `dim_date`.
- **Root cause:** The date dimension's expected count is derived from the
  warehouse reconciliation, but the dataset-name allowlist was incorrectly
  derived from the fixed-count mapping.
- **Resolution:** Added an explicit nine-dataset allowlist and continued to
  derive the date-dimension count from the reconciliation report.
- **Verification:** Both end-to-end runs validated and published all nine
  datasets; the date dimension contained 365 rows.

## ERR-013 — PyArrow exception referenced from the wrong module

- **Observed:** Runtime inspection confirmed `ArrowException` is exposed by
  the top-level `pyarrow` module, not by `pyarrow.parquet`.
- **Root cause:** The staged Parquet error handler referenced
  `parquet.ArrowException`, which would itself fail when handling a Parquet
  read error.
- **Resolution:** Imported `pyarrow` as `pa` and caught `pa.ArrowException`
  alongside filesystem errors.
- **Verification:** Confirmed the top-level exception symbol exists; the
  normal staged-output path passed the end-to-end orchestration runs.

## ERR-018 — NLQA evaluation stalled on a Gemini HTTPS response

- **Observed:** A live evaluation made no progress while waiting for an
  HTTPS response and was interrupted.
- **Root cause:** Requests could wait too long without progress, and completed
  results needed durable per-question checkpoints.
- **Resolution:** Configured the Gemini HTTP timeout, bounded transient retries,
  per-question progress and checkpoints, resume for matching configurations,
  and graceful interruption handling. Daily quota exhaustion is treated
  separately under ERR-020.
- **Verification:** Timeout and recovery behavior are covered by the focused
  NLQA evaluation tests. This does not establish live Gemini availability.

## ERR-020 — Gemini daily quota exhaustion was retried

- **Observed:** The evaluator repeatedly received HTTP 429
  `RESOURCE_EXHAUSTED` after the daily request quota had been exhausted.
- **Root cause:** A daily per-model quota response was treated like a temporary
  per-minute throttle.
- **Resolution:** Inspect structured API error details, do not retry an
  exhausted daily quota, save completed cases, record the provider retry
  delay, mark remaining cases not evaluated, and report a quota-blocked run.
- **Verification:** Regression tests cover quota classification, checkpoint
  preservation, and summary aggregation. No new Gemini request was made for
  this final validation.

## ERR-021 — Initial final-validation checks reported lint and assertion issues

- **Observed:** The first focused Ruff run found four style findings in the
  new validation script; its inventory test also used a case-sensitive
  substring assertion against sentence-case output.
- **Root cause:** The initial implementation included a type-style mismatch,
  an unnecessary f-string, separate equivalent status branches, and a
  case-sensitive test expectation.
- **Resolution:** Applied the Ruff-prescribed style changes and made the
  assertion case-insensitive.
- **Verification:** `uv run ruff check scripts/final_validation.py
  tests/test_final_validation.py` passed; the focused tests passed 2/2.

## ERR-022 — Docker image build cache ownership and frontend lookup

- **Observed:** A non-root model-preparation step could not use uv cache files
  created by root. A separate build attempt also timed out resolving the
  remote Dockerfile frontend.
- **Root cause:** Cache ownership was not handed to UID 10001, and the syntax
  directive required an external Dockerfile frontend lookup.
- **Resolution:** Corrected cache ownership and removed the unnecessary remote
  frontend directive.
- **Verification:** The subsequent `retailiq-capstone:1.0` image build
  completed; health, smoke tests, and post-restart vector/log persistence
  checks passed. The results are reused in
  `evidence/14_docker_deployment/container_validation_reused.json`; Docker was
  not rerun for Activities 16–21.

## ERR-023 — Final validator direct execution could not import project modules

- **Observed:** `uv run python scripts/final_validation.py` raised
  `ModuleNotFoundError: No module named 'scripts'` while importing the
  warehouse verifier.
- **Root cause:** Direct script execution placed `scripts/`, but not the
  repository root, on Python's import path.
- **Resolution:** Add the resolved repository root to `sys.path` before
  importing project modules.
- **Verification:** Direct script execution completed and reported zero
  required local failures.

## ERR-024 — Ruff evidence encoding differed on Windows

- **Observed:** Final validation raised `UnicodeDecodeError` when reading
  PowerShell `Tee-Object` output written as UTF-16.
- **Root cause:** The report reader assumed UTF-8 output on every platform.
- **Resolution:** Detect UTF-16 byte-order marks and decode UTF-16; otherwise
  read UTF-8 (including an optional UTF-8 BOM).
- **Verification:** Added a Windows UTF-16 regression test and successfully
  parsed the saved Ruff result in final validation.

## ERR-025 — JUnit suite counts were nested below the XML root

- **Observed:** Final validation reported zero tests despite pytest recording
  109 passing cases.
- **Root cause:** Pytest wrote a `<testsuites>` root containing counts on its
  child `<testsuite>` element; the validator read only root attributes.
- **Resolution:** Aggregate test, failure, error, and skipped counts across
  JUnit suite elements, with support for a single-suite root.
- **Verification:** Added a focused nested-suite regression test; the full
  suite passed 109 tests and final validation recorded the correct counts.
