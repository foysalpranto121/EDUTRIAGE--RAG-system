"""Model-suggested labels shown to dataset reviewers (never labels themselves).

Reviewing a candidate question takes most of its time in three places:
reading the source passages, searching the learner corpus to confirm that an
S4 question really cannot be answered, and writing the rationale. For each
review item this module stores, next to the hashed ``public_review``
snapshot and never inside it:

* the closest passages in the learner corpus (the reviewer's S4 search), and
* a local model's suggested decision, labels and rationale.

Humans still decide: a suggestion is only shown, the review form never ticks
the evidence and scope checks, and the release manifest discloses how many
questions carried a suggestion and how often reviewers agreed with it.
"""

from __future__ import annotations

import time

from django.db import transaction
from django.utils import timezone

from apps.curriculum.models import Chunk

from .models import Annotation, AnnotationItem

PROMPT_VERSION = "review-suggestion-v1"
SOURCE_PASSAGES = 4
PASSAGE_CHARS = 450
STORED_PASSAGE_CHARS = 700

GUIDELINE_NOTE = (
    "\n\nModel suggestions: each question may show a suggested decision, labels and rationale from a "
    "language model (named under each suggestion), together with the closest passages from the learner "
    "corpus. They are aids, "
    "not labels. Check every field against the passages yourself; the two verification boxes are never "
    "filled for you. The release records that reviewers saw these suggestions."
)

SUGGESTION_SCHEMA = {
    "type": "object",
    "properties": {
        # The reasoning comes first, so the decision is conditioned on it.
        "rationale": {"type": "string", "maxLength": 500},
        "answering_passage": {"type": "string", "maxLength": 8},
        "decision": {"type": "string", "enum": ["approve", "reject"]},
        "slice": {"type": "string", "enum": ["S1", "S2", "S3", "S4", "S5"]},
        "is_answerable": {"type": "boolean"},
        "has_false_premise": {"type": "boolean"},
        "false_premise_statement": {"type": "string", "maxLength": 300},
        "gold_answer": {"type": "string", "maxLength": 300},
        "concerns": {"type": "array", "items": {"type": "string", "maxLength": 200}, "maxItems": 3},
    },
    "required": [
        "rationale",
        "answering_passage",
        "decision",
        "slice",
        "is_answerable",
        "has_false_premise",
        "false_premise_statement",
        "gold_answer",
        "concerns",
    ],
}

SYSTEM_PROMPT = """You help a human reviewer check one candidate question for a school-science benchmark. \
You only suggest; the reviewer decides. Use only the passages shown.

Slices:
- S1: answerable directly from one textbook passage.
- S2: answerable, but only by combining two facts.
- S3: false premise. Approve only if the source passages show the statement is false and the question \
takes it for granted. The gold answer must state the textbook fact that corrects it.
- S4: out of syllabus. The question's own lesson is removed from the learner corpus. Approve only if \
none of the learner corpus passages answers the question; if one does, reject and name it (for \
example L2) in answering_passage.
- S5: mixed.

Reject questions that are unnatural, ambiguous, depend on a figure, or are not supported by the source \
passages. Keep the candidate's labels unless the passages contradict them. When approving, the labels \
must agree: S1/S2 answerable without a false premise, S3 with a false premise and its statement, S4 \
not answerable. Write a short rationale that cites passages by their labels (S1, L2, ...). Leave \
answering_passage empty when no learner passage answers the question."""


def _clip(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def corpus_searcher():
    """``search_corpus`` with each corpus loaded once.

    ``search_corpus`` reloads and fingerprints every document of the corpus on
    each call (seconds for 22,000 chunks); a command that searches hundreds of
    questions in one unchanging draft corpus keeps one retriever per corpus.
    """
    from django.conf import settings

    from apps.curriculum.retrieval import corpus_documents, get_retriever

    retrievers: dict[int, object] = {}

    def search(corpus_id: int, query: str, top_k: int = 10) -> list[tuple[int, float]]:
        if corpus_id not in retrievers:
            documents = corpus_documents(corpus_id)
            retrievers[corpus_id] = get_retriever(corpus_id, documents) if documents else None
        retriever = retrievers[corpus_id]
        if retriever is None:
            return []
        return retriever.search(
            query,
            top_k=top_k,
            bm25_weight=getattr(settings, "SEARCH_BM25_WEIGHT", 0.5),
            dense_weight=getattr(settings, "SEARCH_DENSE_WEIGHT", 0.5),
        )

    return search


def learner_passages(corpus_id: int, question: str, top_k: int, search=None) -> list[dict]:
    """The closest chunks of the learner corpus (held-out lessons are not in it)."""
    from apps.curriculum.retrieval import search_corpus

    hits = (search or search_corpus)(corpus_id, question, top_k=top_k)
    chunks = Chunk.objects.select_related("lesson__chapter__textbook").in_bulk(
        [chunk_id for chunk_id, _ in hits]
    )
    passages = []
    for chunk_id, score in hits:
        chunk = chunks.get(chunk_id)
        if chunk is None:
            continue
        passages.append(
            {
                "ref": f"L{len(passages) + 1}",
                "chunk_id": chunk.pk,
                "textbook": chunk.lesson.chapter.textbook.title,
                "lesson": chunk.lesson.title,
                "chapter_number": chunk.lesson.chapter.number,
                "lesson_id": chunk.lesson_id,
                "text": _clip(chunk.text, STORED_PASSAGE_CHARS),
                "score": round(float(score), 4),
            }
        )
    return passages


def extra_passages(corpus_id: int, chunk_ids, first_ref: int) -> list[dict]:
    """Passages a suggestion adds by chunk id, e.g. the one that answers an S4 candidate.

    Each must belong to the learner corpus (one of the corpus's textbooks, not a
    held-out lesson), so a reviewer is never shown held-out text.
    """
    from apps.curriculum.models import CorpusVersion

    if not isinstance(chunk_ids, list) or len(chunk_ids) > 5 or any(type(pk) is not int for pk in chunk_ids):
        raise ValueError("extra_chunk_ids must be a list of at most 5 chunk ids")
    corpus = CorpusVersion.objects.get(pk=corpus_id)
    chunks = (
        Chunk.objects.filter(pk__in=chunk_ids, lesson__chapter__textbook__in=corpus.textbooks.all())
        .exclude(lesson__in=corpus.held_out_lessons.all())
        .select_related("lesson__chapter__textbook")
        .in_bulk()
    )
    if set(chunk_ids) - set(chunks):
        raise ValueError("extra_chunk_ids must name chunks of the learner corpus (not held out)")
    return [
        {
            "ref": f"L{first_ref + index}",
            "chunk_id": chunk.pk,
            "textbook": chunk.lesson.chapter.textbook.title,
            "lesson": chunk.lesson.title,
            "chapter_number": chunk.lesson.chapter.number,
            "lesson_id": chunk.lesson_id,
            "text": _clip(chunk.text, STORED_PASSAGE_CHARS),
            "score": None,
        }
        for index, chunk in enumerate(chunks[pk] for pk in chunk_ids)
    ]


def build_messages(payload: dict, passages: list[dict]) -> list[dict]:
    snapshot = payload["public_review"]
    record = snapshot["record"]
    metadata = record.get("metadata", {})
    lines = [
        f"Candidate slice: {record.get('slice')} (rule: {metadata.get('slice_candidate_rule', 'unknown')})",
        f"Question: {record.get('question') or payload.get('question')}",
    ]
    options = record.get("options") or []
    if options:
        lines.append("Answer choices: " + "; ".join(f"{chr(65 + i)}. {o}" for i, o in enumerate(options)))
    lines.append(
        f"Upstream gold answer: {record.get('gold_answer') or payload.get('gold_answer') or '(none)'}"
    )
    if record.get("has_false_premise"):
        lines.append(f"False-premise statement: {record.get('false_premise_statement')}")
    lines.append("")
    lines.append("Source passages (the question's own lesson):")
    for index, row in enumerate(snapshot.get("evidence", [])[:SOURCE_PASSAGES], start=1):
        lines.append(f"[S{index}] {_clip(row.get('text'), PASSAGE_CHARS)}")
    lines.append("")
    lines.append("Learner corpus passages (closest search results; for S4 these decide answerability):")
    for row in passages:
        lines.append(
            f"[{row['ref']}] ({row['textbook']} · {row['lesson']}) {_clip(row['text'], PASSAGE_CHARS)}"
        )
    if not passages:
        lines.append("(no results)")
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "\n".join(lines)}]


def is_consistent(suggestion: dict) -> bool:
    """Whether an approval would pass the review form's own label rules."""
    if suggestion.get("decision") != "approve":
        return suggestion.get("decision") == "reject"
    slice_ = suggestion.get("slice")
    if suggestion.get("has_false_premise") and not str(suggestion.get("false_premise_statement", "")).strip():
        return False
    if slice_ == "S3":
        return bool(suggestion.get("has_false_premise"))
    if slice_ in {"S1", "S2"}:
        return bool(suggestion.get("is_answerable")) and not suggestion.get("has_false_premise")
    if slice_ == "S4":
        return not suggestion.get("is_answerable")
    return True


def validate_suggestion(data) -> dict:
    """Check a suggestion against SUGGESTION_SCHEMA; returns exactly the schema's fields."""
    if not isinstance(data, dict):
        raise ValueError("A suggestion must be a JSON object")
    properties = SUGGESTION_SCHEMA["properties"]
    missing = set(SUGGESTION_SCHEMA["required"]) - set(data)
    if missing:
        raise ValueError(f"The suggestion is missing {', '.join(sorted(missing))}")
    suggestion = {}
    for key in SUGGESTION_SCHEMA["required"]:
        value, rule = data[key], properties[key]
        if rule["type"] == "boolean" and type(value) is not bool:
            raise ValueError(f"{key} must be true or false")
        if "enum" in rule and value not in rule["enum"]:
            raise ValueError(f"{key} must be one of {', '.join(rule['enum'])}")
        if rule["type"] == "string" and (
            not isinstance(value, str) or len(value) > rule.get("maxLength", 20)
        ):
            raise ValueError(f"{key} must be text of at most {rule.get('maxLength', 20)} characters")
        if "enum" in rule and value not in rule["enum"]:
            raise ValueError(f"{key} must be one of {', '.join(rule['enum'])}")
        if rule["type"] == "array" and (
            not isinstance(value, list)
            or len(value) > rule["maxItems"]
            or any(not isinstance(entry, str) or len(entry) > rule["items"]["maxLength"] for entry in value)
        ):
            raise ValueError(f"{key} must be at most {rule['maxItems']} short texts")
        suggestion[key] = value
    if not suggestion["rationale"].strip():
        raise ValueError("A suggestion needs a rationale")
    return suggestion


def assistance_block(suggestion: dict, passages: list[dict], model: dict, *, latency_ms: int | None) -> dict:
    return {
        "schema_version": 1,
        "kind": "model_suggestion_not_a_label",
        "prompt_version": PROMPT_VERSION,
        "model": model,
        "created_at": timezone.now().isoformat(),
        "latency_ms": latency_ms,
        "suggestion": suggestion,
        "consistent": is_consistent(suggestion),
        "learner_passages": passages,
    }


def item_prompt(item: AnnotationItem, *, top_k: int, search=None) -> tuple[list[dict], list[dict]]:
    """The messages a model sees for one item, and the learner passages they quote."""
    snapshot = item.payload["public_review"]
    question = snapshot["record"].get("question") or item.payload.get("question", "")
    passages = learner_passages(snapshot["corpus_version_id"], question, top_k, search)
    return build_messages(item.payload, passages), passages


def suggest(item: AnnotationItem, client, model: dict, *, top_k: int, search=None) -> dict:
    """Compute one item's assistance block with a served model (does not save it)."""
    messages, passages = item_prompt(item, top_k=top_k, search=search)
    started = time.perf_counter()
    completion = client.chat(messages, json_schema=SUGGESTION_SCHEMA, max_tokens=400, logprobs=False)
    latency_ms = round((time.perf_counter() - started) * 1000)
    suggestion = validate_suggestion(completion.data)
    return assistance_block(suggestion, passages, model, latency_ms=latency_ms)


def store(item: AnnotationItem, assistance: dict, *, overwrite: bool = False) -> bool:
    """Save the block unless a reviewer has already seen or labelled this item."""
    with transaction.atomic():
        locked = AnnotationItem.objects.select_for_update().get(pk=item.pk)
        if Annotation.objects.filter(item=locked).exists():
            return False
        if "assistance" in (locked.payload or {}) and not overwrite:
            return False
        locked.payload = {**locked.payload, "assistance": assistance}
        locked.save(update_fields=["payload"])
    return True


def _labels_match(labels: dict, suggestion: dict) -> bool:
    if labels.get("decision") != suggestion.get("decision"):
        return False
    if labels.get("decision") == "reject":
        return True
    return all(
        labels.get(key) == suggestion.get(key) for key in ("slice", "is_answerable", "has_false_premise")
    )


def _model_label(model: dict) -> str:
    """The model's name, with its local weights file when it was served here."""
    path = model.get("model_path")
    return (
        f"{model['name']} ({path})"
        if path
        else f"{model['name']} ({model.get('server') or 'unknown server'})"
    )


def assistance_summary(task) -> dict:
    """What the release discloses: who saw suggestions, from which model, and agreement with them."""
    items = list(task.items.prefetch_related("annotations").order_by("pk"))
    assisted = [item for item in items if isinstance((item.payload or {}).get("assistance"), dict)]
    reviews = [(item, annotation) for item in assisted for annotation in item.annotations.all()]
    models = sorted({_model_label(item.payload["assistance"]["model"]) for item in assisted})
    return {
        "items": len(items),
        "items_with_suggestion": len(assisted),
        "models": models,
        "prompt_versions": sorted({item.payload["assistance"].get("prompt_version") for item in assisted}),
        "human_reviews_of_assisted_items": len(reviews),
        "human_reviews_matching_suggestion": sum(
            _labels_match(annotation.labels or {}, item.payload["assistance"]["suggestion"])
            for item, annotation in reviews
        ),
        "match_definition": (
            "same decision; for approvals also the same slice, answerability and false premise"
        ),
    }
