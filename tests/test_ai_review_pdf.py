"""AI teacher notes and PDF assessment export."""

import json
import random
import re

from fpsc import db
from fpsc.exam import ai_review, session
from fpsc.export import pdf


class FakeClient:
    model = "fake-model"

    def complete_json(self, system, user, **kwargs):
        ids = re.findall(r'"question_id": "([^"]+)"', user)
        return {"feedback": [{"question_id": qid, "feedback": f"Teacher note for {qid}."} for qid in ids]}


def _conn(tmp_path):
    conn = db.connect(tmp_path / "review.db")
    db.init_db(conn)
    for i in range(3):
        conn.execute(
            "INSERT INTO questions(id, section, topic, topic_id, difficulty, question, "
            "options_json, correct_answer, explanation, source_type) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (f"LIB-{i:04d}", "English" if i == 0 else "Professional",
             "Vocabulary" if i == 0 else "Classification", "vocabulary" if i == 0 else "classification",
             "Medium", f"Question number {i}?", json.dumps(
                 {"A": "alpha", "B": "beta", "C": "gamma", "D": "delta"}),
             "B", f"Explanation for question {i}.", "AI-Generated"),
        )
    conn.commit()
    rows = conn.execute("SELECT id, correct_answer, options_json FROM questions").fetchall()
    questions = [{"id": r["id"], "correct_answer": r["correct_answer"],
                  "options_json": r["options_json"]} for r in rows]
    exam_id = session.create_exam(
        conn, questions, mode="complete", difficulty="Mixed",
        duration_minutes=30, rng=random.Random(5),
    )
    session.start_exam(conn, exam_id)
    keyed = session.exam_questions(conn, exam_id, include_key=True)
    # answer the first correctly, the second wrongly, leave the third unanswered
    session.save_answer(conn, exam_id, keyed[0]["question_id"], keyed[0]["correct_display"])
    wrong = "A" if keyed[1]["correct_display"] != "A" else "B"
    session.save_answer(conn, exam_id, keyed[1]["question_id"], wrong)
    session.submit_exam(conn, exam_id)
    return conn, exam_id


def test_ai_review_generates_notes_for_mistakes(tmp_path):
    conn, exam_id = _conn(tmp_path)
    outcome = ai_review.build_review(conn, exam_id, client=FakeClient())
    assert outcome["saved"] == 2  # one wrong + one unanswered
    markdown = ai_review.feedback_markdown(conn, exam_id)
    assert "Teacher's notes" in markdown

    again = ai_review.build_review(conn, exam_id, client=FakeClient())
    assert again["saved"] == 0


def test_pdf_export_creates_valid_file(tmp_path):
    conn, exam_id = _conn(tmp_path)
    ai_review.build_review(conn, exam_id, client=FakeClient())
    path = pdf.export_exam_pdf(conn, exam_id, path=tmp_path / "assessment.pdf")
    assert path.exists()
    data = path.read_bytes()
    assert data.startswith(b"%PDF")
    assert len(data) > 1000


def test_pdf_export_without_ai_notes(tmp_path):
    conn, exam_id = _conn(tmp_path)
    path = pdf.export_exam_pdf(conn, exam_id, path=tmp_path / "plain.pdf")
    assert path.read_bytes().startswith(b"%PDF")
