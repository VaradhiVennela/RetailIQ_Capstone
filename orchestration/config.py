"""Portable orchestration configuration and defaults."""

from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

TASK_ORDER = (
    "source_availability",
    "ingestion",
    "duckdb_load",
    "dbt_build",
    "warehouse_reconciliation",
    "gold_export",
    "final_audit",
)

DEFAULT_TIMEOUTS = {
    "source_availability": 30.0,
    "ingestion": 300.0,
    "duckdb_load": 180.0,
    "dbt_build": 900.0,
    "warehouse_reconciliation": 120.0,
    "gold_export": 300.0,
    "final_audit": 120.0,
}


@dataclass(frozen=True)
class OrchestrationConfig:
    """Run configuration with a hard maximum of three task attempts."""

    root: Path = ROOT
    max_attempts: int = 3
    backoff_base_seconds: float = 1.0
    task_timeouts: dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_TIMEOUTS)
    )

    def __post_init__(self) -> None:
        object.__setattr__(self, "root", self.root.resolve())
        if not 1 <= self.max_attempts <= 3:
            raise ValueError("max_attempts must be between 1 and 3.")
        if self.backoff_base_seconds < 0:
            raise ValueError("backoff_base_seconds cannot be negative.")
        unknown = set(self.task_timeouts) - set(TASK_ORDER)
        if unknown:
            raise ValueError(f"Unknown task timeout key(s): {sorted(unknown)}")
        if any(timeout <= 0 for timeout in self.task_timeouts.values()):
            raise ValueError("Task timeouts must be positive.")

    @property
    def warehouse_path(self) -> Path:
        return self.root / "data" / "warehouse" / "retailiq.duckdb"

    @property
    def gold_dir(self) -> Path:
        return self.root / "data" / "gold"

    @property
    def orchestration_evidence_dir(self) -> Path:
        return self.root / "evidence" / "07_orchestration"

    @property
    def lock_path(self) -> Path:
        return self.root / "data" / "warehouse" / ".retailiq_pipeline.lock"

    def timeout_for(self, task_name: str) -> float:
        return self.task_timeouts.get(task_name, DEFAULT_TIMEOUTS[task_name])
