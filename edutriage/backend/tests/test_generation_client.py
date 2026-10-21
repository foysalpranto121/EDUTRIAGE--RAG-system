"""
The generator client (proposal §5.2).

The tests run against the stub server in ``edutriage_core.testing``, so they
need neither a GPU nor the model weights.
"""

from __future__ import annotations

import json

import pytest
from edutriage_core.generation.client import LlamaClient
from edutriage_core.generation.errors import LLMError, LLMUnavailable
from edutriage_core.generation.schemas import DRAFT_SCHEMA
from edutriage_core.testing.stub_llama_server import StubLlamaServer


@pytest.fixture
def server():
    with StubLlamaServer() as stub:
        yield stub


@pytest.fixture
def client(server):
    return LlamaClient(base_url=server.base_url, model="stub-model", timeout=10)


def test_chat_sends_the_json_schema(client, server):
    completion = client.chat(
        [
            {
                "role": "user",
                "content": "Textbook passages:\n\n[chunk 1]\nPlants use sunlight.\n\nStudent question: Why?",
            }
        ],
        json_schema=DRAFT_SCHEMA,
    )

    assert server.call_count == 1
    body = server.requests[0]
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"] == DRAFT_SCHEMA
    assert body["temperature"] == 0.0
    assert completion.text


def test_chat_parses_the_json_and_counts_tokens(client):
    completion = client.chat(
        [
            {
                "role": "user",
                "content": "[chunk 1]\nPlants use sunlight to make sugar.\n\nStudent question: Why?",
            }
        ],
        json_schema=DRAFT_SCHEMA,
    )

    assert completion.data is not None
    assert "short_answer" in completion.data
    assert completion.tokens_in > 0
    assert completion.tokens_out > 0
    assert completion.mean_logprob is not None
    assert completion.tokens_per_second >= 0


def test_chat_without_a_schema_returns_plain_text(client):
    completion = client.chat([{"role": "user", "content": "Hello"}])
    assert completion.text
    assert completion.data is None or isinstance(completion.data, dict)


def test_health_reports_the_server(client):
    status = client.health()
    assert status["status"] == "ok"
    assert status["latency_ms"] >= 0


def test_model_info_returns_the_served_model(client):
    info = client.model_info()
    assert info.name == "stub-model"
    assert info.source == "server"


def test_an_unreachable_server_raises_llm_unavailable():
    client = LlamaClient(base_url="http://127.0.0.1:1", model="stub-model", timeout=2)
    with pytest.raises(LLMUnavailable):
        client.chat([{"role": "user", "content": "Hello"}])


def test_health_never_raises_for_an_unreachable_server():
    client = LlamaClient(base_url="http://127.0.0.1:1", model="stub-model", timeout=2)
    status = client.health()
    assert status["status"] == "unavailable"
    assert status["model"] is None


def test_a_non_json_body_raises_llm_error(monkeypatch):
    client = LlamaClient(base_url="http://127.0.0.1:1", model="stub-model", timeout=2)

    class _Response:
        status = 200

        def read(self):
            return b"not json"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: _Response())
    with pytest.raises(LLMError):
        client.chat([{"role": "user", "content": "Hello"}])


def test_the_stub_answers_with_the_schema_that_was_asked_for(server):
    """The stub reads the schema, so the pipeline can be driven end to end."""
    from edutriage_core.generation.schemas import PRESUPPOSITION_SCHEMA

    client = LlamaClient(base_url=server.base_url, model="stub-model", timeout=10)
    completion = client.chat(
        [{"role": "user", "content": "Student question: Why does the Moon make its own light?"}],
        json_schema=PRESUPPOSITION_SCHEMA,
    )
    assert completion.data is not None
    assert "statements" in completion.data
    assert json.dumps(completion.data)
