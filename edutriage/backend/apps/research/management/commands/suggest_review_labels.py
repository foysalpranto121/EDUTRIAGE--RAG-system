"""Pre-compute suggested labels for a dataset-review campaign (aids for reviewers, never labels).

Three ways to fill ``payload["assistance"]`` beside each item's hashed review snapshot:

    # 1. A served local model answers the prompt directly.
    python manage.py suggest_review_labels --task 6 [--judge] [--limit 20]
    python manage.py suggest_review_labels --task 6 --limit 20 --dry-run --output pilot.jsonl

    # 2. Export the exact prompts (with the learner-corpus search) for an outside model, then
    #    import its answers; the model is recorded by name on every suggestion.
    python manage.py suggest_review_labels --task 6 --export-prompts prompts.jsonl
    python manage.py suggest_review_labels --task 6 --import-suggestions answers.jsonl \\
        --prompts prompts.jsonl --model-name claude-opus-5-5

A question a reviewer has already labelled is never changed, and reruns
resume where the last one stopped. See apps/annotation/assistance.py.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from edutriage_core.generation.client import LlamaClient
from edutriage_core.generation.errors import LLMError

from apps.annotation.assistance import (
    GUIDELINE_NOTE,
    assistance_block,
    corpus_searcher,
    extra_passages,
    item_prompt,
    store,
    suggest,
    validate_suggestion,
)
from apps.annotation.models import Annotation, AnnotationTask


class Command(BaseCommand):
    help = "Store suggested labels and the closest learner-corpus passages for dataset-review items."

    def add_arguments(self, parser):
        parser.add_argument("--task", type=int, required=True, help="Dataset-review task id.")
        parser.add_argument("--limit", type=int, help="Stop after this many questions.")
        parser.add_argument("--top-k", type=int, default=5, help="Learner-corpus passages per question.")
        parser.add_argument("--judge", action="store_true", help="Use the offline judge server (port 8081).")
        parser.add_argument("--overwrite", action="store_true", help="Replace suggestions not yet reviewed.")
        parser.add_argument("--dry-run", action="store_true", help="Write suggestions to --output only.")
        parser.add_argument(
            "--output", type=Path, help="New JSONL file of the suggestions (never overwritten)."
        )
        parser.add_argument(
            "--export-prompts", type=Path, help="New JSONL file of prompts; no model is called."
        )
        parser.add_argument(
            "--import-suggestions", type=Path, help="JSONL of {item_id, suggestion} to store."
        )
        parser.add_argument("--prompts", type=Path, help="The --export-prompts file the suggestions answer.")
        parser.add_argument("--model-name", help="The model that wrote --import-suggestions.")

    def handle(self, *args, **options):
        task = AnnotationTask.objects.filter(pk=options["task"]).first()
        if task is None or task.type != AnnotationTask.TaskType.DATASET_REVIEW:
            raise CommandError(f"Task {options['task']} is not a dataset-review campaign.")
        if options["limit"] is not None and options["limit"] < 1:
            raise CommandError("--limit must be at least 1.")
        if options["import_suggestions"]:
            return self._import(task, options)
        items = self._pending(task, options)
        if options["export_prompts"]:
            return self._export(items, options)
        return self._serve(task, items, options)

    def _pending(self, task, options) -> list:
        annotated = set(Annotation.objects.filter(item__task=task).values_list("item_id", flat=True))
        items = [
            item
            for item in task.items.order_by("display_order", "pk")
            if item.pk not in annotated and ("assistance" not in item.payload or options["overwrite"])
        ]
        self.stdout.write(f"{len(items)} questions without a suggestion ({len(annotated)} already reviewed).")
        return items[: options["limit"]] if options["limit"] else items

    def _export(self, items, options):
        search = corpus_searcher()
        with options["export_prompts"].open("x", encoding="utf-8") as handle:
            for index, item in enumerate(items, start=1):
                messages, passages = item_prompt(item, top_k=options["top_k"], search=search)
                record = item.payload["public_review"]["record"]
                row = {
                    "item_id": item.pk,
                    "slice": record.get("slice"),
                    "split": record.get("split"),
                    "prompt": messages[1]["content"],
                    "learner_passages": passages,
                }
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                if index % 100 == 0:
                    self.stdout.write(f"  {index}/{len(items)} exported")
        self.stdout.write(
            self.style.SUCCESS(f"Exported {len(items)} prompts to {options['export_prompts']}.")
        )

    def _import(self, task, options):
        if not options["prompts"] or not options["model_name"]:
            raise CommandError("--import-suggestions needs --prompts and --model-name.")
        passages = {}
        for line in options["prompts"].read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                passages[row["item_id"]] = row["learner_passages"]
        model = {
            "name": options["model_name"],
            "server": "outside the app",
            "model_path": None,
            "build": None,
        }
        items = task.items.in_bulk()
        counts = Counter()
        for number, line in enumerate(
            options["import_suggestions"].read_text(encoding="utf-8").splitlines(), 1
        ):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                item = items.get(row.get("item_id"))
                if item is None:
                    raise ValueError(f"item {row.get('item_id')} is not in task {task.pk}")
                if row["item_id"] not in passages:
                    raise ValueError(f"item {row['item_id']} is not in the prompts file")
                suggestion = validate_suggestion(row.get("suggestion"))
                shown = list(passages[row["item_id"]])
                # A passage the search missed, e.g. one that answers an S4 candidate.
                corpus_id = item.payload["public_review"]["corpus_version_id"]
                shown += extra_passages(corpus_id, row.get("extra_chunk_ids", []), len(shown) + 1)
            except (ValueError, KeyError, json.JSONDecodeError) as exc:
                counts["errors"] += 1
                self.stderr.write(f"  line {number}: {exc}")
                continue
            block = assistance_block(suggestion, shown, model, latency_ms=None)
            counts["stored" if store(item, block, overwrite=options["overwrite"]) else "skipped"] += 1
        self._disclose(task, counts["stored"])
        self.stdout.write(
            self.style.SUCCESS(
                f"Stored {counts['stored']}; skipped {counts['skipped']} (reviewed or already suggested); "
                f"errors {counts['errors']}."
            )
        )

    def _serve(self, task, items, options):
        if options["dry_run"] and not options["output"]:
            raise CommandError("--dry-run needs --output.")
        url, alias = (
            (settings.EVALUATION_JUDGE_URL, settings.EVALUATION_JUDGE_MODEL)
            if options["judge"]
            else (settings.LLM_SERVER_URL, settings.LLM_MODEL)
        )
        if not url:
            raise CommandError("No server URL is configured for that model.")
        client = LlamaClient(
            base_url=url, model=alias, timeout=settings.LLM_TIMEOUT, api_key=settings.LLM_API_KEY or None
        )
        health = client.health()
        if health.get("status") != "ok":
            raise CommandError(f"The model server at {url} is not ready ({health.get('status')}).")
        props = client.props()
        model = {
            "name": client.model_info().name,
            "server": url,
            "model_path": props.get("model_path"),
            "build": props.get("build_info"),
        }
        self.stdout.write(f"Suggesting for {len(items)} questions with {model['name']} at {url}.")
        output = options["output"].open("x", encoding="utf-8") if options["output"] else None
        counts, decisions = Counter(), Counter()
        search = corpus_searcher()
        started = time.perf_counter()
        try:
            for index, item in enumerate(items, start=1):
                try:
                    assistance = suggest(item, client, model, top_k=options["top_k"], search=search)
                except (LLMError, ValueError) as exc:
                    counts["errors"] += 1
                    self.stderr.write(f"  item {item.pk}: {getattr(exc, 'message', exc)}")
                    continue
                decisions[assistance["suggestion"]["decision"]] += 1
                counts["inconsistent"] += not assistance["consistent"]
                if output is not None:
                    record = item.payload["public_review"]["record"]
                    row = {
                        "item_id": item.pk,
                        "slice": record.get("slice"),
                        "question": record.get("question"),
                    }
                    output.write(json.dumps({**row, "assistance": assistance}, ensure_ascii=False) + "\n")
                if not options["dry_run"]:
                    counts[
                        "stored" if store(item, assistance, overwrite=options["overwrite"]) else "skipped"
                    ] += 1
                if index % 10 == 0 or index == len(items):
                    elapsed = time.perf_counter() - started
                    remaining = (len(items) - index) * elapsed / index
                    pace = f"{elapsed / index:.1f} s each · ~{remaining / 60:.0f} min left"
                    self.stdout.write(f"  {index}/{len(items)} · {pace}")
        finally:
            if output is not None:
                output.close()
        self._disclose(task, counts["stored"])
        self.stdout.write(
            self.style.SUCCESS(
                f"Suggested {sum(decisions.values())} ({dict(decisions)}); stored {counts['stored']}, "
                f"skipped {counts['skipped']}, errors {counts['errors']}, "
                f"inconsistent {counts['inconsistent']}."
            )
        )

    @staticmethod
    def _disclose(task, stored: int) -> None:
        """Tell reviewers, in the campaign's own guidelines, that suggestions are shown."""
        if stored and GUIDELINE_NOTE.strip() not in task.guidelines:
            task.guidelines = task.guidelines.rstrip() + GUIDELINE_NOTE
            task.save(update_fields=["guidelines"])
