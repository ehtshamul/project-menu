"""Paragraph-aware chunking with bounded size and overlap."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class TextChunk:
    index: int
    text: str


def _split_long(paragraph: str, size: int, overlap: int) -> list[str]:
    pieces = []
    start = 0
    while start < len(paragraph):
        end = min(start + size, len(paragraph))
        if end < len(paragraph):
            boundary = paragraph.rfind(" ", start + size // 2, end)
            if boundary > start:
                end = boundary
        pieces.append(paragraph[start:end].strip())
        if end >= len(paragraph):
            break
        start = max(end - overlap, start + 1)
    return [piece for piece in pieces if piece]


def chunk_text(text: str, size: int = 1200, overlap: int = 150) -> list[TextChunk]:
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks: list[str] = []
    current = ""

    def push() -> None:
        nonlocal current
        if current.strip():
            chunks.append(current.strip())
        current = ""

    for paragraph in paragraphs:
        pieces = _split_long(paragraph, size, overlap) if len(paragraph) > size else [paragraph]
        for piece in pieces:
            if not current:
                current = piece
            elif len(current) + len(piece) + 2 <= size:
                current = f"{current}\n\n{piece}"
            else:
                tail = current[-overlap:] if overlap else ""
                if tail:
                    cut = tail.find(" ")
                    tail = tail[cut + 1:] if cut >= 0 else tail
                push()
                room = size - len(piece) - 2
                if room <= 0:
                    tail = ""
                elif len(tail) > room:
                    tail = tail[-room:]
                current = f"{tail}\n\n{piece}".strip() if tail else piece
    push()
    return [TextChunk(index=i, text=text) for i, text in enumerate(chunks)]
