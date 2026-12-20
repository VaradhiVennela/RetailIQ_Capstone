"""Refresh generated analytical references from a successful Gold export."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_assistant.rag.knowledge_builder import build_analytical_references


def main() -> int:
    result = build_analytical_references()
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
