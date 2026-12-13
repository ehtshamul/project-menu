"""Folder-name topic matching and Groq JSON parsing (no network)."""

import pytest

from fpsc.ingest import scanner
from fpsc.llm.groq_client import GroqClient, LLMError


@pytest.mark.parametrize(
    ("folder", "expected"),
    [
        ("Classification - theory and practice (Dewey Decimal Classification, Library of Congress Classification)", "classification"),
        ("Cataloguing - theory and practice (AACR2, RDA, MARC 21, subject headings)", "cataloguing"),
        ("Introduction to Library and Information Science", "intro-lis"),
        ("Library rules, policies, user discipline and management of library premises", "library-rules"),
        ("Basic IT knowledge", "basic-it"),
        ("Digital libraries and online medical information resources", "digital-libraries"),
        ("Preservation and conservation of library material, public records and rare material", "preservation"),
        ("Rules and procedures for write-off of library losses", "write-off"),
        ("Vocabulary", "vocabulary"),
        ("Grammar Usage", "grammar-usage"),
        ("Sentence Structuring", "sentence-structuring"),
    ],
)
def test_match_topics(folder, expected):
    assert scanner.match_topics(folder) == [expected]


def test_unknown_folder_is_unassigned():
    assert scanner.match_topics("Zebra photographs") == []


def test_parse_json_plain():
    assert GroqClient.parse_json('{"a": 1}') == {"a": 1}


def test_parse_json_fenced():
    assert GroqClient.parse_json('```json\n{"questions": []}\n```') == {"questions": []}


def test_parse_json_rejects_malformed():
    with pytest.raises(LLMError):
        GroqClient.parse_json("{not json")


def test_parse_json_wraps_bare_list():
    assert GroqClient.parse_json('[{"question": "q"}]') == {"questions": [{"question": "q"}]}


def test_parse_json_takes_first_complete_object():
    assert GroqClient.parse_json('Here: {"a": 1} then {"b": 2}') == {"a": 1}


def test_parse_json_recovers_object_from_prose():
    assert GroqClient.parse_json('Sure! {"x": [1, 2]} Hope that helps.') == {"x": [1, 2]}


def test_complete_json_repairs_invalid_reply(monkeypatch):
    client = GroqClient(api_key="fake-key", model="fake-model")
    replies = iter(["this is not json", '{"ok": true}'])
    monkeypatch.setattr(client, "_create", lambda *args, **kwargs: next(replies))
    assert client.complete_json("system", "user") == {"ok": True}


def test_complete_json_falls_back_when_schema_is_rejected(monkeypatch):
    client = GroqClient(api_key="fake-key", model="fake-model")

    def fake_create(messages, model, temperature, max_tokens, json_mode,
                    json_schema=None, schema_name="response"):
        if json_schema:
            raise LLMError("response_format json_schema is not supported by this model")
        return '{"ok": true}'

    monkeypatch.setattr(client, "_create", fake_create)
    assert client.complete_json("system", "user", schema={"type": "object"}) == {"ok": True}


def test_complete_json_reports_raw_reply_when_all_attempts_fail(monkeypatch):
    client = GroqClient(api_key="fake-key", model="fake-model")
    monkeypatch.setattr(client, "_create", lambda *args, **kwargs: "still not json")
    with pytest.raises(LLMError) as info:
        client.complete_json("system", "user", repair_attempts=1)
    assert info.value.raw == "still not json"
    assert info.value.attempts == 2


def test_missing_api_key_raises(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    client = GroqClient(api_key="")
    with pytest.raises(LLMError):
        client.client()
