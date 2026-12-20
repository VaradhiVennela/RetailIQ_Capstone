"""Download and verify Chroma's local ONNX embedding model during image build."""

import json
import sys
from pathlib import Path

from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_assistant.rag.embeddings import create_embedding_function


def main() -> None:
    embedding = create_embedding_function()
    vectors = embedding(["RetailIQ local container embedding cache warm-up."])
    if len(vectors) != 1 or len(vectors[0]) != 384:
        raise RuntimeError("Chroma ONNX model warm-up returned an unexpected embedding.")

    extracted_model = (
        Path(ONNXMiniLM_L6_V2.DOWNLOAD_PATH)
        / ONNXMiniLM_L6_V2.EXTRACTED_FOLDER_NAME
    )
    expected_files = (
        "config.json",
        "model.onnx",
        "special_tokens_map.json",
        "tokenizer_config.json",
        "tokenizer.json",
        "vocab.txt",
    )
    missing = [name for name in expected_files if not (extracted_model / name).is_file()]
    if missing:
        raise RuntimeError(
            f"Chroma ONNX model cache is incomplete: {', '.join(missing)}."
        )

    print(
        json.dumps(
            {
                "status": "model_cached",
                "embedding_dimensions": len(vectors[0]),
                "model_directory": str(extracted_model),
            },
            indent=2,
            sort_keys=True,
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()