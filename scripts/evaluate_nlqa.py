"""Evaluate baseline and enhanced metadata with the fixed 15-question dataset."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_assistant.nlqa.errors import NLQAError
from ai_assistant.nlqa.evaluator import evaluate_nlqa


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model",
        help="Override GEMINI_MODEL; must support Gemini structured outputs.",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help=(
            "Resume compatible per-question checkpoints. The model, metadata, "
            "dataset, and evaluation configuration must be unchanged."
        ),
    )
    args = parser.parse_args()
    try:
        report = evaluate_nlqa(model=args.model, resume=args.resume)
    except (NLQAError, OSError, TypeError, ValueError) as error:
        print(f"NLQA evaluation failed before scoring: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True), flush=True)
    return 0 if report["comparison_status"] == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
