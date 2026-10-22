"""Model-suggested review labels: stored beside the hashed snapshot, never as labels, and disclosed."""

import io
import json

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from edutriage_core.testing.stub_llama_server import StubLlamaServer

from apps.annotation.assistance import GUIDELINE_NOTE, PROMPT_VERSION, is_consistent, validate_suggestion
from apps.annotation.models import Annotation
from apps.annotation.release_assembly import assemble_release
from apps.annotation.review_service import public_review_snapshot
from tests.factories import AnnotationTaskFactory
from tests.test_release_assembly import campaign, honest_labels  # noqa: F401 - the campaign fixture

pytestmark = pytest.mark.django_db


@pytest.fixture
def stub(settings):
    with StubLlamaServer() as server:
        settings.LLM_SERVER_URL = server.base_url
        settings.LLM_MODEL = "stub-model"
        yield server


def suggest(task, **options):
    output = io.StringIO()
    call_command("suggest_review_labels", task=task.pk, stdout=output, stderr=io.StringIO(), **options)
    return output.getvalue()


def assisted(task):
    return task.items.filter(payload__has_key="assistance").count()


def test_suggestions_sit_beside_the_hashed_snapshot(campaign, stub):  # noqa: F811
    task = campaign["task"]

    suggest(task)

    for item in task.items.all():
        assistance = item.payload["assistance"]
        assert assistance["kind"] == "model_suggestion_not_a_label"
        assert assistance["prompt_version"] == PROMPT_VERSION
        assert assistance["model"]["name"] == "stub-model"
        assert assistance["suggestion"]["slice"] == item.payload["public_review"]["record"]["slice"]
        assert assistance["consistent"] is True
        assert isinstance(assistance["learner_passages"], list)
        public_review_snapshot(item)  # the checksummed review source is untouched
    assert not Annotation.objects.filter(item__task=task).exists()
    task.refresh_from_db()
    assert GUIDELINE_NOTE.strip() in task.guidelines


def test_a_reviewed_question_is_never_changed(campaign, stub):  # noqa: F811
    task = campaign["task"]
    reviewed = task.items.order_by("pk").first()
    reviewer = task.assignments.first().annotator
    Annotation.objects.create(item=reviewed, annotator=reviewer, labels=honest_labels(reviewed))

    suggest(task)

    reviewed.refresh_from_db()
    assert "assistance" not in reviewed.payload
    assert assisted(task) == task.items.count() - 1


def test_a_rerun_resumes_and_overwrite_replaces(campaign, stub):  # noqa: F811
    task = campaign["task"]
    suggest(task, limit=2)
    assert assisted(task) == 2

    suggest(task)
    assert assisted(task) == task.items.count()
    calls = len(stub.requests)

    suggest(task)
    assert len(stub.requests) == calls  # nothing left to suggest

    suggest(task, overwrite=True)
    assert len(stub.requests) == calls + task.items.count()


def test_a_dry_run_only_writes_its_file(campaign, stub, tmp_path):  # noqa: F811
    task = campaign["task"]
    target = tmp_path / "pilot.jsonl"

    suggest(task, dry_run=True, output=target, limit=3)

    rows = [json.loads(line) for line in target.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 3
    assert rows[0]["assistance"]["suggestion"]["decision"] == "approve"
    assert assisted(task) == 0
    with pytest.raises(CommandError, match="--dry-run needs --output"):
        suggest(task, dry_run=True)


def test_an_unreachable_model_server_is_refused(campaign, settings):  # noqa: F811
    settings.LLM_SERVER_URL = "http://127.0.0.1:9"

    with pytest.raises(CommandError, match="not ready"):
        suggest(campaign["task"])


def test_only_review_campaigns_take_suggestions(stub):
    with pytest.raises(CommandError, match="not a dataset-review campaign"):
        suggest(AnnotationTaskFactory())


def good_suggestion(**changes):
    suggestion = {
        "rationale": "S1 states the fact; no learner passage answers it.",
        "answering_passage": "",
        "decision": "approve",
        "slice": "S4",
        "is_answerable": False,
        "has_false_premise": False,
        "false_premise_statement": "",
        "gold_answer": "",
        "concerns": [],
    }
    return {**suggestion, **changes}


def test_exported_prompts_need_no_model_and_change_nothing(campaign, tmp_path):  # noqa: F811
    task = campaign["task"]
    target = tmp_path / "prompts.jsonl"

    suggest(task, export_prompts=target)

    rows = [json.loads(line) for line in target.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == task.items.count()
    assert all(
        "Candidate slice:" in row["prompt"] and isinstance(row["learner_passages"], list) for row in rows
    )
    assert assisted(task) == 0


def test_imported_suggestions_are_validated_and_name_their_model(campaign, tmp_path):  # noqa: F811
    task = campaign["task"]
    prompts = tmp_path / "prompts.jsonl"
    suggest(task, export_prompts=prompts)
    first, second, third = list(task.items.order_by("pk"))[:3]
    reviewer = task.assignments.first().annotator
    Annotation.objects.create(item=third, annotator=reviewer, labels=honest_labels(third))
    answers = tmp_path / "answers.jsonl"
    answers.write_text(
        "\n".join(
            json.dumps(row)
            for row in [
                {"item_id": first.pk, "suggestion": good_suggestion()},
                {"item_id": second.pk, "suggestion": good_suggestion(slice="S9")},
                {"item_id": third.pk, "suggestion": good_suggestion()},
                {"item_id": 999999, "suggestion": good_suggestion()},
            ]
        ),
        encoding="utf-8",
    )

    output = suggest(task, import_suggestions=answers, prompts=prompts, model_name="claude-opus-5-5")

    assert "Stored 1; skipped 1" in output and "errors 2" in output
    first.refresh_from_db()
    assistance = first.payload["assistance"]
    assert assistance["model"]["name"] == "claude-opus-5-5"
    assert assistance["suggestion"]["slice"] == "S4"
    assert assistance["learner_passages"] == next(
        json.loads(line)["learner_passages"]
        for line in prompts.read_text(encoding="utf-8").splitlines()
        if json.loads(line)["item_id"] == first.pk
    )
    public_review_snapshot(first)
    assert assisted(task) == 1


def test_an_import_can_add_learner_passages_but_never_held_out_text(campaign, tmp_path):  # noqa: F811
    from apps.curriculum.models import Chunk, CorpusVersion

    task = campaign["task"]
    prompts = tmp_path / "prompts.jsonl"
    suggest(task, export_prompts=prompts)
    first, second = list(task.items.order_by("pk"))[:2]
    corpus = CorpusVersion.objects.get(pk=first.payload["public_review"]["corpus_version_id"])
    in_corpus = Chunk.objects.filter(lesson__chapter__textbook__in=corpus.textbooks.all())
    learner = in_corpus.exclude(lesson__in=corpus.held_out_lessons.all()).first()
    held_out = in_corpus.filter(lesson__in=corpus.held_out_lessons.all()).first()
    assert learner is not None and held_out is not None
    answers = tmp_path / "answers.jsonl"
    rows = [
        {"item_id": first.pk, "suggestion": good_suggestion(), "extra_chunk_ids": [learner.pk]},
        {"item_id": second.pk, "suggestion": good_suggestion(), "extra_chunk_ids": [held_out.pk]},
    ]
    answers.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")

    output = suggest(task, import_suggestions=answers, prompts=prompts, model_name="claude-opus-5-5")

    assert "Stored 1" in output and "errors 1" in output
    first.refresh_from_db()
    shown = first.payload["assistance"]["learner_passages"]
    assert shown[-1]["chunk_id"] == learner.pk
    assert shown[-1]["ref"] == f"L{len(shown)}"
    second.refresh_from_db()
    assert "assistance" not in second.payload


def test_an_import_needs_its_prompts_and_model_name(campaign, tmp_path):  # noqa: F811
    answers = tmp_path / "answers.jsonl"
    answers.write_text("", encoding="utf-8")

    with pytest.raises(CommandError, match="needs --prompts and --model-name"):
        suggest(campaign["task"], import_suggestions=answers)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"decision": "maybe"}, "decision must be one of"),
        ({"is_answerable": "no"}, "is_answerable must be true or false"),
        ({"rationale": " "}, "needs a rationale"),
        ({"rationale": "x" * 501}, "rationale must be text"),
        ({"concerns": ["a", "b", "c", "d"]}, "concerns must be at most 3"),
    ],
)
def test_a_malformed_suggestion_is_refused(changes, message):
    with pytest.raises(ValueError, match=message):
        validate_suggestion(good_suggestion(**changes))


@pytest.mark.parametrize(
    ("suggestion", "consistent"),
    [
        ({"decision": "reject"}, True),
        ({"decision": "approve", "slice": "S1", "is_answerable": True, "has_false_premise": False}, True),
        ({"decision": "approve", "slice": "S4", "is_answerable": True, "has_false_premise": False}, False),
        (
            {"decision": "approve", "slice": "S3", "has_false_premise": True, "false_premise_statement": ""},
            False,
        ),
        (
            {"decision": "approve", "slice": "S3", "has_false_premise": True, "false_premise_statement": "x"},
            True,
        ),
        ({"decision": ""}, False),
    ],
)
def test_consistency_follows_the_review_form_rules(suggestion, consistent):
    assert is_consistent(suggestion) is consistent


def test_the_release_discloses_suggestions_and_agreement(campaign, stub):  # noqa: F811
    task = campaign["task"]
    suggest(task)

    campaign["review_all"]()
    records, manifest = assemble_release(task, campaign["linked"], campaign["bundle"])

    summary = manifest["model_assistance"]
    assert summary["items_with_suggestion"] == summary["items"] == task.items.count()
    assert summary["human_reviews_of_assisted_items"] == 2 * task.items.count()
    assert summary["human_reviews_matching_suggestion"] == summary["human_reviews_of_assisted_items"]
    assert any("model-suggested labels" in note for note in manifest["notes"])
    reviewed = [
        row for row in records if row["metadata"]["review_basis"] == "human_reviewed_and_adjudicated_v1"
    ]
    assert reviewed and all(row["metadata"]["reviewers_saw_model_suggestion"] for row in reviewed)


def test_a_release_without_suggestions_says_nothing_about_them(campaign):  # noqa: F811
    campaign["review_all"]()

    records, manifest = assemble_release(campaign["task"], campaign["linked"], campaign["bundle"])

    assert manifest["model_assistance"]["items_with_suggestion"] == 0
    assert not any("model-suggested" in note for note in manifest["notes"])
    assert not any(row["metadata"].get("reviewers_saw_model_suggestion") for row in records)
