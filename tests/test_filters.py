"""Topic-scoped quotas, source filtering and honest generation reporting."""

import json

from fpsc import db, syllabus
from fpsc.generation import assembly, generator
from fpsc.generation.blueprint import Quota, build_quotas


def _conn(tmp_path):
    conn = db.connect(tmp_path / "filters.db")
    db.init_db(conn)
    db.sync_topics(conn)
    return conn


def _insert_question(conn, qid, topic_id="classification", difficulty="Medium",
                     status="Verified", source_type="AI-Generated"):
    conn.execute(
        "INSERT INTO questions(id, section, topic, topic_id, difficulty, question, "
        "options_json, correct_answer, explanation, source_type, verification_status) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (qid, "Professional", topic_id.title(), topic_id, difficulty,
         f"Question {qid} about library science?",
         json.dumps({"A": "a", "B": "b", "C": "c", "D": "d"}),
         "B", "Because.", source_type, status),
    )
    conn.commit()


def _question(**overrides):
    data = {
        "section": "Professional", "topic": "Classification: Theory and Practice",
        "difficulty": "Medium",
        "question": "Which DDC class covers library science?",
        "options": {"A": "000", "B": "020", "C": "300", "D": "500"},
        "correct_answer": "B", "explanation": "020 is library science.",
    }
    data.update(overrides)
    return data


class FakeClient:
    def __init__(self, response):
        self.response = response

    def complete_json(self, system, user, **kwargs):
        return self.response


def test_quotas_only_for_selected_professional_topics():
    quotas = build_quotas(
        "professional", "Mixed", 20,
        professional_topics=["reference-services", "digital-libraries"],
    )
    assert {q.topic_id for q in quotas} == {"reference-services", "digital-libraries"}


def test_professional_mode_excludes_english():
    english = {t.id for t in syllabus.english_topics()}
    quotas = build_quotas("professional", "Mixed", 100)
    assert quotas
    assert all(q.topic_id not in english for q in quotas)


def test_selection_respects_source_filter(tmp_path):
    conn = _conn(tmp_path)
    _insert_question(conn, "LIB-0001", source_type="Uploaded Book")
    _insert_question(conn, "LIB-0002", source_type="AI-Generated (web research)")
    quotas = [Quota("professional", "classification", "Medium", 2)]
    selected, _ = assembly.select_for_quotas(
        conn, quotas, source_types=("AI-Generated (web research)",)
    )
    assert [item["id"] for item in selected] == ["LIB-0002"]


def test_web_only_generation_skips_books(monkeypatch, tmp_path):
    conn = _conn(tmp_path)
    calls = {"book": 0, "web": 0}
    monkeypatch.setattr(
        generator, "_retrieve_evidence",
        lambda *a, **k: calls.__setitem__("book", calls["book"] + 1) or [],
    )
    monkeypatch.setattr(
        generator, "_web_evidence",
        lambda *a, **k: calls.__setitem__("web", calls["web"] + 1) or [],
    )
    generator.fill_shortages(
        conn, FakeClient({"questions": [_question()]}),
        [Quota("professional", "classification", "Medium", 1)],
        use_evidence=True, use_web=False, source_mode="web",
    )
    assert calls == {"book": 0, "web": 1}


def test_book_only_generation_skips_web(monkeypatch, tmp_path):
    conn = _conn(tmp_path)
    calls = {"book": 0, "web": 0}
    monkeypatch.setattr(
        generator, "_retrieve_evidence",
        lambda *a, **k: calls.__setitem__("book", calls["book"] + 1) or [],
    )
    monkeypatch.setattr(
        generator, "_web_evidence",
        lambda *a, **k: calls.__setitem__("web", calls["web"] + 1) or [],
    )
    generator.fill_shortages(
        conn, FakeClient({"questions": [_question()]}),
        [Quota("professional", "classification", "Medium", 1)],
        use_evidence=True, use_web=True, source_mode="book",
    )
    assert calls == {"book": 1, "web": 0}


def test_web_evidence_is_labelled(monkeypatch, tmp_path):
    conn = _conn(tmp_path)
    monkeypatch.setattr(generator, "_web_evidence", lambda *a, **k: [
        {"text": "some web text", "source_reference": "https://example.org",
         "ocr_confidence": None}
    ])
    generator.fill_shortages(
        conn, FakeClient({"questions": [_question()]}),
        [Quota("professional", "classification", "Medium", 1)],
        use_evidence=False, use_web=True, source_mode="web",
    )
    row = conn.execute("SELECT source_type FROM questions").fetchone()
    assert row["source_type"] == "AI-Generated (web research)"


def test_invalid_questions_are_counted(tmp_path):
    conn = _conn(tmp_path)
    result = generator.fill_shortages(
        conn, FakeClient({"questions": [_question(difficulty="Easy")]}),
        [Quota("professional", "classification", "Medium", 1)],
        use_evidence=False, max_calls_per_quota=2,
    )
    stats = result.per_topic["Classification: Theory and Practice"]
    assert stats["invalid"] == 2
    assert stats["generated"] == 0


def test_report_includes_satisfied_topics(tmp_path):
    conn = _conn(tmp_path)
    _insert_question(conn, "LIB-0001")
    result = generator.fill_shortages(
        conn, FakeClient({"questions": []}),
        [Quota("professional", "classification", "Medium", 1)],
        use_evidence=False,
    )
    stats = result.per_topic["Classification: Theory and Practice"]
    assert stats["target"] == 1
    assert stats["available"] == 1
    assert stats["requested"] == 0
