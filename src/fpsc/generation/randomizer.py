"""Randomise question order and answer-option order while tracking the key."""

from __future__ import annotations

import random
from dataclasses import dataclass

LETTERS = "ABCD"


@dataclass
class ShuffledQuestion:
    question_id: str
    option_order: list[str]  # display position -> original option key
    displayed_answer: str  # letter of the correct answer after shuffling

    @property
    def option_order_json(self) -> str:
        import json

        return json.dumps(self.option_order)


def shuffle_options(correct_answer: str, rng: random.Random) -> ShuffledQuestion:
    originals = list(LETTERS)
    rng.shuffle(originals)
    displayed = LETTERS[originals.index(correct_answer)]
    return ShuffledQuestion(
        question_id="", option_order=originals, displayed_answer=displayed
    )


def build_exam_order(questions: list[dict], rng: random.Random) -> list[dict]:
    """Shuffle question order and each question's options.

    Each input question needs: id, correct_answer, options_json.
    Returns records with order_index, option_order and displayed_answer.
    """
    ordered = list(questions)
    rng.shuffle(ordered)
    records = []
    for index, question in enumerate(ordered):
        shuffled = shuffle_options(question["correct_answer"], rng)
        records.append({
            "question_id": question["id"],
            "order_index": index,
            "option_order": shuffled.option_order,
            "displayed_answer": shuffled.displayed_answer,
        })
    return records


def display_options(options: dict[str, str], option_order: list[str]) -> dict[str, str]:
    """Map original options into the displayed A-D positions."""
    return {LETTERS[i]: options[key] for i, key in enumerate(option_order)}


def to_original(selected_display: str, option_order: list[str]) -> str | None:
    """Convert a displayed letter back to the original option key."""
    index = LETTERS.find(selected_display)
    if index < 0 or index >= len(option_order):
        return None
    return option_order[index]
