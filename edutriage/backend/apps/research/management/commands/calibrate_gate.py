"""Certify a gate from a completed, uncensored calibration experiment."""

from django.core.management.base import BaseCommand, CommandError

from apps.research.models import Dataset, Experiment
from apps.research.protocol import certify_gate


class Command(BaseCommand):
    help = "Certify and activate joint-harm CRC using separate conformal-calibration data."

    def add_arguments(self, parser):
        parser.add_argument("--experiment", required=True)
        parser.add_argument(
            "--dataset", required=True, type=int, action="append", help="CRC dataset; repeat to pool slices."
        )
        parser.add_argument("--alpha", type=float, default=0.1)

    def handle(self, *args, **options):
        experiment = Experiment.objects.filter(pk=options["experiment"], status="succeeded").first()
        datasets = list(Dataset.objects.filter(pk__in=options["dataset"]).order_by("pk"))
        if experiment is None or not datasets or len(datasets) != len(set(options["dataset"])):
            raise CommandError("Use a completed experiment containing the calibration dataset")
        try:
            gate = certify_gate(experiment, datasets, alpha=options["alpha"], strict=True)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Certified gate {gate.pk}: lambda={gate.lambda_hat:.17g}, n={gate.n}, "
                f"bound={gate.provenance['corrected_risk_bound']:.6f}"
            )
        )
