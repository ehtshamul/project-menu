"""Generate and verify MCQ questions from a user's uploaded document topic."""

from __future__ import annotations

from dataclasses import dataclass, field

from fpsc.generation import generator
from fpsc.ingest import documents


@dataclass
class DocGenerationResult:
    generated: int = 0
    verified: int = 0
    duplicates: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)


def _evidence(conn, user_id: int, document_id: str, topic: str,
              page_start: int | None, page_end: int | None, k: int = 5):
    doc = documents.get_document(conn, document_id, user_id)
    if not doc:
        raise ValueError("Document not found.")
    hits = documents.search_documents(
        conn, user_id, topic, k=k, document_id=document_id,
        page_start=page_start, page_end=page_end,
    )
    if not hits and page_start is not None:
        # The topic's page range had no close match: widen rather than fail.
        hits = documents.search_documents(conn, user_id, topic, k=k, document_id=document_id)
    if not hits:
        has_chunks = conn.execute(
            "SELECT COUNT(*) FROM chunks c JOIN document_pages p ON p.id=c.page_id "
            "WHERE p.document_id=?", (document_id,)
        ).fetchone()[0]
        if not has_chunks:
            raise ValueError(
                "This document has no indexed text yet. Process it in My Documents, "
                "or use Study Material -> Index missing chunks."
            )
        raise ValueError(
            "No text matched this topic. Try another topic or re-process the document."
        )
    evidence = []
    for hit in hits[:k]:
        meta = hit.get("metadata") or {}
        evidence.append({
            "text": hit["text"],
            "source_reference": f"{doc['title']}, p. {meta.get('page_number')}",
            "ocr_confidence": meta.get("ocr_confidence"),
        })
    return doc, evidence


def generate_for_document_topic(
    conn,
    client,
    *,
    user_id: int,
    document_id: str,
    topic: str,
    difficulty: str = "Medium",
    count: int = 5,
    section: str = "Professional",
    page_start: int | None = None,
    page_end: int | None = None,
    verifier_client=None,
    verify: bool = True,
    style_notes: str | None = None,
    progress=None,
) -> DocGenerationResult:
    doc, evidence = _evidence(conn, user_id, document_id, topic, page_start, page_end, k=8)
    if progress:
        progress(f"Writing {count} question(s) about '{topic}' from {doc['title']}...")
    questions = generator.generate_questions(
        client, section=section.lower(), topic_name=topic, subtopics=[],
        difficulty=difficulty, count=count, evidence=evidence, evidence_required=True,
        extra_instructions=style_notes,
    )
    result = DocGenerationResult()
    if not questions:
        result.errors.append("The model returned no usable questions for this topic.")
        return result

    verifier = verifier_client or client
    for mcq in questions:
        question_id = generator.save_question(
            conn, mcq, topic_id=f"doc:{document_id}", source_type="Uploaded Book",
            source_reference=evidence[0]["source_reference"], user_id=user_id,
        )
        if not question_id:
            result.duplicates += 1
            continue
        result.generated += 1
        if not verify:
            continue
        try:
            from fpsc.generation.verifier import verify_and_store

            outcome = verify_and_store(conn, verifier, question_id, mcq, topic, evidence)
            result.verified += int(outcome.verdict == "Verified")
        except Exception as exc:  # noqa: BLE001 - keep the question for review
            result.failed += 1
            result.errors.append(str(exc)[:200])
    return result
