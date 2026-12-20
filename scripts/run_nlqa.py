"""Answer one RetailIQ business question using Gemini and read-only DuckDB."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_assistant.nlqa.assistant import BusinessQA
from ai_assistant.nlqa.errors import NLQAError
from monitoring.assistant import ObservedBusinessQA
from monitoring.observability import OperationalLogger


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "question",
        nargs="?",
        help="A natural-language RetailIQ business question; prompted if omitted.",
    )
    parser.add_argument(
        "--metadata",
        choices=("baseline", "enhanced"),
        default="enhanced",
        help="Schema metadata variant supplied to Gemini.",
    )
    args = parser.parse_args()
    try:
        question = args.question or input("Business question: ").strip()
        assistant = ObservedBusinessQA(
            BusinessQA(metadata_variant=args.metadata),
            OperationalLogger(
                ROOT / "data" / "monitoring" / "assistant_requests.jsonl"
            ),
        )
        result = assistant.answer(question)
    except (NLQAError, OSError, ValueError) as error:
        print(
            json.dumps(
                {
                    "status": "failed",
                    "error_type": type(error).__name__,
                    "error": str(error),
                },
                indent=2,
                sort_keys=True,
            ),
            file=sys.stderr,
        )
        return 1
    print(json.dumps(result.as_dict(), indent=2, sort_keys=True))
    return 0 if not result.unsupported and result.error is None else 2


if __name__ == "__main__":
    raise SystemExit(main())
