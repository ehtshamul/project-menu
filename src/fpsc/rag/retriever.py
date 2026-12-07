"""Topic-filtered retrieval for question generation and verification."""

from __future__ import annotations

from fpsc import config


def retrieve(
    topic_id: str | None,
    query: str,
    k: int | None = None,
    allow_fallback: bool | None = None,
    folders: list[str] | None = None,
) -> list[dict]:
    """Retrieve chunks for a topic; fall back to the whole index only if allowed."""
    from fpsc.rag import store

    rag_cfg = config.settings().get("rag", {})
    k = k or int(rag_cfg.get("top_k", 6))
    if allow_fallback is None:
        allow_fallback = bool(rag_cfg.get("allow_unassigned_fallback", False))

    results = store.query(query, k=k, topic=topic_id, folders=folders) if topic_id else []
    if not results and allow_fallback:
        results = store.query(query, k=k, folders=folders)
    return results


def as_evidence(chunks: list[dict]) -> list[dict]:
    """Convert retrieved chunks to the shape prompts expect."""
    evidence = []
    for chunk in chunks:
        meta = chunk.get("metadata") or {}
        evidence.append({
            "text": chunk["text"],
            "source_reference": (
                f"{meta.get('rel_path', 'unknown')}, p. {meta.get('page_number', '?')}"
            ),
            "ocr_confidence": meta.get("ocr_confidence"),
        })
    return evidence
