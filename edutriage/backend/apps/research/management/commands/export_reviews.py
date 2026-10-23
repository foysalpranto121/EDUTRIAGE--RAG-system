"""Write one reviewer's reviews of a task to a workbook, on the reviewer's own laptop.

The same file as the workspace's "Download my reviews" button.  The reviewer
sends it to the researcher, who adds it to the main database with
``import_reviews`` (or the task page's "Import reviewer file").  Export again
at any time: the file always holds every review so far, and importing it twice
adds nothing twice.
"""

from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.annotation.models import AnnotationTask
from apps.annotation.review_transfer import export_review_file, review_file_name
from apps.annotation.review_workbook import reviewer_workbook


class Command(BaseCommand):
    help = "Export one reviewer's reviews of a task to a file for import_reviews on the main laptop."

    def add_arguments(self, parser):
        parser.add_argument("--task", type=int, required=True)
        parser.add_argument("--annotator", required=True, metavar="EMAIL")
        parser.add_argument(
            "--output", help="Default: data/review-exports/EduTriage-task<N>-reviews-<name>-<time>.xlsx"
        )

    def handle(self, *args, **options):
        task = AnnotationTask.objects.filter(pk=options["task"]).first()
        if task is None:
            raise CommandError(f"No annotation task {options['task']}")
        annotator = get_user_model().objects.filter(email__iexact=options["annotator"]).first()
        if annotator is None:
            raise CommandError(f"No account for {options['annotator']}")
        header, rows = export_review_file(task, annotator)
        if options["output"]:
            path = Path(options["output"])
        else:
            path = Path(settings.DATA_DIR) / "review-exports" / review_file_name(task, annotator)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(reviewer_workbook(task, header, rows))
        self.stdout.write(f"Wrote {len(rows)} reviews by {annotator.email} for task {task.pk} to {path}")
