"""Shared helpers for the Gradio interface."""

from __future__ import annotations

import html

from fpsc import db


def open_db():
    return db.connect()


def format_seconds(total: int) -> str:
    total = max(0, int(total))
    hours, rem = divmod(total, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def nav_markdown(items: list[dict]) -> str:
    cells = [f"{'✅' if item['answered'] else '⬜'} {item['number']}" for item in items]
    rows = [" · ".join(cells[i:i + 10]) for i in range(0, len(cells), 10)]
    answered = sum(1 for item in items if item["answered"])
    return f"**Question map** ({answered}/{len(items)} answered)\n\n" + "  \n".join(rows)


def jump_choices(items: list[dict]) -> list[tuple[str, int]]:
    return [
        (f"Question {item['number']}" + (" ✓" if item["answered"] else ""), item["number"] - 1)
        for item in items
    ]


def escape(text: str | None) -> str:
    return html.escape(text or "")


def notice(kind: str, text: str) -> str:
    icon = {"ok": "✅", "warn": "⚠️", "error": "❌", "info": "ℹ️"}.get(kind, "")
    return f"{icon} {text}"
