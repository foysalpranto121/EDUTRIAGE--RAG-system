"""Order a dataset-review campaign's queue and hold slices from reviewers.

``--first`` lists the strata reviewers should meet first (``S2`` or
``S3:test``), in that order; ``--hold S4`` keeps a slice out of every
reviewer's queue until ``--release S4``.  Neither changes the campaign
protocol or any review; a campaign with a hold cannot complete, so no release
is built from it.  With no option the current queue is printed.
"""

import json

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.annotation.models import AnnotationTask
from apps.annotation.review_queue import queue_summary, update_queue


class Command(BaseCommand):
    help = "Set the order reviewers meet a dataset-review campaign in, and hold or release slices."

    def add_arguments(self, parser):
        parser.add_argument("--task", type=int, required=True)
        parser.add_argument("--first", action="append", metavar="SLICE[:SPLIT]", help="Repeat, in order.")
        parser.add_argument("--hold", action="append", default=[], metavar="SLICE")
        parser.add_argument("--release", action="append", default=[], metavar="SLICE")

    def handle(self, *args, **options):
        task = AnnotationTask.objects.filter(pk=options["task"]).first()
        if task is None:
            raise CommandError(f"No annotation task {options['task']}")
        changing = options["first"] is not None or options["hold"] or options["release"]
        try:
            summary = (
                update_queue(task, first=options["first"], hold=options["hold"], release=options["release"])
                if changing
                else queue_summary(task)
            )
        except ValidationError as exc:
            raise CommandError("; ".join(exc.messages)) from exc
        self.stdout.write(json.dumps(summary, indent=2))
