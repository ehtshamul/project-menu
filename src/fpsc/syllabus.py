"""Helpers for walking the authoritative syllabus structure."""

from __future__ import annotations

from dataclasses import dataclass

from fpsc import config


@dataclass(frozen=True)
class Topic:
    id: str
    name: str
    section: str  # "english" | "professional"
    part: str
    subtopics: tuple[str, ...]

    @property
    def label(self) -> str:
        return f"{self.section}: {self.name}"


def all_topics() -> list[Topic]:
    topics: list[Topic] = []
    for section in config.syllabus()["sections"]:
        entries = section.get("areas") or section.get("categories") or []
        for entry in entries:
            topics.append(
                Topic(
                    id=entry["id"],
                    name=entry["name"],
                    section=section["id"],
                    part=section["part"],
                    subtopics=tuple(entry.get("subtopics", [])),
                )
            )
    return topics


def topic_by_id(topic_id: str) -> Topic | None:
    return next((t for t in all_topics() if t.id == topic_id), None)


def english_topics() -> list[Topic]:
    return [t for t in all_topics() if t.section == "english"]


def professional_topics() -> list[Topic]:
    return [t for t in all_topics() if t.section == "professional"]


def section_marks(section_id: str) -> int:
    for section in config.syllabus()["sections"]:
        if section["id"] == section_id:
            return int(section["marks"])
    raise KeyError(section_id)


def excluded_subjects() -> list[str]:
    return list(config.syllabus().get("excluded_subjects", []))
