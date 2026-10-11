import random
from collections.abc import Iterable

from .models import Chunk, CorpusVersion, Lesson, Textbook

# Fixed seed so the same request always holds out the same lessons (reproducible S4 slices).
HELD_OUT_SEED = 13


def pick_held_out_lessons(
    textbooks: Iterable[Textbook], percent: int, seed: int = HELD_OUT_SEED
) -> list[Lesson]:
    """Sample `percent`% of the textbooks' lessons (at least one when percent > 0)."""
    lessons = list(
        Lesson.objects.filter(chapter__textbook__in=list(textbooks)).order_by(
            "chapter__textbook_id", "chapter__number", "order", "id"
        )
    )
    if percent <= 0 or not lessons:
        return []
    k = max(1, round(len(lessons) * percent / 100))
    return sorted(random.Random(seed).sample(lessons, k), key=lambda lesson: lesson.id)


def corpus_chunk_count(corpus: CorpusVersion) -> int:
    """Chunks that the corpus version's index covers: its textbooks minus the held-out lessons."""
    return (
        Chunk.objects.filter(lesson__chapter__textbook__in=corpus.textbooks.all())
        .exclude(lesson__in=corpus.held_out_lessons.all())
        .count()
    )
