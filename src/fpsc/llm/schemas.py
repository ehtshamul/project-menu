"""Structured LLM output schemas, validated with Pydantic."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

OPTION_KEYS = ("A", "B", "C", "D")
Section = Literal["English", "Professional"]
Difficulty = Literal["Easy", "Medium", "Hard"]


class MCQ(BaseModel):
    section: Section
    topic: str = Field(min_length=2, max_length=200)
    difficulty: Difficulty
    question: str = Field(min_length=10, max_length=2000)
    options: dict[str, str]
    correct_answer: Literal["A", "B", "C", "D"]
    explanation: str = Field(min_length=10, max_length=3000)
    source_reference: str | None = None

    @field_validator("options")
    @classmethod
    def validate_options(cls, value: dict[str, str]) -> dict[str, str]:
        keys = tuple(sorted(value))
        if keys != OPTION_KEYS:
            raise ValueError(f"options must have exactly keys A, B, C, D (got {keys})")
        cleaned = {key: text.strip() for key, text in value.items()}
        if any(not text for text in cleaned.values()):
            raise ValueError("options must all be non-empty")
        if len(set(cleaned.values())) != 4:
            raise ValueError("options must be distinct")
        return cleaned

    @model_validator(mode="after")
    def answer_must_exist(self) -> "MCQ":
        if self.correct_answer not in self.options:
            raise ValueError("correct_answer must reference an existing option")
        if self.question.strip() == self.explanation.strip():
            raise ValueError("explanation must differ from the question")
        return self


class MCQBatch(BaseModel):
    questions: list[MCQ] = Field(default_factory=list)


class VerificationResult(BaseModel):
    independent_answer: Literal["A", "B", "C", "D", "Unsure"]
    agrees_with_key: bool
    evidence_supported: bool
    alternatives_unsupported: bool
    verdict: Literal["Verified", "Needs Review", "Rejected"]
    evidence_quote: str = Field(default="", max_length=800)
    notes: str = Field(default="", max_length=1500)
    # Diagnostics stored when the verifier itself failed (never set by the model).
    error: str = Field(default="", max_length=1500)
    raw_response: str = Field(default="", max_length=6000)
    attempts: int = 0


class GeneratedQuestion(MCQ):
    source_type: str = "AI-Generated"
    verification_status: Literal["Verified", "Needs Review", "Rejected"] = "Needs Review"
