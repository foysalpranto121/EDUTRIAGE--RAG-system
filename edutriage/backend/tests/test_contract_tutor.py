"""The tutor endpoints must return exactly the shapes in frontend/src/api/types.ts.

Every key set below is copied from the TypeScript contract, so a change on
either side that drifts shows up here first.
"""

import pytest

from apps.tutor.models import PipelineRun, Question

pytestmark = pytest.mark.django_db

CONVERSATION_KEYS = {
    "id",
    "textbook",
    "scope_max_chapter",
    "created_at",
    "updated_at",
    "question_count",
    "last_question",
    "last_outcome",
}

PIPELINE_RUN_KEYS = {
    "id",
    "status",
    "system_key",
    "system_name",
    "question_text",
    "queue_position",
    "current_stage",
    "current_action",
    "round",
    "queued_at",
    "started_at",
    "finished_at",
    "elapsed_ms",
    "model_name",
    "corpus_version",
    "cost",
    "response",
    "error",
}

PIPELINE_RESPONSE_KEYS = {
    "id",
    "run_id",
    "outcome",
    "short_answer",
    "explanation",
    "premise",
    "deferral",
    "reliability_score",
    "gate_threshold",
    "released",
    "failure_type",
    "feedback",
    "review",
}

TRACE_STEP_KEYS = {
    "order",
    "stage",
    "action",
    "round",
    "started_at",
    "duration_ms",
    "summary",
    "signals",
    "decision",
    "payload",
}

HISTORY_ITEM_KEYS = {
    "question_id",
    "conversation_id",
    "text",
    "textbook_title",
    "status",
    "outcome",
    "latency_ms",
    "created_at",
}

TEACHER_REVIEW_KEYS = {
    "id",
    "status",
    "reason",
    "question_text",
    "student_name",
    "student_grade",
    "textbook_title",
    "student_note",
    "created_at",
    "resolved_at",
    "response",
    "teacher_answer",
}

INSIGHTS_KEYS = {"totals", "misconceptions", "deferred_topics", "outcomes_by_day"}


def _start_conversation(client, textbook, question="Why does the Moon make its own light?"):
    return client.post(
        "/api/v1/conversations/",
        {"textbook_id": textbook.id, "scope_max_chapter": 1, "question": question},
    )


def test_create_conversation_accepts_scope_max_chapter(client_for, textbook):
    client = client_for("student")

    res = _start_conversation(client, textbook)

    assert res.status_code == 201
    body = res.json()
    assert set(body) == CONVERSATION_KEYS | {"questions"}
    assert body["scope_max_chapter"] == {"number": 1, "title": textbook.chapters.first().title}
    assert body["textbook"] == {"id": textbook.id, "title": textbook.title}


def test_create_conversation_creates_the_question_and_the_run(client_for, textbook):
    client = client_for("student")

    res = _start_conversation(client, textbook)

    assert res.status_code == 201
    assert Question.objects.count() == 1
    run = PipelineRun.objects.get()
    assert run.question.text == "Why does the Moon make its own light?"
    assert res.json()["questions"][0]["id"] == run.question_id


def test_create_conversation_rejects_an_unknown_chapter(client_for, textbook):
    client = client_for("student")

    res = client.post(
        "/api/v1/conversations/",
        {"textbook_id": textbook.id, "scope_max_chapter": 99},
    )

    assert res.status_code == 400
    assert "scope_max_chapter" in res.json()["field_errors"]


def test_conversations_are_a_plain_array(client_for, textbook):
    client = client_for("student")
    _start_conversation(client, textbook)

    res = client.get("/api/v1/conversations/")

    assert res.status_code == 200
    assert isinstance(res.json(), list)
    assert len(res.json()) == 1


def test_ask_question_returns_a_pipeline_run(client_for, textbook):
    client = client_for("student")
    conversation = _start_conversation(client, textbook).json()

    res = client.post(
        f"/api/v1/conversations/{conversation['id']}/questions/",
        {"text": "What causes the phases of the Moon?"},
    )

    assert res.status_code == 202
    body = res.json()
    assert set(body) == PIPELINE_RUN_KEYS
    assert body["status"] in ("queued", "running", "succeeded")
    assert body["question_text"] == "What causes the phases of the Moon?"


def test_run_and_trace_shapes(client_for, textbook):
    client = client_for("student")
    _start_conversation(client, textbook)
    run = PipelineRun.objects.get()

    run_res = client.get(f"/api/v1/runs/{run.id}/")
    assert run_res.status_code == 200
    assert set(run_res.json()) == PIPELINE_RUN_KEYS

    trace_res = client.get(f"/api/v1/runs/{run.id}/trace/")
    assert trace_res.status_code == 200
    trace = trace_res.json()
    assert set(trace) == {"run_id", "steps"}
    assert trace["run_id"] == str(run.id)
    for step in trace["steps"]:
        assert set(step) == TRACE_STEP_KEYS


def test_response_shape(client_for, textbook):
    client = client_for("student")
    _start_conversation(client, textbook)
    run = PipelineRun.objects.get()

    body = client.get(f"/api/v1/runs/{run.id}/").json()
    response = body["response"]

    assert response is not None
    assert set(response) == PIPELINE_RESPONSE_KEYS
    assert set(response["feedback"]) == {"helpful", "flagged"}
    for sentence in response["explanation"]:
        assert set(sentence) == {"text", "citations"}
        for citation in sentence["citations"]:
            assert set(citation) == {"chunk_id", "support_score", "label"}


def test_history_shape(client_for, textbook):
    client = client_for("student")
    _start_conversation(client, textbook)

    res = client.get("/api/v1/history/")

    assert res.status_code == 200
    body = res.json()
    assert set(body) >= {"count", "next", "previous", "results"}
    assert len(body["results"]) == 1
    assert set(body["results"][0]) == HISTORY_ITEM_KEYS


def test_feedback_and_send_to_teacher_shapes(client_for, textbook):
    client = client_for("student")
    _start_conversation(client, textbook)
    run = PipelineRun.objects.get()
    response_id = run.response.id

    feedback = client.post(
        f"/api/v1/responses/{response_id}/feedback/",
        {"helpful": False, "flagged": True, "flag_reason": "wrong"},
    )
    assert feedback.status_code == 200
    assert feedback.json() == {"status": "ok"}

    review = client.post(
        f"/api/v1/responses/{response_id}/send-to-teacher/",
        {"student_note": "I do not understand this."},
    )
    assert review.status_code == 201
    body = review.json()
    assert set(body) == TEACHER_REVIEW_KEYS
    assert body["student_note"] == "I do not understand this."
    assert set(body["response"]) == PIPELINE_RESPONSE_KEYS


def test_reviews_are_a_plain_array(client_for, textbook):
    student = client_for("student")
    _start_conversation(student, textbook)
    run = PipelineRun.objects.get()
    student.post(
        f"/api/v1/responses/{run.response.id}/send-to-teacher/",
        {"student_note": "Please help."},
    )

    teacher = client_for("teacher")
    res = teacher.get("/api/v1/reviews/")

    assert res.status_code == 200
    assert isinstance(res.json(), list)
    assert len(res.json()) == 1
    assert set(res.json()[0]) == TEACHER_REVIEW_KEYS


def test_insights_shape(client_for, textbook):
    student = client_for("student")
    _start_conversation(student, textbook)

    teacher = client_for("teacher")
    res = teacher.get("/api/v1/insights/")

    assert res.status_code == 200
    body = res.json()
    assert set(body) == INSIGHTS_KEYS
    assert set(body["totals"]) == {"questions", "answered", "premise_corrected", "deferred"}
    assert body["totals"]["questions"] == 1
    for item in body["misconceptions"] + body["deferred_topics"]:
        assert set(item) == {"label", "count", "detail"}
    for day in body["outcomes_by_day"]:
        assert set(day) == {"date", "answered", "premise_corrected", "deferred"}
