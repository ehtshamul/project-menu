"""Shared question-availability rules used by generation and exam assembly."""

from __future__ import annotations

SCOPES = ("all", "shared", "own")
SCOPE_LABELS = {
    "All my questions + shared FPSC bank": "all",
    "Only the shared FPSC bank": "shared",
    "Only questions from my documents": "own",
}


def scope_clause(scope: str = "all", user_id: int | None = None,
                 column: str = "user_id") -> tuple[str, tuple]:
    """SQL fragment restricting questions to the chosen bank scope."""
    if scope == "shared":
        return f"{column} IS NULL", ()
    if scope == "own":
        if user_id is None:
            return "1=0", ()
        return f"{column} = ?", (user_id,)
    if user_id is None:
        return f"{column} IS NULL", ()
    return f"({column} IS NULL OR {column} = ?)", (user_id,)
