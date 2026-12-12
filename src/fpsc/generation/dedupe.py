"""Duplicate detection: exact, normalised, token similarity and semantic."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "for", "to", "is", "are", "was", "were",
    "which", "what", "who", "whose", "following", "best", "most", "correct",
}


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def content_hash(question: str, options: dict[str, str]) -> str:
    payload = normalize_text(question) + "|" + "|".join(
        normalize_text(options[key]) for key in sorted(options)
    )
    return sha256_text(payload)


def normalized_question_hash(question: str) -> str:
    return sha256_text(normalize_text(question))


def token_set(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOPWORDS}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass
class DuplicateMatch:
    question_id: str
    level: str  # exact | normalized | token
    score: float


def check_duplicate(conn, question: str, options: dict[str, str],
                    *, token_threshold: float = 0.85) -> DuplicateMatch | None:
    exact = content_hash(question, options)
    normalized = normalized_question_hash(question)
    row = conn.execute(
        "SELECT id, content_hash FROM questions WHERE content_hash=? OR normalized_hash=?",
        (exact, normalized),
    ).fetchone()
    if row:
        level = "exact" if row["content_hash"] == exact else "normalized"
        return DuplicateMatch(row["id"], level, 1.0)

    new_tokens = token_set(question)
    best: DuplicateMatch | None = None
    for candidate in conn.execute("SELECT id, question FROM questions"):
        score = jaccard(new_tokens, token_set(candidate["question"]))
        if score >= token_threshold and (best is None or score > best.score):
            best = DuplicateMatch(candidate["id"], "token", round(score, 3))
    return best


def classify_similarity(score: float, *, review: float = 0.88,
                        reject: float = 0.95) -> str:
    """Human-readable class for a semantic similarity score (never auto-deletes)."""
    if score >= reject:
        return "Exact-ish duplicate - reject"
    if score >= review:
        return "Highly similar - review concept overlap"
    if score >= 0.80:
        return "Uncertain similarity - manual review"
    return "Similar wording, different concept - accept"


def semantic_duplicate_pairs(conn, *, threshold: float = 0.92,
                             limit: int = 2000) -> list[dict]:
    """Embedding-based near-duplicates across the bank (local ONNX model)."""
    import numpy as np

    from fpsc.rag.embeddings import embedding_function

    rows = conn.execute(
        "SELECT id, question FROM questions ORDER BY id LIMIT ?", (limit,)
    ).fetchall()
    if len(rows) < 2:
        return []
    vectors = np.array(embedding_function()([row["question"] for row in rows]), dtype=float)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    unit = vectors / np.maximum(norms, 1e-9)
    similarity = unit @ unit.T
    indices = np.argwhere(np.triu(similarity, k=1) >= threshold)
    pairs = [
        {"a": rows[int(i)]["id"], "b": rows[int(j)]["id"], "score": round(float(similarity[i, j]), 3)}
        for i, j in indices
    ]
    return sorted(pairs, key=lambda pair: -pair["score"])
