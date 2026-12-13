"""Extract topics from uploaded documents: headings first, TF-IDF keyphrases as fallback."""

from __future__ import annotations

import re

from fpsc import db

GENERIC = {
    "chapter", "contents", "table of contents", "page", "pages", "exercise", "exercises",
    "question", "questions", "answer", "answers", "example", "examples", "summary",
    "introduction", "unit", "section", "part", "index", "preface", "figure", "table",
}

NUMBERING = re.compile(
    r"^(?:\d+(?:\.\d+)*[.)]?|[ivxlcdm]+[.)]|[A-Z][.)])\s+", re.IGNORECASE
)


def _clean_line(line: str) -> str:
    line = NUMBERING.sub("", line.strip())
    line = re.sub(r"[^A-Za-z0-9\s&/\-']", " ", line)
    return re.sub(r"\s+", " ", line).strip()


def _is_heading(line: str) -> bool:
    if not 3 <= len(line) <= 70:
        return False
    if line.endswith((".", ",", ";", ":")):
        return False
    words = line.split()
    if not words or len(words) > 10:
        return False
    if not any(ch.isalpha() for ch in line):
        return False
    if line.isupper():
        return True
    return line.istitle() or all(word[0].isupper() for word in words if word[0].isalpha())


def _heading_candidates(pages: list[dict]) -> list[dict]:
    found: dict[str, dict] = {}
    for page in pages:
        for raw in (page["ocr_text"] or "").splitlines():
            line = _clean_line(raw)
            if not line or line.lower() in GENERIC or len(line.split()) < 1:
                continue
            if not _is_heading(line):
                continue
            entry = found.setdefault(
                line.lower(), {"topic": line, "count": 0, "pages": set()}
            )
            entry["count"] += 1
            entry["pages"].add(page["page_number"])
    return [
        {"topic": entry["topic"], "page_start": min(entry["pages"]),
         "page_end": max(entry["pages"]), "count": entry["count"],
         "page_count": len(entry["pages"])}
        for entry in found.values()
    ]


def _tfidf_candidates(pages: list[dict], limit: int = 12) -> list[dict]:
    import numpy as np
    from sklearn.feature_extraction.text import TfidfVectorizer

    texts = [page["ocr_text"] or "" for page in pages]
    if not any(text.strip() for text in texts):
        return []
    # Bigrams only across pages: on a single page they mostly straddle sentence
    # boundaries and produce meaningless pairs.
    multi_page = len(pages) >= 5
    vectorizer = TfidfVectorizer(
        stop_words="english",
        ngram_range=(1, 2) if multi_page else (1, 1),
        max_features=400,
        min_df=2 if len(pages) >= 10 else 1,
    )
    matrix = vectorizer.fit_transform(texts)
    terms = vectorizer.get_feature_names_out()
    totals = np.asarray(matrix.sum(axis=0)).ravel()
    order = totals.argsort()[::-1]
    results = []
    for index in order[: limit * 3]:
        term = str(terms[index]).strip()
        if len(term) < 4 or term in GENERIC:
            continue
        rows = matrix[:, index].nonzero()[0]
        page_numbers = [pages[int(row)]["page_number"] for row in rows]
        results.append({
            "topic": term.title(),
            "page_start": min(page_numbers), "page_end": max(page_numbers),
            "count": len(page_numbers),
        })
        if len(results) >= limit:
            break
    return results


def extract_topics(conn, document_id: str, limit: int = 12) -> list[dict]:
    """Analyse a document's pages and replace its stored topic list."""
    rows = conn.execute(
        "SELECT page_number, ocr_text FROM document_pages WHERE document_id=? "
        "ORDER BY order_index", (document_id,),
    ).fetchall()
    pages = [dict(row) for row in rows]
    if not pages:
        return []

    page_count = len(pages)
    headings = _heading_candidates(pages)
    if page_count >= 10:
        # A line repeated on most pages is a running header, not a topic.
        threshold = max(3, int(page_count * 0.5))
        headings = [item for item in headings if item["page_count"] < threshold]

    chosen = sorted(
        headings, key=lambda item: (-item["count"], -item["page_count"])
    )[:limit]
    if len(chosen) < 3:
        existing = {item["topic"].lower() for item in chosen}
        for candidate in _tfidf_candidates(pages, limit=limit):
            lowered = candidate["topic"].lower()
            if lowered in existing:
                continue
            if any(lowered in item["topic"].lower() or item["topic"].lower() in lowered
                   for item in chosen):
                continue
            chosen.append(candidate)
            existing.add(lowered)
            if len(chosen) >= limit:
                break

    conn.execute("DELETE FROM document_topics WHERE document_id=?", (document_id,))
    conn.executemany(
        "INSERT OR IGNORE INTO document_topics(document_id, topic, page_start, page_end, source) "
        "VALUES(?,?,?,?, 'heuristic')",
        [(document_id, item["topic"][:120], item["page_start"], item["page_end"])
         for item in chosen],
    )
    conn.commit()
    return list_topics(conn, document_id)


def list_topics(conn, document_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT topic, page_start, page_end, source FROM document_topics "
        "WHERE document_id=? ORDER BY page_start, topic", (document_id,)
    ).fetchall()
    return [dict(row) for row in rows]


def topics_for_user(conn, user_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT t.topic, t.page_start, t.page_end, t.source, d.id AS document_id, d.title "
        "FROM document_topics t JOIN documents d ON d.id=t.document_id "
        "WHERE d.user_id=? ORDER BY d.title, t.page_start, t.topic", (user_id,)
    ).fetchall()
    return [dict(row) for row in rows]
