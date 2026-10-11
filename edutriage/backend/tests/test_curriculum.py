import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.curriculum.models import CorpusVersion, Subject, Textbook
from tests.factories import (
    ChapterFactory,
    GlossaryTermFactory,
    LessonFactory,
    SuggestedQuestionFactory,
    TextbookFactory,
)

pytestmark = pytest.mark.django_db


def test_textbook_list_has_counts_and_frontend_shape(client_for, textbook):
    res = client_for("teacher").get("/api/v1/textbooks/")

    assert res.status_code == 200
    [item] = res.json()
    assert item == {
        "id": textbook.id,
        "title": "Earth Science",
        "subject": textbook.subject.name,
        "grade_level": 7,
        "source": "TQA",
        "license_note": "",
        "status": "ready",
        "chapter_count": 2,
        "lesson_count": 3,
        "chunk_count": 2,
        "created_at": item["created_at"],
        "created_by": "",
        "ingestion_job_id": None,
    }


def test_students_only_see_ready_textbooks(client_for, textbook):
    TextbookFactory(title="Still processing", status=Textbook.Status.PROCESSING)

    student_titles = [t["title"] for t in client_for("student").get("/api/v1/textbooks/").json()]
    teacher_titles = [t["title"] for t in client_for("teacher").get("/api/v1/textbooks/").json()]

    assert student_titles == ["Earth Science"]
    assert teacher_titles == ["Earth Science", "Still processing"]


def test_structure_nests_chapters_and_lessons_in_order(client_for, textbook):
    res = client_for("student").get(f"/api/v1/textbooks/{textbook.id}/structure/")

    assert res.status_code == 200
    body = res.json()
    assert body["textbook"]["id"] == textbook.id
    assert [c["number"] for c in body["chapters"]] == [1, 2]
    first = body["chapters"][0]
    assert first["title"] == "Earth, the Moon, and the Sun"
    assert [(lesson["title"], lesson["chunk_count"]) for lesson in first["lessons"]] == [
        ("The Moon", 2),
        ("Seasons", 0),
    ]


def test_lesson_detail_has_breadcrumb_and_chunks(client_for, textbook):
    moon = textbook.chapters.get(number=1).lessons.get(title="The Moon")

    res = client_for("student").get(f"/api/v1/lessons/{moon.id}/")

    assert res.status_code == 200
    body = res.json()
    breadcrumb = {
        "textbook_id": textbook.id,
        "textbook": "Earth Science",
        "chapter_number": 1,
        "chapter": "Earth, the Moon, and the Sun",
        "lesson_id": moon.id,
        "lesson": "The Moon",
    }
    assert body["breadcrumb"] == breadcrumb
    assert [c["order"] for c in body["chunks"]] == [1, 2]
    assert body["chunks"][0]["breadcrumb"] == breadcrumb


def test_chunk_detail_counts_words(client_for, textbook):
    chunk = textbook.chapters.get(number=1).lessons.get(title="The Moon").chunks.get(order=2)

    res = client_for("student").get(f"/api/v1/chunks/{chunk.id}/")

    assert res.status_code == 200
    assert res.json()["word_count"] == 8
    assert res.json()["breadcrumb"]["lesson"] == "The Moon"


def test_unready_textbook_content_is_hidden_from_students(client_for):
    lesson = LessonFactory(
        chapter=ChapterFactory(textbook=TextbookFactory(status=Textbook.Status.PROCESSING))
    )

    assert client_for("student").get(f"/api/v1/lessons/{lesson.id}/").status_code == 404
    assert client_for("teacher").get(f"/api/v1/lessons/{lesson.id}/").status_code == 200


def test_glossary_and_suggested_questions(client_for, textbook):
    moon = textbook.chapters.get(number=1).lessons.get(title="The Moon")
    GlossaryTermFactory(textbook=textbook, term="phases of the Moon", lesson=moon)
    GlossaryTermFactory(textbook=textbook, term="axis", lesson=None)
    SuggestedQuestionFactory(textbook=textbook)
    client = client_for("student")

    glossary = client.get(f"/api/v1/textbooks/{textbook.id}/glossary/").json()
    suggestions = client.get(f"/api/v1/textbooks/{textbook.id}/suggested-questions/").json()

    assert [(g["term"], g["lesson_title"]) for g in glossary] == [
        ("axis", None),
        ("phases of the Moon", "The Moon"),
    ]
    assert suggestions == [{"question": "Why does the Moon make its own light?", "tag": "misconception"}]


def test_teacher_uploads_textbook_as_multipart(client_for, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    teacher = client_for("teacher", display_name="Ms. Karim")
    upload = SimpleUploadedFile("plants.txt", b"# Plants\nPlants make food.", content_type="text/plain")

    res = teacher.post(
        "/api/v1/textbooks/",
        {
            "title": "Plants",
            "subject": "biology",
            "grade_level": "6",
            "source": "local",
            "license_note": "School-owned",
            "file": upload,
        },
        format="multipart",
    )

    assert res.status_code == 201, res.json()
    body = res.json()
    assert body["status"] == "uploaded"
    assert body["created_by"] == "Ms. Karim"
    assert body["chapter_count"] == 0
    assert "file" not in body
    textbook = Textbook.objects.get(pk=body["id"])
    assert textbook.file.name.endswith(".txt")
    assert textbook.subject.code == "biology"


def test_upload_reuses_subject_case_insensitively(client_for):
    Subject.objects.create(name="Biology", code="biology")

    res = client_for("researcher").post(
        "/api/v1/textbooks/", {"title": "Cells", "subject": "BIOLOGY", "source": "local"}, format="multipart"
    )

    assert res.status_code == 201
    assert res.json()["subject"] == "Biology"
    assert Subject.objects.count() == 1


def test_upload_validation_errors_map_to_fields(client_for):
    bad_file = SimpleUploadedFile("book.exe", b"MZ")

    res = client_for("teacher").post(
        "/api/v1/textbooks/", {"title": "", "subject": "Biology", "file": bad_file}, format="multipart"
    )

    assert res.status_code == 400
    errors = res.json()["field_errors"]
    assert errors["title"] == ["Enter a title."]
    assert "file" in errors


def test_patch_textbook(client_for, textbook):
    res = client_for("researcher").patch(
        f"/api/v1/textbooks/{textbook.id}/", {"title": "Earth Science (2nd ed.)", "subject": "Geology"}
    )

    assert res.status_code == 200
    assert res.json()["title"] == "Earth Science (2nd ed.)"
    assert res.json()["subject"] == "Geology"
    assert res.json()["lesson_count"] == 3


def test_create_corpus_version_holds_out_lessons_reproducibly(client_for, textbook):
    for i in range(7):  # 3 + 7 = 10 lessons, so 20% holds out 2
        LessonFactory(chapter=textbook.chapters.get(number=2), order=10 + i)
    researcher = client_for("researcher")

    first = researcher.post(
        "/api/v1/corpus-versions/",
        {"name": "Earth S4 · v1", "textbook_ids": [textbook.id], "held_out_percent": 20},
    )
    second = researcher.post(
        "/api/v1/corpus-versions/",
        {"name": "Earth S4 · v2", "textbook_ids": [textbook.id], "held_out_percent": 20},
    )

    assert first.status_code == 201, first.json()
    body = first.json()
    assert body["status"] == "draft"
    assert body["textbooks"] == [{"id": textbook.id, "title": "Earth Science"}]
    assert len(body["held_out_lesson_ids"]) == 2
    assert body["held_out_lesson_ids"] == second.json()["held_out_lesson_ids"]
    assert body["embedding_model"] == "bge-small-en-v1.5"
    assert body["chunk_size_words"] == 150


def test_corpus_version_chunk_count_excludes_held_out_lessons(client_for, textbook):
    moon = textbook.chapters.get(number=1).lessons.get(title="The Moon")
    corpus = CorpusVersion.objects.create(name="Without the Moon")
    corpus.textbooks.set([textbook])
    corpus.held_out_lessons.set([moon])

    [item] = client_for("researcher").get("/api/v1/corpus-versions/").json()

    assert item["held_out_lesson_ids"] == [moon.id]
    assert item["chunk_count"] == 0


def test_corpus_version_validation(client_for, textbook):
    CorpusVersion.objects.create(name="Taken")
    researcher = client_for("researcher")

    res = researcher.post("/api/v1/corpus-versions/", {"name": "taken", "textbook_ids": []})

    assert res.status_code == 400
    errors = res.json()["field_errors"]
    assert errors["name"] == ["A corpus version with this name already exists."]
    assert errors["textbook_ids"] == ["Choose at least one textbook."]


def test_missing_textbook_is_404_in_api_format(client_for):
    res = client_for("student").get("/api/v1/textbooks/999999/structure/")

    assert res.status_code == 404
    assert res.json()["code"] == "not_found"
