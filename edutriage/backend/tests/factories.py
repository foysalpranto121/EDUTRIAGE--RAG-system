import factory
from factory.django import DjangoModelFactory, Password

from apps.accounts.models import User
from apps.annotation.models import AnnotationItem, AnnotationTask, Assignment
from apps.curriculum.models import Chapter, Chunk, GlossaryTerm, Lesson, Subject, SuggestedQuestion, Textbook
from apps.research.models import Dataset, DatasetItem, Experiment, SystemConfig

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


class SystemConfigFactory(DjangoModelFactory):
    class Meta:
        model = SystemConfig

    key = factory.Sequence(lambda n: f"sys{n}")
    name = factory.Sequence(lambda n: f"System {n}")
    description = "A pipeline configuration."
    params = {"est_seconds_per_question": 2}


class DatasetFactory(DjangoModelFactory):
    class Meta:
        model = Dataset

    name = factory.Sequence(lambda n: f"Dataset {n}")
    description = "A dataset of scored questions."
    slice = Dataset.Slice.S1
    source = Dataset.Source.LOCAL
    split = Dataset.Split.TEST
    license_note = "Local data."


class DatasetItemFactory(DjangoModelFactory):
    class Meta:
        model = DatasetItem

    dataset = factory.SubFactory(DatasetFactory)
    question = "What causes the phases of the Moon?"
    options = []
    gold_answer = "The changing angle of the Sun as the Moon orbits Earth."
    gold_option = ""
    is_answerable = True
    has_false_premise = False


class ExperimentFactory(DjangoModelFactory):
    class Meta:
        model = Experiment

    name = factory.Sequence(lambda n: f"Experiment {n}")
    system_config = factory.SubFactory(SystemConfigFactory)
    generator_model = "mock"
    seed = 42
    status = Experiment.Status.DRAFT


class AnnotationTaskFactory(DjangoModelFactory):
    class Meta:
        model = AnnotationTask

    title = factory.Sequence(lambda n: f"Task {n}")
    type = "premise_validation"
    description = "Check the false premises."
    guidelines = "Read the passage and decide."
    blind = True
    status = AnnotationTask.Status.ACTIVE


class AnnotationItemFactory(DjangoModelFactory):
    class Meta:
        model = AnnotationItem

    task = factory.SubFactory(AnnotationTaskFactory)
    display_order = factory.Sequence(lambda n: n)
    payload = factory.Sequence(lambda n: {"question": f"Question {n}"})


class AssignmentFactory(DjangoModelFactory):
    class Meta:
        model = Assignment

    task = factory.SubFactory(AnnotationTaskFactory)
    annotator = factory.SubFactory(UserFactory)
    target_count = 5
