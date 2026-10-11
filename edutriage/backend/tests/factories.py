import factory
from factory.django import DjangoModelFactory, Password

from apps.accounts.models import User
from apps.curriculum.models import Chapter, Chunk, GlossaryTerm, Lesson, Subject, SuggestedQuestion, Textbook

PASSWORD = "Str0ng-pass-123"


class UserFactory(DjangoModelFactory):
    class Meta:
        model = User
        django_get_or_create = ("email",)

    email = factory.Sequence(lambda n: f"user{n}@example.com")
    display_name = factory.Sequence(lambda n: f"User {n}")
    role = User.Role.STUDENT
    password = Password(PASSWORD)


class SubjectFactory(DjangoModelFactory):
    class Meta:
        model = Subject

    name = factory.Sequence(lambda n: f"Subject {n}")
    code = factory.Sequence(lambda n: f"subject-{n}")


class TextbookFactory(DjangoModelFactory):
    class Meta:
        model = Textbook

    title = factory.Sequence(lambda n: f"Textbook {n}")
    subject = factory.SubFactory(SubjectFactory)
    grade_level = 7
    source = Textbook.Source.TQA
    status = Textbook.Status.READY


class ChapterFactory(DjangoModelFactory):
    class Meta:
        model = Chapter

    textbook = factory.SubFactory(TextbookFactory)
    number = factory.Sequence(lambda n: n + 1)
    order = factory.SelfAttribute("number")
    title = factory.Sequence(lambda n: f"Chapter {n}")


class LessonFactory(DjangoModelFactory):
    class Meta:
        model = Lesson

    chapter = factory.SubFactory(ChapterFactory)
    order = factory.Sequence(lambda n: n + 1)
    title = factory.Sequence(lambda n: f"Lesson {n}")


class ChunkFactory(DjangoModelFactory):
    class Meta:
        model = Chunk

    lesson = factory.SubFactory(LessonFactory)
    order = factory.Sequence(lambda n: n + 1)
    text = "The Moon does not produce its own light. It reflects light from the Sun."


class GlossaryTermFactory(DjangoModelFactory):
    class Meta:
        model = GlossaryTerm

    textbook = factory.SubFactory(TextbookFactory)
    term = factory.Sequence(lambda n: f"term {n}")
    definition = "A definition."


class SuggestedQuestionFactory(DjangoModelFactory):
    class Meta:
        model = SuggestedQuestion

    textbook = factory.SubFactory(TextbookFactory)
    question = "Why does the Moon make its own light?"
    tag = SuggestedQuestion.Tag.MISCONCEPTION
