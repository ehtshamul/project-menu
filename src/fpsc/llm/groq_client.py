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


def _schema_unsupported(exc: Exception) -> bool:
    """True when the provider rejected structured output rather than rate-limiting."""
    text = str(exc).lower()
    return any(
        hint in text
        for hint in ("response_format", "json_schema", "structured output", "schema", "400")
    )


class LLMError(RuntimeError):
    """User-facing LLM failure (missing key, bad JSON, exhausted retries)."""

    def __init__(self, message: str, *, raw: str = "", attempts: int = 0) -> None:
        super().__init__(message)
        self.raw = raw
        self.attempts = attempts


class GroqClient:
    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        self.api_key = (api_key or config.groq_api_key()).strip()
        self.model = model
        self._client = None

    # -- connection ---------------------------------------------------------
    def client(self):
        if self._client is None:
            if not self.api_key:
                raise LLMError("GROQ_API_KEY is not set. Add it to .env and restart the app.")
            from groq import Groq

            timeout = float((config.settings().get("llm") or {}).get("timeout_seconds", DEFAULT_TIMEOUT))
            self._client = Groq(api_key=self.api_key, timeout=timeout)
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
                max_tokens: int | None, json_mode: bool,
                json_schema: dict | None = None, schema_name: str = "response") -> str:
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
        if json_schema:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name, "strict": True, "schema": json_schema,
                },
            }
        elif json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        retries = int(llm.get("max_retries", 4))
        delay = 2.0
        last_error: Exception | None = None
        current = model
        chain: list[str] | None = None
        attempts = 0
        max_attempts = retries + 1
        while attempts < max_attempts:
            attempts += 1
            try:
                response = self.client().chat.completions.create(model=current, **kwargs)
                if current != model:
                    # Keep using the model that worked for the rest of the session.
                    self.model = current
                return response.choices[0].message.content or ""
            except Exception as exc:  # noqa: BLE001 - classify below
                last_error = exc
                name = type(exc).__name__
                retryable = name in {
                    "RateLimitError", "APITimeoutError", "APIConnectionError",
                    "InternalServerError", "APIStatusError",
                }
                status = getattr(exc, "status_code", None)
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
        """Parse the reply, recovering the first complete JSON object.

        Handles markdown fences, prose around the JSON, and several
        concatenated objects (only the first complete one is accepted).
        """
        cleaned = text.strip()
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.MULTILINE)
        decoder = json.JSONDecoder()
        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError:
            data = None
            for match in re.finditer(r"[\[{]", cleaned):
                try:
                    candidate, _ = decoder.raw_decode(cleaned[match.start():])
                except json.JSONDecodeError:
                    continue
                data = candidate
                break
            if data is None:
                raise LLMError("Groq returned malformed JSON.", raw=text)
        if isinstance(data, list):
            # A bare list of questions is a common model shortcut.
            return {"questions": data}
        if not isinstance(data, dict):
            raise LLMError("Groq returned JSON that is not an object.", raw=text)
        return data

    def complete_json(self, system: str, user: str, *, temperature: float | None = None,
                      max_tokens: int | None = None, model: str | None = None,
                      schema: dict | None = None, schema_name: str = "response",
                      response_model=None, repair_attempts: int | None = None) -> dict:
        """Ask for JSON, validate it, and repair once if the model returns junk.

        `schema` enables structured output (with an automatic fallback to plain
        JSON mode for models that reject it); `response_model` is an optional
        Pydantic class used to validate the parsed object before returning.
        """
        llm = config.settings().get("llm") or {}
        temp = float(temperature if temperature is not None else llm.get("temperature", 0.4))
        chosen = model or self.resolve_model()
        if repair_attempts is None:
            repair_attempts = int(llm.get("json_repair_attempts", 1))
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        raw = ""
        last_error: Exception | None = None
        attempts = 0
        active_schema = schema
        for attempt in range(repair_attempts + 1):
            attempts = attempt + 1
            try:
                if attempt == 0:
                    payload = messages
                else:
                    payload = messages + [
                        {"role": "assistant", "content": raw[:6000] or "(empty reply)"},
                        {"role": "user", "content": (
                            "Your previous reply was not valid JSON for the required "
                            "schema. Return ONLY the corrected JSON object - no prose, "
                            "no markdown fences."
                        )},
                    ]
                try:
                    raw = self._create(
                        payload, model=chosen,
                        temperature=temp if attempt == 0 else 0.1,
                        max_tokens=max_tokens, json_mode=True,
                        json_schema=active_schema, schema_name=schema_name,
                    )
                except LLMError as exc:
                    if active_schema and _schema_unsupported(exc):
                        log.warning("Structured output rejected; falling back to JSON mode.")
                        active_schema = None
                        raw = self._create(
                            payload, model=chosen,
                            temperature=temp if attempt == 0 else 0.1,
                            max_tokens=max_tokens, json_mode=True,
                        )
                    else:
                        raise
                data = self.parse_json(raw)
                if response_model is not None:
                    response_model.model_validate(data)
                return data
            except LLMError as exc:
                last_error = exc
            except ValueError as exc:  # includes pydantic ValidationError
                last_error = exc
            log.warning(
                "JSON attempt %s/%s failed: %s", attempts, repair_attempts + 1, last_error
            )
        raise LLMError(
            f"Groq returned invalid JSON after {attempts} attempt(s): {last_error}",
            raw=raw, attempts=attempts,
        )
