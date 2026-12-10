"""Parse question source references into folder/book metadata."""

from __future__ import annotations

import re


def parse_source_reference(reference: str | None) -> tuple[str | None, str | None]:
    """Return (source_folder, source_book) from a stored reference.

    Examples:
      "book3/Cataloguing - theory/p007.jpg, p. 7" -> ("book3/Cataloguing - theory", "book3")
      "english/Vocabulary/book1/engA-p031.jpg, p. 31" -> ("english/Vocabulary", "english")
      "https://example.org/page (accessed ...)" -> (None, None)
    """
    if not reference:
        return None, None
    ref = reference.strip()
    if ref.lower().startswith(("http://", "https://")):
        return None, None
    path_part = re.split(r",\s*p\.\s*\d+|\(accessed", ref, maxsplit=1)[0].strip()
    path_part = path_part.replace("\\", "/")
    parts = [part for part in path_part.split("/") if part]
    if not parts:
        return None, None
    book = parts[0]
    folder = "/".join(parts[:2]) if len(parts) >= 3 else book
    return folder, book
