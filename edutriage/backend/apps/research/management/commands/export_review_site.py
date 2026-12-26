"""Write the questions of review tasks as the content files of the online review site.

Reads the database and changes nothing in it.  The files hold upstream answers,
so they go to the git-ignored data folder and then to the site's private store
(``review-site/README.md``), never to its public folder.
"""

import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.annotation.models import AnnotationTask
from apps.annotation.review_queue import without_held
from apps.annotation.review_service import public_review_snapshot
from apps.annotation.review_transfer import _campaign_sha256, item_fingerprint
from apps.curriculum.models import Chunk, CorpusVersion


def _dataset_item(item) -> dict:
    snapshot = public_review_snapshot(item)
    record = snapshot["record"]
    return {
        "fingerprint": item_fingerprint(item),
        "slice": record["slice"],
        "question": record["question"],
        "options": record.get("options") or [],
        "gold_answer": record.get("gold_answer") or "",
        "gold_option": record.get("gold_option") or "",
        "false_premise_statement": record.get("false_premise_statement") or "",
        "scope_max_chapter_id": snapshot["original_scope"]["id"],
        "evidence": [row["text"] for row in snapshot["evidence"]],
    }


def _choice_item(item) -> dict:
    return {"fingerprint": item_fingerprint(item), "question": item.payload["question"]}


class Command(BaseCommand):
    help = "Export review tasks for the online review site (reads the database only)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--task",
            action="append",
            required=True,
            metavar="ID=TITLE",
            help="A task and the short name reviewers see, e.g. 9=Main questions.  Repeat for more tasks.",
        )
        parser.add_argument("--output-dir", required=True, help="New directory; never overwritten.")

    def handle(self, *args, **options):
        output = Path(options["output_dir"])
        if output.exists():
            raise CommandError("The output directory exists; exports are never overwritten")
        tasks, items_by_task, corpora = [], {}, set()
        for entry in options["task"]:
            number, _, title = entry.partition("=")
            task = AnnotationTask.objects.filter(pk=number).first() if number.isdigit() else None
            if task is None or not title.strip():
                raise CommandError(f"Use --task ID=TITLE with an existing task, not {entry!r}")
            review = task.type == AnnotationTask.TaskType.DATASET_REVIEW
            labels = (task.label_schema or {}).get("labels") or []
            if not review and not labels:
                raise CommandError(f"Task {task.pk} is neither a dataset review nor a choice task")
            queue = without_held(task.items.select_related("task"), task).order_by("display_order", "id")
            try:
                items = {item.pk: (_dataset_item if review else _choice_item)(item) for item in queue}
            except ValidationError as exc:
                raise CommandError(f"Task {task.pk}: {'; '.join(exc.messages)}") from exc
            if review:
                corpora.add(task.label_schema["review_protocol"]["corpus_version_id"])
            tasks.append(
                {
                    "id": task.pk,
                    "title": title.strip(),
                    "kind": "review" if review else "choice",
                    "labels": labels,
                    "campaign_sha256": _campaign_sha256(task),
                    "items": list(items),
                }
            )
            items_by_task[task.pk] = items
        if len(corpora) > 1:
            raise CommandError("The dataset reviews use different corpora; the site searches one textbook")
        passages = []
        if corpora:
            corpus = CorpusVersion.objects.get(pk=corpora.pop())
            chunks = (
                Chunk.objects.filter(lesson__chapter__textbook__in=corpus.textbooks.all())
                .exclude(lesson__in=corpus.held_out_lessons.all())
                .order_by("pk")
                .values_list("lesson__chapter__textbook__source", "lesson__title", "text")
            )
            passages = [{"book": book, "lesson": lesson, "text": text} for book, lesson, text in chunks]
        output.mkdir(parents=True)
        files = {"tasks": {"exported_at": timezone.now().isoformat(), "tasks": tasks}, "corpus": passages}
        files |= {f"items-{pk}": items for pk, items in items_by_task.items()}
        for name, content in files.items():
            (output / f"{name}.json").write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        counts = {task["title"]: len(task["items"]) for task in tasks}
        self.stdout.write(json.dumps({"questions": counts, "textbook_passages": len(passages)}, indent=2))
