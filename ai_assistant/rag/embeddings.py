"""Local Chroma embedding configuration; no Gemini calls are used."""

from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2


def create_embedding_function() -> ONNXMiniLM_L6_V2:
    """Return ChromaDB's local all-MiniLM-L6-v2 ONNX embedding function."""
    return ONNXMiniLM_L6_V2()
