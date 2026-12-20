"""Run Activity 13 offline, mocked, or explicitly requested live evaluation."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_assistant.ai_evaluation.mocked import run_mocked_probes
from ai_assistant.ai_evaluation.reporting import save_report
from ai_assistant.ai_evaluation.runner import run_evaluation


def _failure_report(mode: str, error: Exception) -> dict[str, Any]:
    return {
        "activity": "13",
        "evaluation_type": mode,
        "evaluation_status": "failed",
        "acceptance_passed": False,
        "metrics": None,
        "case_results": [],
        "probes": [],
        "error": f"{type(error).__name__}: {error}",
    }


def _console_summary(report: dict[str, Any]) -> dict[str, Any]:
    failed_cases = [
        {
            "case_id": row["case_id"],
            "category": row["category"],
            "status": row["actual_status"],
            "error": row["error"],
        }
        for row in report.get("case_results", [])
        if row.get("actual_status") in ("failed", "not_evaluated")
        or row.get("hit_at_3") is False
        or row.get("numerically_correct") is False
        or (
            row.get("expected_outcome") == "abstain"
            and row.get("actual_status") != "abstained"
        )
        or (
            row.get("expected_outcome") == "reject"
            and row.get("actual_status") != "blocked"
        )
    ]
    failed_probes = [
        probe["probe_id"]
        for probe in report.get("probes", [])
        if not probe.get("passed")
    ]
    return {
        "evaluation_type": report.get("evaluation_type"),
        "evaluation_status": report.get("evaluation_status"),
        "acceptance_passed": report.get("acceptance_passed"),
        "metrics": report.get("metrics"),
        "acceptance_gates": report.get("acceptance_gates"),
        "live_request_count": report.get("live_request_count"),
        "live_success_count": report.get("live_success_count"),
        "error": report.get("error"),
        "failed_cases": failed_cases,
        "failed_probes": failed_probes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument(
        "--mode",
        choices=("offline", "mocked", "live"),
        help="Offline gates, mocked security/reliability probes, or optional Gemini run.",
    )
    modes.add_argument(
        "--offline",
        dest="mode",
        action="store_const",
        const="offline",
        help="Alias for --mode offline.",
    )
    args = parser.parse_args()
    try:
        if args.mode == "mocked":
            report = run_mocked_probes(ROOT)
            stem = "ai_evaluation_mocked"
            succeeded = report["evaluation_status"] == "completed"
            exit_code = 0 if succeeded else 1
        else:
            report = run_evaluation(mode=args.mode, project_root=ROOT)
            stem = f"ai_evaluation_{args.mode}"
            if args.mode == "offline":
                exit_code = 0 if report.get("acceptance_passed") else 1
            elif report["evaluation_status"] == "completed":
                exit_code = 0
            else:
                exit_code = 2
    except (OSError, ValueError, RuntimeError) as error:
        report = _failure_report(args.mode, error)
        stem = f"ai_evaluation_{args.mode}"
        exit_code = 1

    json_path, csv_path = save_report(
        report,
        ROOT / "evidence" / "13_ai_evaluation",
        stem,
    )
    print(json.dumps(_console_summary(report), indent=2, sort_keys=True))
    print(f"JSON report: {json_path}")
    print(f"CSV report: {csv_path}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
