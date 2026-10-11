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
    ("admin@edutriage.dev", "Demo Admin", User.Role.ADMIN, None),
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
