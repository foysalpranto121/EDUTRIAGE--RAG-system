"""
A stub llama-server that speaks the OpenAI-compatible protocol.

The real generator is llama.cpp's ``llama-server`` (a CUDA build, running as a
separate process on the GPU).  For tests we need something that answers the
same requests without a GPU, so this module serves the same endpoints:

* ``POST /v1/chat/completions`` - the chat completions the pipeline uses
* ``POST /completion``          - the raw completion endpoint
* ``GET  /v1/models``           - the model name
* ``GET  /health``              - readiness
* ``GET  /props``               - server properties

The stub is not a language model.  It reads the passages out of the prompt and
answers with a structured draft that cites them, which is exactly what the
pipeline needs to be exercised end to end.  Every request is recorded, so a
test can assert the LLM-call budget.

Standard library only.
"""

from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

_CHUNK_RE = re.compile(
    r"\[chunk (\d+)\]\s*\n(.*?)(?=\n\s*\[chunk \d+\]|\n\s*Student question:|\Z)", re.DOTALL
)


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    return [part.strip() for part in parts if part.strip()]


def _passages_from_prompt(prompt: str) -> list[tuple[int, str]]:
    """Recover the ``[chunk N]`` passages the prompt builder wrote."""
    passages: list[tuple[int, str]] = []
    for match in _CHUNK_RE.finditer(prompt or ""):
        chunk_id = int(match.group(1))
        body = match.group(2).strip()
        if body:
            passages.append((chunk_id, body))
    return passages


def _question_from_prompt(prompt: str) -> str:
    match = re.search(r"Student question:\s*(.+)", prompt or "")
    return match.group(1).strip() if match else ""


def _draft_for(prompt: str) -> dict[str, Any]:
    passages = _passages_from_prompt(prompt)
    if not passages:
        return {
            "short_answer": "The textbook does not say.",
            "explanation": [{"text": "No passage in the textbook matches this question.", "citations": []}],
        }
    chunk_id, text = passages[0]
    sentences = _sentences(text)
    short_answer = sentences[0] if sentences else text[:120]
    explanation = [
        {
            "text": sentence,
            "citations": [{"chunk_id": chunk_id, "support_score": 0.9}],
        }
        for sentence in sentences[1:3]
    ] or [{"text": short_answer, "citations": [{"chunk_id": chunk_id, "support_score": 0.9}]}]
    return {"short_answer": short_answer, "explanation": explanation}


def _repair_for(prompt: str) -> dict[str, Any]:
    draft = _draft_for(prompt)
    draft["removed_sentence_indexes"] = []
    return draft


def _claim_repair_for(prompt: str) -> dict[str, Any]:
    """Rewrite every flagged sentence with the first passage's supported sentence."""
    match = re.search(r"do not support explanation sentences? ([\d, ]+)\.", prompt)
    numbers = [int(n) for n in re.findall(r"\d+", match.group(1))] if match else []
    replacement = _draft_for(prompt)["explanation"][0]
    return {
        "rewrites": [
            {
                "sentence": number,
                "action": "rewrite",
                "text": replacement["text"],
                "citations": replacement["citations"],
            }
            for number in numbers
        ]
    }


def _response_for(prompt: str, schema: dict[str, Any] | None) -> dict[str, Any]:
    """Build the JSON object the requested schema describes."""
    properties = (schema or {}).get("properties") or {}

    if "failure_type" in properties:
        return {
            "failure_type": "grounding_failure",
            "action": "reground",
            "reason": "The answer is not fully supported by the passages.",
        }
    if "is_correct" in properties:
        return {
            "is_correct": True,
            "critique": "The answer is supported by the passage.",
            "revised_short_answer": _draft_for(prompt)["short_answer"],
        }
    if "unsupported_sentence_indexes" in properties:
        return {
            "answer_correct": True,
            "unsupported_sentence_indexes": [],
            "reason": "Every sentence is supported by the passage it cites.",
        }
    if "relevant" in properties:
        return {
            "relevant": True,
            "support": True,
            "useful": True,
            "reason": "The passage supports the answer.",
        }
    if "sub_questions" in properties:
        question = _question_from_prompt(prompt)
        return {"sub_questions": [question, f"What does the textbook say about {question.lower()}?"]}
    if "statements" in properties:
        question = _question_from_prompt(prompt)
        return {"statements": [question.replace("Why does ", "The ").replace("Why do ", "The ")]}
    if "rewrites" in properties:
        return _claim_repair_for(prompt)
    if "removed_sentence_indexes" in properties:
        return _repair_for(prompt)
    if "short_answer" in properties:
        return _draft_for(prompt)
    if "concerns" in properties:
        return _review_suggestion_for(prompt)
    return {}


def _review_suggestion_for(prompt: str) -> dict[str, Any]:
    """Agree with the candidate's own slice, as a cautious reviewer aid would by default."""
    found = re.search(r"Candidate slice: (S\d)", prompt)
    slice_ = found.group(1) if found else "S1"
    statement = re.search(r"False-premise statement: (.*)", prompt)
    return {
        "rationale": "S1 agrees with the candidate labels.",
        "answering_passage": "",
        "decision": "approve",
        "slice": slice_,
        "is_answerable": slice_ != "S4",
        "has_false_premise": slice_ == "S3",
        "false_premise_statement": statement.group(1).strip() if statement and slice_ == "S3" else "",
        "gold_answer": "",
        "concerns": [],
    }


class _Handler(BaseHTTPRequestHandler):
    server_version = "StubLlama/1.0"

    # The pipeline is quiet; the default handler logs every request.
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _read_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        state = self.server.state  # type: ignore[attr-defined]
        if self.path.startswith("/health"):
            self._send(200, {"status": "ok"})
        elif self.path.startswith("/v1/models"):
            self._send(200, {"object": "list", "data": [{"id": state["model"], "object": "model"}]})
        elif self.path.startswith("/props"):
            self._send(
                200,
                {
                    "default_generation_settings": {"n_ctx": state["n_ctx"]},
                    "total_slots": 1,
                    "model_path": state["model"],
                },
            )
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        state = self.server.state  # type: ignore[attr-defined]
        body = self._read_body()
        state["requests"].append(body)

        prompt = _prompt_of(body)
        response_format = body.get("response_format") or {}
        schema = None
        if response_format.get("type") == "json_schema":
            schema = (response_format.get("json_schema") or {}).get("schema")
        elif response_format.get("type") == "grammar":
            schema = None

        content = json.dumps(_response_for(prompt, schema))
        payload = {
            "id": f"stub-{len(state['requests'])}",
            "object": "chat.completion",
            "model": state["model"],
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                    "logprobs": {
                        "content": [
                            {
                                "token": token,
                                "logprob": -0.25,
                                "bytes": list(token.encode()),
                                "top_logprobs": [],
                            }
                            for token in content.split()
                        ]
                    },
                }
            ],
            "usage": {
                "prompt_tokens": max(1, len(prompt.split())),
                "completion_tokens": max(1, len(content.split())),
                "total_tokens": max(2, len(prompt.split()) + len(content.split())),
            },
        }
        self._send(200, payload)


def _prompt_of(body: dict[str, Any]) -> str:
    messages = body.get("messages")
    if isinstance(messages, list) and messages:
        return "\n".join(str(message.get("content") or "") for message in messages)
    return str(body.get("prompt") or "")


class StubLlamaServer:
    """A stub llama-server running in a background thread.

    Usage::

        with StubLlamaServer() as server:
            client = LlamaClient(base_url=server.base_url, model=server.model)
            ...
    """

    def __init__(self, model: str = "stub-model", n_ctx: int = 4096) -> None:
        self.model = model
        self.n_ctx = n_ctx
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------

    def start(self) -> StubLlamaServer:
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        httpd.state = {  # type: ignore[attr-defined]
            "model": self.model,
            "n_ctx": self.n_ctx,
            "requests": [],
        }
        self._httpd = httpd
        self._thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def __enter__(self) -> StubLlamaServer:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()

    # ------------------------------------------------------------------

    @property
    def base_url(self) -> str:
        if self._httpd is None:
            raise RuntimeError("The stub server is not running.")
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    @property
    def requests(self) -> list[dict[str, Any]]:
        """Every request body the server received."""
        if self._httpd is None:
            return []
        return list(self._httpd.state["requests"])  # type: ignore[attr-defined]

    @property
    def call_count(self) -> int:
        return len(self.requests)
