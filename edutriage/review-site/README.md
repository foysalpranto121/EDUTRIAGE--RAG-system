# EduTriage online review site

A small Netlify site where people review EduRel questions from any browser. The main database stays on the research laptop: questions go out as a file, reviews come back as a file.

| Part | What it does |
| --- | --- |
| `public/` | The reviewer page (`/`) and the admin page (`/admin.html`). Holds no questions. |
| `netlify/functions/api.mjs` | The only server code, for `/api/*`. Every call needs a reviewer's personal key or the admin key. |
| `netlify/lib/rules.mjs` | The review rules. Keep them in step with `backend/apps/annotation/review_service.py`; the main database checks every review again. Reviewers read about them in the page's "How to review" box and in `EduTriage_Reviewer_Guide.docx` (repository root), so update both when a rule changes. |
| Netlify Blobs | `review-content` holds the questions and textbook passages, `review-answers` the reviewers and their reviews. |

The admin key is the Netlify secret `REVIEW_ADMIN_KEY`; the researcher's copy is in `data/review-site/admin-link.txt` (git-ignored).

## Put questions online

From `edutriage/backend`, then from `edutriage/review-site`:

```bash
.venv/Scripts/python manage.py export_review_site --task "8=Main questions" --task "5=Other subjects" --output-dir ../data/review-site/v1-20261226

DATA=../data/review-site/v1-20261226
netlify blobs:set review-content corpus --input $DATA/corpus.json --force
netlify blobs:set review-content items/8 --input $DATA/items-8.json --force
netlify blobs:set review-content items/5 --input $DATA/items-5.json --force
netlify blobs:set review-content tasks --input $DATA/tasks.json --force
netlify deploy --prod
```

Running copies of the site keep the questions in memory, so deploy again after changing them. Never replace a task's questions while people are reviewing it.

## Bring reviews back

1. On the admin page, use **Download reviews** for each reviewer and list.
2. The review task must be active in the main database (task 8 starts as a draft).
3. From `edutriage/backend`, check the file, then import it:

```bash
.venv/Scripts/python manage.py import_online_reviews --file FILE.json --assign --dry-run
.venv/Scripts/python manage.py import_online_reviews --file FILE.json --assign
```

`--assign` creates the reviewer's account if it is missing (no password) and assigns it to the task. Importing the same file twice adds nothing. A review changed online after its import is refused, so import when a reviewer has finished.

## Tests

`npm test` here, and `pytest tests/test_review_site.py` in `edutriage/backend`.
