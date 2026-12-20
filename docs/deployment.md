# RetailIQ deployment

**Scope:** local demonstration and CI workflow. This is not a production or
Microsoft Fabric deployment.

## Local Docker

Prerequisites: Docker Engine or Docker Desktop with Compose, a successful
local orchestration run, and the repository's validated Gold export.

```powershell
docker compose config --quiet
docker compose build
docker compose up -d
curl.exe http://localhost:8501/_stcore/health
docker compose exec -T retailiq python scripts/container_smoke_test.py --save-persistence-baseline
docker compose restart retailiq
docker compose exec -T retailiq python scripts/container_smoke_test.py --verify-persistence
```

Open `http://localhost:8501`. The image uses Python 3.12, pinned uv, the
locked dependency set, and non-root UID/GID 10001. Analytics, Gold, and
knowledge inputs are mounted read-only. Docker named volumes hold the local
Chroma index and monitoring JSONL logs. `docker compose down` retains those
volumes; `docker compose down -v` deletes them.

The image build downloads Python dependencies and Chroma's Linux
all-MiniLM-L6-v2 ONNX model. After a successful build, offline retrieval does
not require Gemini or model-download network access. Optional Gemini
credentials may be supplied at runtime through an ignored `.env` file; they
are not baked into the image. Never put credentials in the Dockerfile or
Compose file.

## CI

`.github/workflows/ci.yml` runs on pushes to `main`, pull requests to `main`,
and manual dispatch. The Linux job uses Python 3.12, uv `0.12.2`, and
`uv.lock`; it generates synthetic sources, runs the local ETL/dbt and offline
AI/RAG gates, builds the Docker image, checks health, runs smoke tests, and
checks named-volume persistence after restart. It has no Gemini or Fabric
credentials. GitHub-hosted success is not claimed until a remote Actions run
actually completes.

## External systems and security boundary

Microsoft Fabric and Power BI remain external. Local files and PySpark
notebook sources are preparation artifacts, not proof of cloud execution.
The local assistant does not inherit Fabric semantic-model row-level security
(RLS). Do not use this demonstration with real customer data or treat it as a
production-secured service.

See [RUNBOOK.md](RUNBOOK.md) for pipeline recovery and
[troubleshooting.md](troubleshooting.md) for deployment diagnosis.
