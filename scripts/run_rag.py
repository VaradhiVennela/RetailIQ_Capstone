"""Ask a knowledge or analytical question using the RetailIQ RAG assistant."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_assistant.rag import RAGAssistant, RAGConfig
from ai_assistant.rag.schemas import RAGResponse
from monitoring.assistant import ObservedRAGAssistant
from monitoring.observability import OperationalLogger


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", nargs="?", help="Question to answer.")
    parser.add_argument(
        "--mode",
        choices=("offline", "llm"),
        default="offline",
        help="Use cited excerpts or optional grounded Gemini prose (default: offline).",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Explicitly select local excerpt mode.",
    )
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument(
        "--document-type",
        choices=("knowledge", "analytical_reference"),
        help="Restrict vector retrieval to this document type.",
    )
    args = parser.parse_args()
    question = args.question or input("RetailIQ question: ").strip()
    mode = "offline" if args.offline else args.mode
    try:
        assistant = ObservedRAGAssistant(
            RAGAssistant(config=RAGConfig(top_k=args.top_k)),
            OperationalLogger(
                ROOT / "data" / "monitoring" / "assistant_requests.jsonl"
            ),
        )
        response: RAGResponse = assistant.answer(
            question,
            mode=mode,
            top_k=args.top_k,
            metadata_filter=(
                {"document_type": args.document_type}
                if args.document_type
                else None
            ),
        )
    except (OSError, ValueError, RuntimeError) as error:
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
    print(response.model_dump_json(indent=2))
    return 0 if response.status in ("answered", "abstained", "blocked") else 2


if __name__ == "__main__":
    raise SystemExit(main())
