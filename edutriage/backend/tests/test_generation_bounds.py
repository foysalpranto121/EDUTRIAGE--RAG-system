"""Bounded generator schemas, a named truncation error, and timed failure steps."""

from __future__ import annotations

import time

import pytest

from edutriage_core.contract.schemas import PipelineInput, PipelineScope, PipelineSystem
from edutriage_core.generation.client import Completion, LLMError
from edutriage_core.generation.schemas import ALL_SCHEMAS
from edutriage_core.pipeline.common import Runtime, generate
from edutriage_core.pipeline.edu import run_edu_pipeline
from edutriage_core.retrieval.documents import Document
from edutriage_core.triage.policy import TriagePolicy


def _unbounded(schema, path="$"):
    """Paths of arrays without maxItems and free-text strings without maxLength."""
    found = []
    if schema.get("type") == "array":
        if "maxItems" not in schema:
            found.append(path)
        found += _unbounded(schema.get("items", {}), path + "[]")
    elif schema.get("type") == "string" and "enum" not in schema and "maxLength" not in schema:
        found.append(path)
    for name, child in (schema.get("properties") or {}).items():
        found += _unbounded(child, f"{path}.{name}")
    return found


@pytest.mark.parametrize("name", sorted(ALL_SCHEMAS))
def test_every_generator_schema_bounds_its_arrays_and_text(name):
    assert _unbounded(ALL_SCHEMAS[name]) == []


def test_draft_schema_keeps_the_proposal_sentence_limit():
    assert ALL_SCHEMAS["draft"]["properties"]["explanation"]["maxItems"] == 4
    assert ALL_SCHEMAS["decomposition"]["properties"]["sub_questions"]["maxItems"] == 2


class TruncatingClient:
    def __init__(self, delay=0.0):
        self.delay = delay

    def chat(self, messages, **kwargs):
        time.sleep(self.delay)
        text = '{"short_answer": "P", "explanation": [{"text": "[chunk 1]", "citations": []}, {"te'
        raw = {"choices": [{"finish_reason": "length", "message": {"content": text}}]}
        return Completion(text, None, 10, kwargs["max_tokens"], None, 1, "fixture", raw=raw)


def test_a_truncated_answer_is_reported_as_cut_off():
    runtime = Runtime(client=TruncatingClient(), policy=TriagePolicy.rule_based())
    with pytest.raises(LLMError, match="cut off at 768 tokens"):
        generate(runtime, [{"role": "user", "content": "q"}], ALL_SCHEMAS["draft"])


class Retriever:
    def rank_documents(self, query, **kwargs):
        return [{"chunk_id": 1, "text": "Plants make sugar.", "lesson_id": 1, "score": 0.9, "bm25": 0.8}]


def test_a_failed_stage_reports_its_own_duration():
    steps = []
    runtime = Runtime(
        client=TruncatingClient(delay=0.05), policy=TriagePolicy.rule_based(), retriever=Retriever()
    )
    pipeline_input = PipelineInput(
        "fixture",
        "What do plants make?",
        PipelineScope(1, 1),
        PipelineSystem("edutriage"),
        documents=[Document(1, "Plants make sugar.", 1, 1, 1)],
    )

    output = run_edu_pipeline(pipeline_input, lambda run_id, step: steps.append(step), runtime=runtime)

    assert output.error["code"] == "llm_error" and "cut off" in output.error["message"]
    assert steps[-1].summary == "The generator returned an unusable answer."
    assert steps[-1].duration_ms >= 50


def test_citations_are_required_and_limited_to_the_shown_passages():
    from edutriage_core.generation.schemas import DRAFT_SCHEMA, with_citable_chunks

    constrained = with_citable_chunks(DRAFT_SCHEMA, [7, 3])
    citations = constrained["properties"]["explanation"]["items"]["properties"]["citations"]
    assert citations["minItems"] == 1
    assert citations["items"]["properties"]["chunk_id"] == {"type": "integer", "enum": [3, 7]}
    assert constrained["properties"]["explanation"]["minItems"] == 1
    assert "minItems" not in DRAFT_SCHEMA["properties"]["explanation"]["items"]["properties"]["citations"]
    assert with_citable_chunks(DRAFT_SCHEMA, []) is DRAFT_SCHEMA


def test_generate_constrains_citations_to_the_prompt_passages():
    from edutriage_core.generation import prompts

    sent = []

    class Client:
        def chat(self, messages, **kwargs):
            sent.append(kwargs["json_schema"])
            data = {"short_answer": "Sugar.", "explanation": []}
            return Completion("{}", data, 1, 1, None, 1, "fixture")

    passages = [{"chunk_id": 12, "text": "Plants make sugar."}, {"chunk_id": 40, "text": "Leaves are green."}]
    messages = prompts.build_draft_messages("What do plants make?", passages)
    assert prompts.passage_ids(messages) == [12, 40]
    generate(Runtime(client=Client(), policy=TriagePolicy.rule_based()), messages, ALL_SCHEMAS["draft"])
    citation = sent[0]["properties"]["explanation"]["items"]["properties"]["citations"]
    assert citation["items"]["properties"]["chunk_id"]["enum"] == [12, 40]
