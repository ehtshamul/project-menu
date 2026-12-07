"""Export question bank, exams, results, extracted text and document metadata."""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path

from fpsc import config


def exports_dir() -> Path:
    path = config.project_path("data", "exports")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def export_questions(conn, path: Path | None = None) -> Path:
    path = path or exports_dir() / f"questions-{_stamp()}.csv"
    rows = conn.execute(
        "SELECT id, section, topic, difficulty, question, options_json, correct_answer, "
        "explanation, source_type, source_reference, verification_status, created_at, "
        "usage_count FROM questions ORDER BY id"
    ).fetchall()
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["id", "section", "topic", "difficulty", "question", "options",
                         "correct_answer", "explanation", "source_type", "source_reference",
                         "verification_status", "created_at", "usage_count"])
        for row in rows:
            writer.writerow([
                row["id"], row["section"], row["topic"], row["difficulty"], row["question"],
                row["options_json"], row["correct_answer"], row["explanation"],
                row["source_type"], row["source_reference"], row["verification_status"],
                row["created_at"], row["usage_count"],
            ])
    return path


def export_results(conn, path: Path | None = None) -> Path:
    path = path or exports_dir() / f"results-{_stamp()}.csv"
    rows = conn.execute(
        "SELECT r.exam_id, e.mode, e.difficulty, r.total_marks, r.obtained_marks, r.percentage, "
        "r.correct, r.incorrect, r.unanswered, r.english_score, r.professional_score, "
        "r.negative_marks, r.computed_at FROM results r JOIN mock_exams e ON e.id=r.exam_id "
        "ORDER BY r.computed_at DESC"
    ).fetchall()
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["exam_id", "mode", "difficulty", "total_marks", "obtained_marks",
                         "percentage", "correct", "incorrect", "unanswered", "english_score",
                         "professional_score", "negative_marks", "computed_at"])
        for row in rows:
            writer.writerow([row[key] for key in row.keys()])
    return path


def export_document_metadata(conn, path: Path | None = None) -> Path:
    path = path or exports_dir() / f"documents-{_stamp()}.csv"
    rows = conn.execute(
        "SELECT rel_path, book, page_number, order_index, ocr_confidence, status, "
        "flags_json, file_hash, file_size FROM document_pages ORDER BY rel_path"
    ).fetchall()
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["rel_path", "book", "page_number", "order_index", "ocr_confidence",
                         "status", "flags", "file_hash", "file_size"])
        for row in rows:
            writer.writerow([row[key] for key in row.keys()])
    return path


def export_extracted_text(conn, path: Path | None = None) -> Path:
    path = path or exports_dir() / f"extracted-text-{_stamp()}.jsonl"
    rows = conn.execute(
        "SELECT rel_path, page_number, ocr_confidence, flags_json, ocr_text "
        "FROM document_pages WHERE ocr_text IS NOT NULL ORDER BY rel_path"
    ).fetchall()
    with open(path, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps({key: row[key] for key in row.keys()}, ensure_ascii=False) + "\n")
    return path


def export_exam(conn, exam_id: str, path: Path | None = None) -> Path:
    path = path or exports_dir() / f"exam-{exam_id}.json"
    exam = conn.execute("SELECT * FROM mock_exams WHERE id=?", (exam_id,)).fetchone()
    if not exam:
        raise ValueError(f"Unknown exam: {exam_id}")
    questions = conn.execute(
        "SELECT eq.order_index, eq.option_order_json, q.id, q.section, q.topic, q.difficulty, "
        "q.question, q.options_json, q.correct_answer, q.explanation, q.source_reference, "
        "ua.selected_answer FROM exam_questions eq JOIN questions q ON q.id=eq.question_id "
        "LEFT JOIN user_answers ua ON ua.exam_id=eq.exam_id AND ua.question_id=eq.question_id "
        "WHERE eq.exam_id=? ORDER BY eq.order_index",
        (exam_id,),
    ).fetchall()
    result = conn.execute("SELECT * FROM results WHERE exam_id=?", (exam_id,)).fetchone()
    payload = {
        "exam": dict(exam),
        "questions": [dict(row) for row in questions],
        "result": dict(result) if result else None,
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path
