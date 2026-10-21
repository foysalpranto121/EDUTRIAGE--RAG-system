"""Explicit setup only: inference never downloads NLP resources."""

import importlib.metadata
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from edutriage_core.artifacts import directory_identity


class Command(BaseCommand):
    help = "Prepare local Punkt and the installed official spaCy English pipeline; no model inference."

    def add_arguments(self, parser):
        parser.add_argument(
            "--download", action="store_true", help="Explicitly fetch official NLTK punkt_tab."
        )

    def handle(self, *args, **options):
        punkt = Path(settings.EVALUATION_SENTENCE_TOKENIZER_PATH)
        scope = Path(settings.SCOPE_NLP_MODEL_PATH)
        manifest_path = Path(settings.DATA_DIR) / "evaluation" / "language-resources.json"
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            for name, path in {"punkt": punkt, "scope_nlp": scope}.items():
                if directory_identity(path).get("sha256") != manifest[name]["sha256"]:
                    raise CommandError(f"Prepared {name} changed; existing resources were preserved")
            self.stdout.write(json.dumps(manifest, indent=2))
            return
        try:
            import nltk

            if not (punkt / "tokenizers" / "punkt_tab" / "english").is_dir():
                if not options["download"]:
                    raise CommandError("Missing local Punkt; use --download for explicit setup")
                if not nltk.download("punkt_tab", download_dir=str(punkt), raise_on_error=True):
                    raise CommandError("Official NLTK punkt_tab download failed")
            from nltk.tokenize.punkt import PunktTokenizer

            previous_paths = list(nltk.data.path)
            try:
                nltk.data.path.insert(0, str(punkt.resolve()))
                if len(PunktTokenizer("english").tokenize("Dr. Smith teaches. This is science.")) != 2:
                    raise CommandError("Local Punkt sentence segmentation smoke check failed")
            finally:
                nltk.data.path[:] = previous_paths
            if not scope.exists():
                import en_core_web_sm

                pipeline = en_core_web_sm.load()
                pipeline.to_disk(scope)
            elif not (scope / "config.cfg").is_file():
                raise CommandError("Scope model directory already exists but is incomplete; preserved")
            manifest = {
                "schema_version": 1,
                "packages": {
                    name: importlib.metadata.version(name) for name in ("nltk", "spacy", "en-core-web-sm")
                },
                "punkt": directory_identity(punkt),
                "scope_nlp": directory_identity(scope),
                "source": {
                    "punkt": "https://github.com/nltk/nltk_data/tree/gh-pages/packages/tokenizers",
                    "scope": "https://github.com/explosion/spacy-models/releases/tag/en_core_web_sm-3.8.0",
                },
                "execution_status": "setup_and_tokenization_smoke_only_not_benchmark_evidence",
            }
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            with manifest_path.open("x", encoding="utf-8") as handle:
                json.dump(manifest, handle, indent=2, sort_keys=True)
        except (ImportError, OSError, ValueError, LookupError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(manifest, indent=2))
