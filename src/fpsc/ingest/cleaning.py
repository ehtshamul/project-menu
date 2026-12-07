"""Clean OCR text and compute quality flags."""

from __future__ import annotations

import re

PAGE_NUMBER_RE = re.compile(r"^[\s\-–—.]*[ivxlcdm\d]{1,6}[\s\-–—.]*$", re.IGNORECASE)
ALLOWED_PUNCT = set(".,;:!?'\"-–—()[]/%&+*=…·")


def _is_heading(line: str) -> bool:
    if len(line) > 90 or line.endswith((".", ",", ";", ":")):
        return False
    if line.isupper() and len(line.split()) <= 12:
        return True
    return bool(re.match(r"^(chapter|unit|section|part)\s+[\divxlc]", line, re.IGNORECASE))


def clean_text(raw: str) -> str:
    """Fix hyphenation, drop page numbers, merge wrapped lines, normalise whitespace."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\u00ad", "")
    text = re.sub(r"(\w)-\s*\n\s*([a-z])", r"\1\2", text)
    lines = [line.strip() for line in text.split("\n")]

    kept: list[str] = []
    for line in lines:
        if not line:
            kept.append("")
            continue
        if len(line) <= 8 and PAGE_NUMBER_RE.match(line):
            continue
        if len(line) < 2:
            continue
        kept.append(line)

    paragraphs: list[str] = []
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        if buffer:
            paragraphs.append(" ".join(buffer))
            buffer = []

    for line in kept:
        if not line:
            flush()
        elif _is_heading(line):
            flush()
            paragraphs.append(line)
        else:
            buffer.append(line)
    flush()

    cleaned = "\n\n".join(p.strip() for p in paragraphs if p.strip())
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    return cleaned.strip()


def garbled_ratio(text: str) -> float:
    if not text:
        return 0.0
    bad = sum(
        1 for char in text
        if not (char.isalnum() or char.isspace() or char in ALLOWED_PUNCT)
    )
    return bad / len(text)


def quality_flags(
    text: str,
    confidence: float,
    *,
    min_confidence: float = 60,
    min_chars: int = 80,
    max_garbled: float = 0.35,
) -> list[str]:
    flags = []
    if confidence < min_confidence:
        flags.append("low_confidence")
    if len(text) < min_chars:
        flags.append("short_text")
    if garbled_ratio(text) > max_garbled:
        flags.append("garbled")
    return flags
