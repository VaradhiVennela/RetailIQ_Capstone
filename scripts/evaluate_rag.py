"""Run the fixed local retrieval evaluation and save JSON and CSV evidence."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_assistant.rag.evaluation import evaluate_retrieval


def main() -> int:
    report = evaluate_retrieval()
    print(json.dumps(report["metrics"], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
