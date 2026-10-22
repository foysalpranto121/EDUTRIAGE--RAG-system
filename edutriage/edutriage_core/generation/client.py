"""
HTTP client for a llama.cpp ``llama-server`` (or any OpenAI-compatible server).

Design notes
------------
* **Standard library only.**  The Django virtual environment must not grow a
  torch stack (plan principle 5, and the 8 GB RAM budget), so this module
  uses ``urllib.request`` and nothing else.
* **No retries.**  The pipeline's repair loop is the retry mechanism; a silent
  retry here would hide a failing server from the trace.
* **Greedy by default.**  The proposal requires reproducible decoding, so
  ``temperature`` defaults to 0.0 and a fixed seed is sent when given.
* **Constrained output.**  ``json_schema`` and ``grammar`` map onto llama.cpp's
  ``response_format`` extension, so the 3B model can only emit output the
  pipeline can parse.
* **Log-probabilities.**  The mean log-probability of the generated tokens is
  the generator-confidence signal (proposal §5.2), and llama.cpp returns it at
  no extra cost.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from .errors import LLMError, LLMUnavailable

#: IPv4 loopback: on Windows "localhost" tries ::1 first and costs about 2 s per request.
DEFAULT_BASE_URL = "http://127.0.0.1:8080"
DEFAULT_MODEL = "qwen2.5-3b-instruct"
DEFAULT_TIMEOUT = 120.0


@dataclass(frozen=True)
class Completion:
    """One generator response."""

    text: str
    data: dict[str, Any] | None
    tokens_in: int
    tokens_out: int
    mean_logprob: float | None
    latency_ms: int
    model: str
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def tokens_per_second(self) -> float:
        if self.latency_ms <= 0:
            return 0.0
        return round(self.tokens_out / (self.latency_ms / 1000.0), 2)


@dataclass(frozen=True)
class ModelInfo:
    """What the server says about the model it is serving."""

    name: str
    context_length: int | None = None
    source: str = "unknown"

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "context_length": self.context_length,
            "source": self.source,
        }


class LlamaClient:
    """A thin client for an OpenAI-compatible chat endpoint."""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        timeout: float = DEFAULT_TIMEOUT,
        api_key: str | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.api_key = api_key

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        json_schema: dict[str, Any] | None = None,
        grammar: str | None = None,
        temperature: float = 0.0,
        top_p: float = 1.0,
        max_tokens: int = 512,
        seed: int | None = 42,
        logprobs: bool = True,
        stop: list[str] | None = None,
    ) -> Completion:
        """Send a chat request and return the parsed completion.

        ``json_schema`` and ``grammar`` are mutually exclusive; when both are
        given the schema wins, because it is the stricter constraint.
        """
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if seed is not None:
            body["seed"] = seed
        if stop:
            body["stop"] = stop
        if logprobs:
            body["logprobs"] = True
            body["top_logprobs"] = 1

        response_format = _response_format(json_schema=json_schema, grammar=grammar)
        if response_format is not None:
            body["response_format"] = response_format

        payload = self._post("/v1/chat/completions", body)
        return _parse_chat_completion(payload, model=self.model)

    def complete(
        self,
        prompt: str,
        *,
        json_schema: dict[str, Any] | None = None,
        grammar: str | None = None,
        temperature: float = 0.0,
        top_p: float = 1.0,
        max_tokens: int = 512,
        seed: int | None = 42,
        logprobs: bool = True,
        stop: list[str] | None = None,
    ) -> Completion:
        """Send a raw completion request (used for log-probability probes)."""
        body: dict[str, Any] = {
            "model": self.model,
            "prompt": prompt,
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if seed is not None:
            body["seed"] = seed
        if stop:
            body["stop"] = stop
        if logprobs:
            body["logprobs"] = True
            body["top_logprobs"] = 1

        response_format = _response_format(json_schema=json_schema, grammar=grammar)
        if response_format is not None:
            body["response_format"] = response_format

        payload = self._post("/completion", body)
        return _parse_completion(payload, model=self.model)

    def model_info(self) -> ModelInfo:
        """Ask the server which model it is serving.

        Falls back to the configured name when the server does not answer, so
        the health page never breaks because of an old server build.
        """
        try:
            payload = self._get("/v1/models")
        except LLMError:
            return ModelInfo(name=self.model, source="configured")
        data = payload.get("data") or []
        for entry in data:
            name = entry.get("id")
            if name:
                return ModelInfo(name=name, source="server")
        return ModelInfo(name=self.model, source="configured")

    def props(self) -> dict[str, Any]:
        """The server's ``/props`` document (slot count, default settings, …)."""
        try:
            return self._get("/props")
        except LLMError:
            return {}

    def health(self) -> dict[str, Any]:
        """Reachability of the server. Never raises.

        Returns ``{"status": "ok"|"loading"|"unavailable", "detail": str,
        "model": str|None, "latency_ms": int}``.
        """
        started = time.perf_counter()
        try:
            payload = self._get("/health", allow_status={200, 503})
        except LLMUnavailable as exc:
            return {
                "status": "unavailable",
                "detail": exc.detail or exc.message,
                "model": None,
                "latency_ms": int((time.perf_counter() - started) * 1000),
            }
        except LLMError as exc:
            return {
                "status": "unavailable",
                "detail": exc.detail or exc.message,
                "model": None,
                "latency_ms": int((time.perf_counter() - started) * 1000),
            }

        status = str(payload.get("status") or "ok")
        if status not in {"ok", "loading"}:
            status = "loading" if "load" in status else "unavailable"
        return {
            "status": status,
            "detail": status,
            "model": self.model_info().name,
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }

    # ------------------------------------------------------------------
    # Transport
    # ------------------------------------------------------------------

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        data = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}{path}", data=data, headers=self._headers(), method="POST"
        )
        return self._send(request)

    def _get(self, path: str, allow_status: set[int] | None = None) -> dict[str, Any]:
        request = urllib.request.Request(f"{self.base_url}{path}", headers=self._headers(), method="GET")
        return self._send(request, allow_status=allow_status)

    def _send(self, request: urllib.request.Request, allow_status: set[int] | None = None) -> dict[str, Any]:
        allowed = allow_status or {200}
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                status = response.status
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            status = exc.code
            if status not in allowed:
                raise LLMError(
                    f"The generator returned HTTP {status}.",
                    detail=_decode(raw),
                ) from exc
        except urllib.error.URLError as exc:
            raise LLMUnavailable(
                "The generator server is not reachable.",
                detail=str(getattr(exc, "reason", exc)),
            ) from exc
        except TimeoutError as exc:
            raise LLMUnavailable(
                "The generator did not answer in time.",
                detail=f"timeout after {self.timeout:g}s",
            ) from exc
        except OSError as exc:
            raise LLMUnavailable(
                "The generator server is not reachable.",
                detail=str(exc),
            ) from exc

        if not raw:
            return {}
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LLMError("The generator returned a body that is not JSON.", detail=repr(raw[:200])) from exc
        if not isinstance(payload, dict):
            raise LLMError("The generator returned a JSON value that is not an object.")
        return payload


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _response_format(json_schema: dict[str, Any] | None, grammar: str | None) -> dict[str, Any] | None:
    if json_schema is not None:
        return {
            "type": "json_schema",
            "json_schema": {"name": "response", "strict": True, "schema": json_schema},
        }
    if grammar:
        return {"type": "grammar", "grammar": grammar}
    return None


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8", errors="replace")[:500]
    except Exception:  # pragma: no cover - defensive
        return ""


def _mean_logprob(payload: dict[str, Any]) -> float | None:
    """The mean token log-probability of the generated tokens.

    llama.cpp returns them under ``choices[0].logprobs.content`` as a list of
    ``{"token": ..., "logprob": ...}`` entries.
    """
    choices = payload.get("choices") or []
    if not choices:
        return None
    logprobs = choices[0].get("logprobs") or {}
    entries = logprobs.get("content") or []
    values = [entry.get("logprob") for entry in entries if isinstance(entry, dict)]
    values = [float(value) for value in values if isinstance(value, (int, float))]
    if not values:
        return None
    return round(sum(values) / len(values), 5)


def _parse_chat_completion(payload: dict[str, Any], *, model: str) -> Completion:
    choices = payload.get("choices") or []
    if not choices:
        raise LLMError("The generator returned no choices.", detail=repr(payload)[:300])
    message = choices[0].get("message") or {}
    text = message.get("content")
    if text is None:
        text = choices[0].get("text") or ""
    if not isinstance(text, str):
        text = str(text)

    usage = payload.get("usage") or {}
    return Completion(
        text=text,
        data=_maybe_json(text),
        tokens_in=int(usage.get("prompt_tokens") or 0),
        tokens_out=int(usage.get("completion_tokens") or 0),
        mean_logprob=_mean_logprob(payload),
        latency_ms=0,
        model=str(payload.get("model") or model),
        raw=payload,
    )


def _parse_completion(payload: dict[str, Any], *, model: str) -> Completion:
    text = payload.get("content") or ""
    if not isinstance(text, str):
        text = str(text)
    return Completion(
        text=text,
        data=_maybe_json(text),
        tokens_in=int(payload.get("tokens_evaluated") or 0),
        tokens_out=int(payload.get("tokens_predicted") or 0),
        mean_logprob=_mean_logprob({"choices": [{"logprobs": payload.get("logprobs")}]}),
        latency_ms=0,
        model=str(payload.get("model") or model),
        raw=payload,
    )


def _maybe_json(text: str) -> dict[str, Any] | None:
    """Parse the text as JSON, or return None when it is not a JSON object."""
    stripped = (text or "").strip()
    if not stripped:
        return None
    if not stripped.startswith("{"):
        return None
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None
