"""ChromaDB persistent vector store for study-material chunks."""

from __future__ import annotations

from functools import lru_cache

from fpsc import config
from fpsc.rag.embeddings import embedding_function

COLLECTION_NAME = "fpsc_chunks"


@lru_cache(maxsize=1)
def _client():
    import chromadb

    path = config.project_path("data", "vector_store")
    path.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(path))


def collection():
    return _client().get_or_create_collection(
        COLLECTION_NAME, embedding_function=embedding_function()
    )


def user_collection(user_id: int):
    """One collection per user: hard isolation for personal documents."""
    return _client().get_or_create_collection(
        f"fpsc_user_{int(user_id)}", embedding_function=embedding_function()
    )


def count() -> int:
    return collection().count()


def upsert_chunks(rows: list[dict], batch_size: int = 64) -> int:
    """rows: {id, text, metadata}"""
    return upsert_into(collection(), rows, batch_size)


def upsert_into(col, rows: list[dict], batch_size: int = 64) -> int:
    total = 0
    for start in range(0, len(rows), batch_size):
        batch = rows[start:start + batch_size]
        col.upsert(
            ids=[row["id"] for row in batch],
            documents=[row["text"] for row in batch],
            metadatas=[row["metadata"] for row in batch],
        )
        total += len(batch)
    return total


def delete_ids(ids: list[str]) -> None:
    if not ids:
        return
    try:
        collection().delete(ids=ids)
    except Exception:  # noqa: BLE001 - vector store may not exist yet
        pass


def reset() -> None:
    """Delete the whole collection (used for a clean reindex)."""
    try:
        _client().delete_collection(COLLECTION_NAME)
    except Exception:  # noqa: BLE001 - nothing to delete
        pass


def query(text: str, k: int = 6, topic: str | None = None,
          folders: list[str] | None = None) -> list[dict]:
    col = collection()
    total = col.count()
    if total == 0:
        return []
    conditions = []
    if topic:
        conditions.append({"topic_primary": topic})
    if folders:
        conditions.append({"folder": {"$in": folders}})
    where = None
    if len(conditions) == 1:
        where = conditions[0]
    elif len(conditions) > 1:
        where = {"$and": conditions}
    result = col.query(
        query_texts=[text], n_results=min(k, total), where=where,
        include=["documents", "metadatas", "distances"],
    )
    items = []
    for doc, meta, distance in zip(
        result["documents"][0], result["metadatas"][0], result["distances"][0]
    ):
        items.append({"text": doc, "metadata": meta, "distance": distance})
    return items
