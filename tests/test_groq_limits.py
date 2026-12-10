"""max_tokens is clamped to the model output ceiling."""

from fpsc.llm.groq_client import GroqClient


class FakeCompletions:
    def __init__(self, captured):
        self.captured = captured

    def create(self, **kwargs):
        self.captured.update(kwargs)
        message = type("Message", (), {"content": '{"ok": true}'})()
        choice = type("Choice", (), {"message": message})()
        return type("Response", (), {"choices": [choice]})()


class FakeClient:
    def __init__(self, captured):
        self.chat = type("Chat", (), {"completions": FakeCompletions(captured)})()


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
