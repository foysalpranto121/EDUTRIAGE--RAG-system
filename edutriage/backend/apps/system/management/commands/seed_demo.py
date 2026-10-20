from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import User
from apps.curriculum import demo_data
from apps.curriculum.models import (
    Chapter,
    Chunk,
    CorpusVersion,
    GlossaryTerm,
    Lesson,
    Subject,
    SuggestedQuestion,
    Textbook,
)
from apps.curriculum.services import pick_held_out_lessons

DEMO_PASSWORD = "demo1234"
DEMO_USERS = [
    ("student@edutriage.dev", "Demo Student", User.Role.STUDENT, 7),
    ("teacher@edutriage.dev", "Demo Teacher", User.Role.TEACHER, None),
    ("researcher@edutriage.dev", "Demo Researcher", User.Role.RESEARCHER, None),
    ("annotator@edutriage.dev", "Demo Annotator", User.Role.ANNOTATOR, None),
    ("annotator2@edutriage.dev", "Demo Annotator Two", User.Role.ANNOTATOR, None),
    ("admin@edutriage.dev", "Demo Admin", User.Role.ADMIN, None),
]

# The systems the app knows about.
#
# ``mock`` is the scripted pipeline; ``edutriage`` is the real method; ``B1``
# to ``B9`` are the nine baselines of proposal Table 4; the ``abl_*`` family
# are the ablations of proposal section 7.2.  Only ``mock`` and ``edutriage``
# have a working pipeline in this build; the baselines are served by the
# registry and need PIPELINE_MODE=real.
#
# Each row is
# (key, name, description, is_baseline, est_seconds_per_question, pipeline path).
DEMO_SYSTEMS = [
    (
        "mock",
        "Mock pipeline",
        "Scripted pipeline with real retrieval over the textbook corpus.",
        False,
        1,
        "edutriage_core.mock.pipeline.run_mock_pipeline",
    ),
    (
        "edutriage",
        "EduTriage (ours)",
        "The full method: premise check, triage, repair and the conformal release gate.",
        False,
        12,
        "edutriage_core.pipeline.edu.run_edu_pipeline",
    ),
    (
        "B1",
        "B1 – Closed-book",
        "No retrieval. Isolates parametric knowledge and contamination.",
        True,
        4,
        "edutriage_core.baselines.b1_closed_book.run_b1_closed_book",
    ),
    (
        "B2",
        "B2 – Naive RAG",
        "Dense top-5, single pass. Isolates basic grounding.",
        True,
        4,
        "edutriage_core.baselines.b2_naive_rag.run_b2_naive_rag",
    ),
    (
        "B3",
        "B3 – Advanced RAG",
        "Gated hybrid retrieval and reranking, single pass. The strongest non-agentic pipeline.",
        True,
        6,
        "edutriage_core.baselines.b3_advanced_rag.run_b3_advanced_rag",
    ),
    (
        "B4",
        "B4 – Self-Refine + RAG",
        "Three rounds of self-feedback. Isolates intrinsic self-correction.",
        True,
        7,
        "edutriage_core.baselines.b4_self_refine.run_b4_self_refine",
    ),
    (
        "B5",
        "B5 – Self-RAG",
        "Reflection tokens with the same 3B model.",
        True,
        8,
        "edutriage_core.baselines.b5_self_rag.run_b5_self_rag",
    ),
    (
        "B6",
        "B6 – CRAG, corpus-only",
        "Retrieval evaluator with correct / ambiguous / incorrect; web search replaced by re-retrieval.",
        True,
        8,
        "edutriage_core.baselines.b6_crag.run_b6_crag",
    ),
    (
        "B7",
        "B7 – Adaptive-RAG",
        "Complexity router: no retrieval / single step / multi step.",
        True,
        9,
        "edutriage_core.baselines.b7_adaptive_rag.run_b7_adaptive_rag",
    ),
    (
        "B8",
        "B8 – MAIN-RAG",
        "Training-free multi-agent document filtering.",
        True,
        10,
        "edutriage_core.baselines.b8_main_rag.run_b8_main_rag",
    ),
    (
        "B9",
        "B9 – Generic triage",
        "EduTriage without the three education-specific types and actions.",
        True,
        12,
        "edutriage_core.baselines.b9_generic_triage.run_b9_generic_triage",
    ),
    (
        "abl_no_premise",
        "Ablation – no premise check",
        "EduTriage without the premise check and the premise correction.",
        False,
        10,
        "edutriage_core.pipeline.edu.run_edu_pipeline",
    ),
    (
        "abl_no_scope",
        "Ablation – no scope check",
        "EduTriage without the scope check and the rescoping.",
        False,
        10,
        "edutriage_core.pipeline.edu.run_edu_pipeline",
    ),
    (
        "abl_no_gate",
        "Ablation – no conformal gate",
        "EduTriage without the release gate.",
        False,
        10,
        "edutriage_core.pipeline.edu.run_edu_pipeline",
    ),
    (
        "abl_rules_triage",
        "Ablation – rule-based triage",
        "The learned triage policy replaced by rule thresholds.",
        False,
        6,
        "edutriage_core.pipeline.edu.run_edu_pipeline",
    ),
    (
        "abl_llm_triage",
        "Ablation – LLM triage",
        "The learned triage policy replaced by the 3B model triaging itself.",
        False,
        9,
        "edutriage_core.pipeline.edu.run_edu_pipeline",
    ),
    (
        "abl_self_critique",
        "Ablation – self-critique",
        "The external verifier replaced by the model critiquing itself.",
        False,
        9,
        "edutriage_core.pipeline.edu.run_edu_pipeline",
    ),
    (
        "abl_whole_regen",
        "Ablation – whole-answer regeneration",
        "Claim-level repair replaced by regenerating the whole answer.",
        False,
        10,
        "edutriage_core.pipeline.edu.run_edu_pipeline",
    ),
    (
        "abl_b0",
        "Ablation – budget B = 0",
        "No repair rounds.",
        False,
        5,
        "edutriage_core.pipeline.edu.run_edu_pipeline",
    ),
    (
        "abl_b1",
        "Ablation – budget B = 1",
        "One repair round.",
        False,
        8,
        "edutriage_core.pipeline.edu.run_edu_pipeline",
    ),
    (
        "abl_b3",
        "Ablation – budget B = 3",
        "Three repair rounds.",
        False,
        15,
        "edutriage_core.pipeline.edu.run_edu_pipeline",
    ),
]

# The slices the demo datasets cover, built from the suggested questions.
DATASET_SPECS = [
    ("Demo S1 – answerable", "S1", "Questions the textbook answers directly.", ("answered", "repair")),
    (
        "Demo S3 – false premise",
        "S3",
        "Questions built on a misconception the textbook contradicts.",
        ("misconception",),
    ),
    (
        "Demo S4 – out of scope",
        "S4",
        "Questions the learner's scope or the textbook cannot answer.",
        ("out_of_syllabus", "scope"),
    ),
]


class Command(BaseCommand):
    help = "Create demo users for every role and the demo textbooks. Safe to run more than once."

    def add_arguments(self, parser):
        parser.add_argument(
            "--force", action="store_true", help="Run even when DEBUG is off (demo passwords are public)."
        )

    @transaction.atomic
    def handle(self, *args, force=False, **options):
        if not settings.DEBUG and not force:
            raise CommandError(
                "DEBUG is off. Demo accounts use a public password; pass --force to seed anyway."
            )

        researcher = self._seed_users()
        textbooks = [self._seed_textbook(spec, researcher) for spec in demo_data.TEXTBOOKS]
        self._seed_corpus_versions(textbooks, researcher)
        self._finish_corpus_versions()
        self._seed_systems(researcher)
        self._seed_datasets(textbooks, researcher)
        self.stdout.write(
            self.style.SUCCESS(f"Demo data ready. Log in with any demo email and '{DEMO_PASSWORD}'.")
        )

    def _seed_users(self) -> User:
        for email, name, role, grade in DEMO_USERS:
            user, created = User.objects.get_or_create(
                email=email,
                defaults={
                    "display_name": name,
                    "role": role,
                    "grade_level": grade,
                    "institution": "Demo School",
                    "is_staff": role == User.Role.ADMIN,
                    "is_superuser": role == User.Role.ADMIN,
                },
            )
            if created:
                user.set_password(DEMO_PASSWORD)
                user.save(update_fields=["password"])
            self.stdout.write(f"  {'created' if created else 'exists '}  {role:<10} {email}")
        return User.objects.get(email="researcher@edutriage.dev")

    def _seed_textbook(self, spec: dict, researcher: User) -> Textbook:
        existing = Textbook.objects.filter(title=spec["title"], source=spec["source"]).first()
        if existing:
            self.stdout.write(f"  exists   textbook   {existing.title}")
            return existing

        textbook = Textbook.objects.create(
            title=spec["title"],
            subject=Subject.objects.for_name(spec["subject"]),
            grade_level=spec["grade_level"],
            source=spec["source"],
            license_note=spec["license_note"],
            status=Textbook.Status.READY,
            created_by=researcher,
        )
        lessons_by_title = {}
        for number, chapter_spec in enumerate(spec["chapters"], start=1):
            chapter = Chapter.objects.create(
                textbook=textbook, number=number, order=number, title=chapter_spec["title"]
            )
            for order, lesson_spec in enumerate(chapter_spec["lessons"], start=1):
                lesson = Lesson.objects.create(chapter=chapter, order=order, title=lesson_spec["title"])
                lessons_by_title[lesson.title] = lesson
                for chunk_order, text in enumerate(lesson_spec["chunks"], start=1):
                    Chunk.objects.create(lesson=lesson, order=chunk_order, text=text)
        for term in spec["glossary"]:
            GlossaryTerm.objects.create(
                textbook=textbook,
                term=term["term"],
                definition=term["definition"],
                lesson=lessons_by_title.get(term.get("lesson")),
            )
        for order, (question, tag) in enumerate(spec["suggested_questions"], start=1):
            SuggestedQuestion.objects.create(textbook=textbook, question=question, tag=tag, order=order)

        self.stdout.write(f"  created  textbook   {textbook.title} ({len(lessons_by_title)} lessons)")
        return textbook

    def _seed_corpus_versions(self, textbooks: list[Textbook], researcher: User):
        for spec in demo_data.CORPUS_VERSIONS:
            if CorpusVersion.objects.filter(name=spec["name"]).exists():
                self.stdout.write(f"  exists   corpus     {spec['name']}")
                continue
            selected = [t for t in textbooks if t.source in spec["sources"]]
            corpus = CorpusVersion.objects.create(name=spec["name"], created_by=researcher)
            corpus.textbooks.set(selected)
            corpus.held_out_lessons.set(pick_held_out_lessons(selected, spec["held_out_percent"]))
            self.stdout.write(f"  created  corpus     {corpus.name}")

    def _finish_corpus_versions(self):
        """Mark the corpus versions ready and write their search artifact."""
        from django.utils import timezone

        from apps.curriculum.retrieval import documents_for_corpus, save_index_artifact

        for corpus in CorpusVersion.objects.all():
            if not corpus.textbooks.exists():
                continue
            documents = documents_for_corpus(corpus)
            if not documents:
                continue
            path = save_index_artifact(corpus, documents)
            corpus.index_path = str(path)
            corpus.status = CorpusVersion.Status.READY
            corpus.build_progress = 100
            corpus.built_at = corpus.built_at or timezone.now()
            corpus.save(update_fields=["index_path", "status", "build_progress", "built_at"])
            self.stdout.write(f"  indexed  corpus     {corpus.name} ({len(documents)} chunks)")

    def _seed_systems(self, researcher: User):
        from apps.research.models import SystemConfig

        for key, name, description, is_baseline, seconds, pipeline_path in DEMO_SYSTEMS:
            params = {"est_seconds_per_question": seconds}
            if key == "edutriage":
                params.update({"budget": 2, "alpha": 0.1})
            config, created = SystemConfig.objects.get_or_create(
                key=key,
                defaults={
                    "name": name,
                    "description": description,
                    "is_baseline": is_baseline,
                    "is_active": key == "mock",
                    "pipeline_class_path": pipeline_path,
                    "params": params,
                    "created_by": researcher,
                },
            )
            if not created:
                config.name = name
                config.description = description
                config.is_baseline = is_baseline
                config.pipeline_class_path = pipeline_path
                config.params = params
                config.save(
                    update_fields=["name", "description", "is_baseline", "pipeline_class_path", "params"]
                )
            self.stdout.write(f"  {'created' if created else 'exists '}  system     {key}")

    def _seed_datasets(self, textbooks: list[Textbook], researcher: User):
        """Build the demo datasets from the textbooks' suggested questions."""
        from apps.curriculum.retrieval import documents_for_textbook
        from apps.research.models import Dataset, DatasetItem

        for name, slice_name, description, tags in DATASET_SPECS:
            dataset, created = Dataset.objects.get_or_create(
                name=name,
                defaults={
                    "description": description,
                    "slice": slice_name,
                    "source": Dataset.Source.LOCAL,
                    "split": Dataset.Split.TEST,
                    "license_note": "Demo data generated from the EduTriage demo textbooks.",
                    "created_by": researcher,
                },
            )
            if not created:
                self.stdout.write(f"  exists   dataset    {name}")
                continue

            count = 0
            for textbook in textbooks:
                documents = documents_for_textbook(textbook)
                if not documents:
                    continue
                for question, tag in textbook.suggested_questions.all().values_list("question", "tag"):
                    if tag not in tags:
                        continue
                    gold_answer = ""
                    if tag in ("answered", "repair"):
                        gold_answer = _best_gold(documents, question)
                    elif tag == "misconception":
                        gold_answer = _best_gold(documents, question, correction=True)

                    DatasetItem.objects.create(
                        dataset=dataset,
                        external_id=f"{textbook.id}-{question[:40]}",
                        question=question,
                        options=[],
                        gold_answer=gold_answer,
                        gold_option="",
                        is_answerable=tag in ("answered", "repair", "misconception"),
                        has_false_premise=tag == "misconception",
                        false_premise_statement=(
                            "The question assumes something the textbook contradicts."
                            if tag == "misconception"
                            else ""
                        ),
                        metadata={"tag": tag, "textbook": textbook.title},
                    )
                    count += 1

            dataset.item_count = count
            dataset.save(update_fields=["item_count"])
            self.stdout.write(f"  created  dataset    {name} ({count} items)")


def _best_gold(documents, question: str, correction: bool = False) -> str:
    """The first words of the sentence that best answers the question.

    The mock pipeline answers with the same sentence, so the rule-based judge
    can score it.  The demo gold answers therefore come from the textbook and
    are generous – real numbers come from the EduRel datasets.
    """
    from edutriage_core.mock.pipeline import _best_sentence, _split_sentences
    from edutriage_core.retrieval.search import Retriever
    from edutriage_core.retrieval.tokenize import tokenize

    if not documents:
        return ""
    retriever = Retriever(documents)
    ranked = retriever.search(question, top_k=3)
    by_id = {doc.chunk_id: doc for doc in documents}
    query_terms = set(tokenize(question))
    for chunk_id, _score in ranked:
        doc = by_id.get(chunk_id)
        if doc is None:
            continue
        sentences = _split_sentences(doc.text)
        if correction:
            for sentence in sentences:
                lowered = sentence.lower()
                if any(cue in lowered for cue in ("not", "rather", "instead", "actually", "reflect")):
                    return " ".join(sentence.split()[:14])
        sentence, _ = _best_sentence(doc.text, query_terms)
        if sentence:
            return " ".join(sentence.split()[:14])
    return ""
