"""Local embedding function (ChromaDB ONNX MiniLM)."""

from __future__ import annotations

from functools import lru_cache


@lru_cache(maxsize=1)
def embedding_function():
    from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

    return DefaultEmbeddingFunction()
