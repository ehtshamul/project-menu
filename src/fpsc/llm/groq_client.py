"""Groq API client: live model discovery, retries, JSON parsing."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any

from fpsc import config

DEFAULT_TIMEOUT = 60
MAX_BACKOFF = 60

log = logging.getLogger(__name__)

# Preference order by capability; every name is validated against the live list.
PREFERRED_MODEL_HINTS = (
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
    "allam-2-7b",
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
)
NON_CHAT_HINTS = ("whisper", "tts", "guard", "embed", "orpheus")

# Independent verification prefers a different model than the generator.
VERIFIER_MODEL_HINTS = ("qwen/qwen3.8-27b", "openai/gpt-oss-20b", "openai/gpt-oss-120b")


class LLMError(RuntimeError):
    """User-facing LLM failure (missing key, bad JSON, exhausted retries)."""


class GroqClient:
    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        self.api_key = (api_key or config.groq_api_key()).strip()
        self.model = model
        self.last_finish_reason: str | None = None
        self._client = None

    # -- connection ---------------------------------------------------------
    def client(self):
        if self._client is None:
            if not self.api_key:
                raise LLMError("GROQ_API_KEY is not set. Add it to .env and restart the app.")
            from groq import Groq

            self._client = Groq(api_key=self.api_key, timeout=DEFAULT_TIMEOUT)
        return self._client

    def list_models(self) -> list[str]:
        try:
            data = self.client().models.list()
        except Exception as exc:  # noqa: BLE001 - surface a friendly message
            raise LLMError(f"Could not list Groq models: {exc}") from exc
        return sorted(m.id for m in data.data)

    def resolve_model(self) -> str:
        if self.model:
            return self.model
        override = os.environ.get("GROQ_MODEL", "").strip()
        if override:
            self.model = override
            return override
        configured = (config.settings().get("llm") or {}).get("model")
        if configured:
            self.model = str(configured)
            return self.model
        available = self.list_models()
        for hint in PREFERRED_MODEL_HINTS:
            if hint in available:
                self.model = hint
                return hint
        chat_models = [m for m in available if not any(h in m.lower() for h in NON_CHAT_HINTS)]
        if not chat_models:
            raise LLMError("No chat-capable Groq model is available for this key.")
        self.model = chat_models[0]
        return self.model

    def resolve_verifier_model(self, generator_model: str = "") -> str:
        """Pick a verifier model, preferring one different from the generator."""
        configured = (config.settings().get("llm") or {}).get("verifier_model")
        if configured:
            return str(configured)
        available = [
            m for m in self.list_models()
            if not any(hint in m.lower() for hint in NON_CHAT_HINTS)
        ]
        for hint in VERIFIER_MODEL_HINTS:
            if hint in available and hint != generator_model:
                return hint
        for candidate in available:
            if candidate != generator_model:
                return candidate
        return generator_model or (available[0] if available else "")

    # -- chat ---------------------------------------------------------------
    def _model_chain(self, starting: str) -> list[str]:
        """The starting model, then every other chat model in preference order."""
        try:
            available = self.list_models()
        except LLMError:
            return [starting]
        chain = [starting]
        for hint in PREFERRED_MODEL_HINTS:
            if hint in available and hint not in chain:
                chain.append(hint)
        for model in available:
            if model not in chain and not any(h in model.lower() for h in NON_CHAT_HINTS):
                chain.append(model)
        return chain

    def _create(self, messages: list[dict], model: str, temperature: float,
                max_tokens: int | None, json_mode: bool) -> str:
        llm = config.settings().get("llm") or {}
        ceiling = int(llm.get("max_output_tokens", 4096))
        if max_tokens and max_tokens > ceiling:
            log.warning("Clamping max_tokens %s -> %s (model output limit)", max_tokens, ceiling)
            max_tokens = ceiling
        kwargs: dict[str, Any] = {
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens:
            kwargs["max_tokens"] = max_tokens
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        retries = int(llm.get("max_retries", 4))
        delay = 2.0
        last_error: Exception | None = None
        current = model
        chain: list[str] | None = None
        attempts = 0
        max_attempts = retries + 1
        retried_json = False
        while attempts < max_attempts:
            attempts += 1
            try:
                response = self.client().chat.completions.create(model=current, **kwargs)
                if current != model:
                    # Keep using the model that worked for the rest of the session.
                    self.model = current
                choice = response.choices[0]
                self.last_finish_reason = getattr(choice, "finish_reason", None)
                return choice.message.content or ""
            except Exception as exc:  # noqa: BLE001 - classify below
                last_error = exc
                name = type(exc).__name__
                retryable = name in {
                    "RateLimitError", "APITimeoutError", "APIConnectionError",
                    "InternalServerError", "APIStatusError",
                }
                status = getattr(exc, "status_code", None)
                if status == 400 and "json_validate_failed" in str(exc) and not retried_json:
                    # Often transient: the model's reasoning used up the output budget.
                    retried_json = True
                    max_attempts += 1
                    if "max_tokens" in kwargs:
                        kwargs["max_tokens"] = min(ceiling, kwargs["max_tokens"] + 800)
                    log.warning("Invalid JSON from the model; retrying once with a larger budget")
                    continue
                if not retryable or status == 400 or attempts == max_attempts:
                    break
                if "tokens per day" in str(exc):
                    # This model's daily budget is spent: switch to the next one.
                    chain = chain or self._model_chain(current)
                    index = chain.index(current) if current in chain else -1
                    if index + 1 < len(chain):
                        current = chain[index + 1]
                        max_attempts += 1
                        continue
                retry_after = None
                response = getattr(exc, "response", None)
                if response is not None:
                    retry_after = response.headers.get("retry-after")
                if not retry_after:
                    match = re.search(r"try again in ([\d.]+)\s*s", str(exc), re.IGNORECASE)
                    if match:
                        retry_after = match.group(1)
                wait = min(float(retry_after) + 1, MAX_BACKOFF) if retry_after else delay
                time.sleep(wait)
                delay = min(delay * 2, MAX_BACKOFF)
        raise LLMError(f"Groq request failed after retries: {last_error}")

    @staticmethod
    def parse_json(text: str) -> dict:
        cleaned = text.strip()
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.MULTILINE)
        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise LLMError(f"Groq returned malformed JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise LLMError("Groq returned JSON that is not an object.")
        return data

    def complete_json(self, system: str, user: str, *, temperature: float | None = None,
                      max_tokens: int | None = None, model: str | None = None) -> dict:
        llm = config.settings().get("llm") or {}
        temp = float(temperature if temperature is not None else llm.get("temperature", 0.4))
        chosen = model or self.resolve_model()
        text = self._create(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            model=chosen, temperature=temp, max_tokens=max_tokens, json_mode=True,
        )
        return self.parse_json(text)

    def complete_chat(self, messages: list[dict], *, temperature: float | None = None,
                      max_tokens: int | None = None, model: str | None = None) -> str:
        """Plain chat completion (no JSON mode) returning the assistant text."""
        llm = config.settings().get("llm") or {}
        temp = float(
            temperature if temperature is not None
            else llm.get("chat_temperature", 0.3)
        )
        chosen = model or self.resolve_model()
        text = self._create(
            messages, model=chosen, temperature=temp,
            max_tokens=max_tokens or 1200, json_mode=False,
        )
        if self.last_finish_reason == "length":
            text = text.rstrip() + (
                "\n\n_(The answer was cut off by the model's length limit - "
                "ask a follow-up to continue.)_"
            )
        return text
