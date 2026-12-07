"""Compute question quotas per section, topic and difficulty from the blueprint."""

from __future__ import annotations

from dataclasses import dataclass

from fpsc import config, syllabus


@dataclass(frozen=True)
class Quota:
    section: str
    topic_id: str
    difficulty: str
    count: int


def _largest_remainder(total: int, weights: dict[str, float], rotation: int = 0) -> dict[str, int]:
    """Proportional integer allocation with rotating tie-breaks."""
    keys = list(weights)
    if total <= 0 or not keys:
        return {key: 0 for key in keys}
    weight_sum = sum(weights.values()) or 1.0
    exact = {key: total * weights[key] / weight_sum for key in keys}
    counts = {key: int(exact[key]) for key in keys}
    remainder = total - sum(counts.values())
    ranked = sorted(
        keys,
        key=lambda key, n=len(keys): (
            -(exact[key] - counts[key]),
            (keys.index(key) - rotation) % n,
        ),
    )
    for key in ranked[:remainder]:
        counts[key] += 1
    return counts


def english_counts(total: int, rotation: int = 0,
                   area_ids: list[str] | None = None) -> dict[str, int]:
    areas = area_ids or [t.id for t in syllabus.english_topics()]
    return _largest_remainder(total, {area: 1.0 for area in areas}, rotation)


def professional_counts(total: int, rotation: int = 0,
                         category_ids: list[str] | None = None) -> dict[str, int]:
    categories = category_ids or [t.id for t in syllabus.professional_topics()]
    weights_cfg = config.blueprint()["sections"]["professional"].get("categories", {})
    weights = {cat: float(weights_cfg.get(cat, 1)) for cat in categories}
    return _largest_remainder(total, weights, rotation)


def split_difficulty(total: int, mix: dict[str, float]) -> dict[str, int]:
    labels = {"easy": "Easy", "medium": "Medium", "hard": "Hard"}
    alloc = _largest_remainder(total, {key: mix.get(key, 0.0) for key in labels})
    return {labels[key]: alloc[key] for key in labels if alloc[key] > 0}


def difficulty_mix(difficulty: str) -> dict[str, float]:
    mixes = config.blueprint()["difficulty_mix"]
    return mixes.get(difficulty, mixes["Mixed"])


def section_counts(mode: str, question_count: int | None = None) -> tuple[int, int]:
    """Return (english_questions, professional_questions) preserving the 20:80 ratio."""
    if mode == "english":
        return (question_count or 20), 0
    if mode == "professional":
        return 0, (question_count or 80)
    total = question_count or 100
    english = max(1, round(total * 0.2))
    return english, total - english


def build_quotas(
    mode: str = "complete",
    difficulty: str = "Mixed",
    question_count: int | None = None,
    rotation: int = 0,
    professional_topics: list[str] | None = None,
) -> list[Quota]:
    english_total, professional_total = section_counts(mode, question_count)
    mix = difficulty_mix(difficulty)
    quotas: list[Quota] = []

    if english_total:
        for area_id, count in english_counts(english_total, rotation).items():
            for level, n in split_difficulty(count, mix).items():
                quotas.append(Quota("english", area_id, level, n))

    if professional_total:
        for cat_id, count in professional_counts(
            professional_total, rotation, professional_topics or None
        ).items():
            for level, n in split_difficulty(count, mix).items():
                quotas.append(Quota("professional", cat_id, level, n))

    return quotas


def quotas_summary(quotas: list[Quota]) -> dict[str, int]:
    summary: dict[str, int] = {}
    for quota in quotas:
        summary[quota.section] = summary.get(quota.section, 0) + quota.count
    return summary
