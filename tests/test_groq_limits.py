"""max_tokens is clamped to the model output ceiling."""

from fpsc.llm.groq_client import GroqClient


class FakeCompletions:
    def __init__(self, captured, finish_reason=None):
        self.captured = captured
        self.finish_reason = finish_reason

    def create(self, **kwargs):
        self.captured.update(kwargs)
        message = type("Message", (), {"content": '{"ok": true}'})()
        choice = type("Choice", (), {"message": message, "finish_reason": self.finish_reason})()
        return type("Response", (), {"choices": [choice]})()


class FakeClient:
    def __init__(self, captured, finish_reason=None):
        self.chat = type(
            "Chat", (), {"completions": FakeCompletions(captured, finish_reason)}
        )()


def _run(monkeypatch, max_tokens):
    captured = {}
    client = GroqClient(api_key="fake-key", model="fake-model")
    monkeypatch.setattr(client, "client", lambda: FakeClient(captured))
    client._create([{"role": "user", "content": "hi"}], "fake-model", 0.1, max_tokens, True)
    return captured


def test_oversized_max_tokens_is_clamped(monkeypatch):
    captured = _run(monkeypatch, 5000)
    assert captured["max_tokens"] == 4096


def test_reasonable_max_tokens_is_unchanged(monkeypatch):
    captured = _run(monkeypatch, 1800)
    assert captured["max_tokens"] == 1800


def test_generation_batch_stays_under_the_cap():
    from fpsc.generation import generator

    assert max(1600, generator.MAX_PER_CALL * 900) <= 4096


def test_verifier_model_differs_from_generator(monkeypatch):
    client = GroqClient(api_key="fake")
    monkeypatch.setattr(
        client, "list_models",
        lambda: ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "whisper-large-v3"],
    )
    assert client.resolve_verifier_model("openai/gpt-oss-120b") == "qwen/qwen3.8-27b"


def test_verifier_model_falls_back_when_only_one_model(monkeypatch):
    client = GroqClient(api_key="fake")
    monkeypatch.setattr(client, "list_models", lambda: ["openai/gpt-oss-120b"])
    assert client.resolve_verifier_model("openai/gpt-oss-120b") == "openai/gpt-oss-120b"


def test_truncated_answer_is_marked(monkeypatch):
    captured = {}
    client = GroqClient(api_key="fake-key", model="fake-model")
    monkeypatch.setattr(client, "client", lambda: FakeClient(captured, finish_reason="length"))
    text = client.complete_chat([{"role": "user", "content": "hi"}], max_tokens=100)
    assert "cut off" in text


def test_complete_answer_is_not_marked(monkeypatch):
    captured = {}
    client = GroqClient(api_key="fake-key", model="fake-model")
    monkeypatch.setattr(client, "client", lambda: FakeClient(captured, finish_reason="stop"))
    text = client.complete_chat([{"role": "user", "content": "hi"}], max_tokens=100)
    assert "cut off" not in text


class InvalidJSONError(Exception):
    status_code = 400

    def __str__(self):
        return "Error code: 400 - json_validate_failed: max completion tokens reached"


class FlakyClient:
    def __init__(self):
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if len(self.calls) == 1:
            raise InvalidJSONError()
        message = type("Message", (), {"content": '{"ok": true}'})()
        choice = type("Choice", (), {"message": message, "finish_reason": "stop"})()
        return type("Response", (), {"choices": [choice]})()


def test_invalid_json_is_retried_once_with_larger_budget(monkeypatch):
    flaky = FlakyClient()
    client = GroqClient(api_key="fake-key", model="fake-model")
    monkeypatch.setattr(
        client, "client", lambda: type("C", (), {"chat": type("Chat", (), {"completions": flaky})()})()
    )
    result = client.complete_json("system", "user", max_tokens=900)
    assert result == {"ok": True}
    assert len(flaky.calls) == 2
    assert flaky.calls[1]["max_tokens"] == 1700
