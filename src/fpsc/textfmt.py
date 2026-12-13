"""Normalise model-generated Markdown for safe, clean display."""

from __future__ import annotations

import re

BR = re.compile(r"<br\s*/?>", re.IGNORECASE)
LIST_ITEM = re.compile(r"<li[^>]*>", re.IGNORECASE)
LIST_CLOSE = re.compile(r"</li\s*>", re.IGNORECASE)
LIST_WRAPPER = re.compile(r"</?(?:ul|ol)[^>]*>", re.IGNORECASE)
FORMAT_TAG = re.compile(
    r"</?(?:p|div|span|b|i|u|strong|em|h[1-6])(?:\s[^>]*)?>", re.IGNORECASE
)


def clean_model_markdown(text: str | None) -> str:
    """Convert stray HTML fragments from a model into plain Markdown.

    - <br> becomes a line break in prose, but a space inside Markdown table rows
      (a newline would break the table).
    - <li> becomes a bullet; other formatting tags are dropped.
    - Fenced code blocks are preserved untouched.
    """
    if not text:
        return ""
    text = text.replace("&nbsp;", " ")
    out: list[str] = []
    in_code = False
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("```"):
            in_code = not in_code
            out.append(line)
            continue
        if in_code:
            out.append(line)
            continue
        in_table = stripped.startswith("|")
        line = BR.sub(" " if in_table else "\n", line)
        line = LIST_CLOSE.sub("\n", line)
        line = LIST_WRAPPER.sub("\n", line)
        line = LIST_ITEM.sub("- ", line)
        line = FORMAT_TAG.sub("", line)
        out.append(line)
    result = "\n".join(out)
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result.strip()
