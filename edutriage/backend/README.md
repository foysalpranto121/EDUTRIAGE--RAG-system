# EduTriage backend

Django 5.2 + Django REST Framework API for EduTriage, on PostgreSQL. It covers the app track of `EduTriage_Implementation_Plan.md` — the student tutor, curriculum management, teacher features, research tooling and annotation — with the **mock** pipeline.

> **Phase 8 status: partial scaffold, not a research-ready deployment.** The repository includes a llama-server client, contract-compatible EduTriage and B1–B9 control loops, a policy loader, a release-gate interface and local labelled-checkpoint verification, all covered with a local stub generator. `PIPELINE_MODE` still defaults to `mock`; no model weights are bundled, the verifier safely falls back to lexical checks when compatible checkpoints are unavailable, and semantic scope embeddings and a measured GPU experiment remain unfinished. The rule-based judge is not suitable for paper results. Do not use the current experiment numbers as research findings. See [`..\docs\adr\0001-frontend-backend-gap.md`](../docs/adr/0001-frontend-backend-gap.md).

## Setup

Requirements: Python 3.11+ (tested with 3.13) and PostgreSQL 18 running locally.

```powershell
cd edutriage\backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt

copy .env.example .env      # then set DJANGO_SECRET_KEY and DB_PASSWORD
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py seed_demo
.venv\Scripts\python manage.py runserver 127.0.0.1:8001
```

- API: <http://localhost:8001/api/v1/>
- Swagger UI: <http://localhost:8001/api/v1/docs/> (raw schema at `/api/v1/schema/`)
- Django admin: <http://localhost:8001/admin/> (user management happens here)

### Daily start

After setup, double-click `edutriage\scripts\start_dev.cmd`, or run it from any terminal. It opens three windows — the backend (port 8001), the Huey worker and the app (port 5174) — and opens the app in your browser. Close a window to stop that server.

Always run backend commands from `edutriage\backend` with `.venv\Scripts\python`. A plain `python` (for example Conda's `(base)`) doesn't have Django installed.

### The worker is not optional

Questions and experiments are executed by the **Huey worker**, not by the API process. Without it, a posted question stays `queued` forever and the health page reports the worker offline.

```powershell
.venv\Scripts\python manage.py run_huey --workers 1
```

Use exactly one worker: there is one GPU (plan §7.4). `run_huey` is a thin wrapper around Huey's own command that also keeps a heartbeat alive while the worker is idle, and it imports the job modules Huey would not otherwise discover.

### Secrets

All secrets and machine-specific settings live in `backend/.env`, which is **git-ignored**. Never commit it. `.env.example` is the committed template; add new settings there too, with placeholder values.

The database must exist before `migrate`. Create it once (UTF-8) in pgAdmin, or with:

```sql
CREATE DATABASE "EduTriage" ENCODING 'UTF8' TEMPLATE template0;
```

The name is case-sensitive, so keep the quotes.

### Demo accounts

`seed_demo` creates one user per role, all with the password `demo1234`:

- `student@edutriage.dev`
- `teacher@edutriage.dev`
- `researcher@edutriage.dev`
- `annotator@edutriage.dev`
- `admin@edutriage.dev` (also a Django superuser)

It also loads the five demo textbooks with their suggested questions, four corpus versions, the ten system configurations (`mock` plus `B1`–`B9`), and three demo datasets (S1 answerable, S3 false premise, S4 out of scope) so that the harmful-rate and abstention-recall metrics are not degenerate. It is safe to run more than once. It refuses to run when `DEBUG` is off unless you pass `--force`.

## Using it from the frontend

`npm run dev` uses this backend by default (`VITE_USE_MOCKS=false` in `frontend/.env.development`). The Vite dev server proxies `/api` to `http://localhost:8001` by default; set `VITE_BACKEND_PORT` to choose another local backend port. Start Django **and the worker** first.

## Endpoints (all under `/api/v1/`)

### Auth and users

| Method | Path | Who |
| --- | --- | --- |
| POST | `auth/register/` | Public (always creates a student) |
| POST | `auth/token/` · `auth/token/refresh/` | Public |
| GET | `auth/me/` | Logged in |

### Curriculum

| Method | Path | Who |
| --- | --- | --- |
| GET | `textbooks/` · `textbooks/{id}/` | Logged in (students and annotators see only `ready` textbooks) |
| POST, PATCH | `textbooks/` · `textbooks/{id}/` | Teacher, researcher (multipart upload: title, subject, grade_level, source, license_note, file) |
| POST | `textbooks/{id}/ingest/` | Teacher, researcher → `202 IngestionJob` |
| GET | `textbooks/{id}/structure/` · `glossary/` · `suggested-questions/` | Logged in |
| GET | `lessons/{id}/` · `chunks/{id}/` | Logged in |
| GET | `ingestion-jobs/{id}/` | Teacher, researcher |
| GET | `corpus-versions/` | Teacher, researcher |
| POST | `corpus-versions/` | Researcher (`name`, `textbook_ids`, `held_out_percent`) |
| POST | `corpus-versions/{id}/build-index/` | Researcher → `202 CorpusVersion` |

### Tutor

| Method | Path | Who |
| --- | --- | --- |
| GET, POST | `conversations/` | Student (plain array; `POST` takes `textbook_id`, `scope_max_chapter`, optional `question`) |
| GET | `conversations/{id}/` | Owner (questions, responses, teacher review) |
| POST | `conversations/{id}/questions/` | Owner → `202 PipelineRun` |
| GET | `runs/{id}/` | Owner, researcher (status, queue position, response) |
| GET | `runs/{id}/trace/` | Owner (summary), researcher (full) |
| POST | `runs/{id}/cancel/` | Owner, researcher |
| POST | `responses/{id}/feedback/` | Owner (`helpful`, `flagged`, `flag_reason`, `comment`) |
| POST | `responses/{id}/send-to-teacher/` | Owner (`student_note`) → `201 TeacherReview` |
| GET | `history/` | Logged in (`?page&outcome&search`) |

### Teacher

| Method | Path | Who |
| --- | --- | --- |
| GET | `reviews/` | Teacher (plain array, `?status`) |
| PATCH | `reviews/{id}/` | Teacher (`status`: `answered` / `dismissed`, `teacher_answer`) |
| GET | `insights/` | Teacher, researcher, admin |

### Research

| Method | Path | Who |
| --- | --- | --- |
| GET | `systems/` | Researcher (computed `kind`, `est_seconds_per_question`) |
| GET, POST | `datasets/` | Researcher |
| POST | `datasets/import/` | Researcher (multipart `file` .jsonl/.csv) → `201 Dataset` |
| GET | `datasets/{id}/items/` | Researcher (`?page&is_answerable&has_false_premise`) |
| GET, POST | `experiments/` | Researcher (plain array; `system_key` + `corpus_version_id` are resolved to FKs) |
| GET | `experiments/{id}/` | Researcher (nested `system`, `datasets`, `metrics`, `eta_seconds`) |
| POST | `experiments/{id}/start/` · `cancel/` · `resume/` | Researcher (start and resume enqueue the runner) |
| GET | `experiments/{id}/results/` | Researcher (`?page&slice&outcome&correct&harmful`) |
| GET | `experiments/{id}/metrics/` | Researcher (`MetricSnapshot`) |
| POST | `experiments/{id}/metrics/recompute/` | Researcher → `202` |
| GET | `experiments/{id}/breakdown/` | Researcher (`SliceBreakdown[]`) |
| GET | `experiments/{id}/export/` | Researcher (CSV) |
| GET | `experiments/compare/?ids=a,b` | Researcher (`CompareData`) |
| GET, POST | `calibrations/` | Researcher (`POST` computes λ̂) |
| GET | `triage-models/` | Researcher |
| POST | `playground/` | Researcher (`202 {runs: PipelineRun[]}`) |

### Annotation

| Method | Path | Who |
| --- | --- | --- |
| GET, POST | `annotation-tasks/` | Annotator (own), researcher (all); `?scope=mine\|all` |
| GET | `annotation-tasks/{id}/` | Annotator, researcher |
| POST | `annotation-tasks/{id}/items/import/` | Researcher |
| GET | `annotation-tasks/{id}/next-item/` | Annotator → `{item, done, total}` |
| POST | `annotation-tasks/{id}/assignments/` | Researcher (`{annotator, target_count}`) |
| GET | `annotation-tasks/{id}/progress/` | Researcher |
| GET | `annotation-tasks/{id}/agreement/` | Researcher (κ or α) |
| GET | `annotation-tasks/{id}/export/` | Researcher (CSV) |
| POST | `annotation-items/{id}/annotations/` | Annotator → `201 Annotation` |

### System

| Method | Path | Who |
| --- | --- | --- |
| GET | `system/health/` | Admin, researcher (database, worker heartbeat, queue) |

### Search endpoint

* **URL**: `GET /api/v1/search/`
* **Parameters**:
  * `corpus_id` (int, required) – the corpus version to search.
  * `q` (string, required) – query text.
  * `page` (int, optional) – pagination page number (default 1).
  * `page_size` (int, optional) – results per page (default 10, max 100).
* **Response** (paginated):
```json
{
  "count": 42,
  "next": "http://.../api/v1/search/?corpus_id=1&q=test&page=2",
  "previous": null,
  "results": [
    {"chunk_id": 7, "score": 0.92},
    {"chunk_id": 12, "score": 0.87}
  ]
}
```
* **Weight configuration** – relevance = `bm25_score * SEARCH_BM25_WEIGHT + dense_score * SEARCH_DENSE_WEIGHT`. Adjust via env vars:
  * `SEARCH_BM25_WEIGHT` (default `0.5`)
  * `SEARCH_DENSE_WEIGHT` (default `0.5`)
* **Example**:
```bash
curl "http://localhost:8001/api/v1/search/?corpus_id=1&q=moon" \
  -H "Authorization: Bearer <access_token>"
```

Retrieval is pure Python: Okapi BM25 (`k1=1.5`, `b=0.75`) fused with a cosine over hashing-trick token vectors. There is no whoosh, no numpy and no FAISS — `edutriage_core` stays free of Django imports and runs from Django, from scripts and from notebooks.

## How ingestion and indexing work

**Ingestion** (`POST /textbooks/{id}/ingest/`) accepts `.txt` and `.md` files only; PDF and DOCX are rejected with a clear message, because parsing them is out of scope. The job runs in the worker:

1. Markdown `#` headings become chapters; `##` headings become lessons inside them. A file with no headings becomes one lesson per blank-line-separated block.
2. Each lesson is split into chunks of about 150 words, which become `Chunk` rows.
3. The textbook's status becomes `ready`, and the ingestion job's `progress` and `log` show what happened. Re-ingesting replaces the previous structure.

**Indexing** (`POST /corpus-versions/{id}/build-index/`) writes the corpus version's search artifact to `data/index/corpus_{id}.json`: the tokenised documents, the BM25 statistics and a **corpus fingerprint** (chunk count, max id and total text length). The fingerprint is what makes the artifact self-validating: if the corpus changes after the artifact was written, the artifact is rejected and the corpus is searched on the fly instead. Both paths rank identically, and `tests/test_retrieval.py` pins that parity.

Held-out lessons are excluded from the artifact and from every search, which is what makes the out-of-syllabus slice (S4) honest.

## The mock pipeline

`edutriage_core/mock/pipeline.py` runs a real retrieval over the documents it is given and produces the three outcomes the UI renders:

| Trigger | Outcome | Duration |
| --- | --- | --- |
| A known misconception phrase (e.g. "Moon make its own light") | Premise corrected, one repair round | ~8 s |
| An out-of-syllabus phrase, or a best retrieval score below the threshold | Deferred, with the nearest real lesson | ~5 s |
| The word "fail" (test hook) | The run fails with an error | ~2 s |
| Anything else | Answered, from the retrieved chunks | 4–12 s |

Answers are **extractive**: the most relevant sentence of the top chunk becomes the short answer, and every explanation sentence carries a real `chunk_id` citation that opens real textbook text. The deferred path names a real lesson.

Set `HUEY_FAST_MOCK=true` to skip the sleeps (used by the experiment runner, so a 100-item experiment finishes in seconds). Mock latency numbers are therefore not meaningful.

## The experiment runner and the metrics

`pipeline_adapter/experiment_runner.py` walks the experiment's dataset items in order, skipping any item that already has an `ItemResult` (that is what "resume" means), checks the cancel flag between items, and writes a `MetricSnapshot` when the run finishes. Each snapshot also records evidence provenance and is labelled `research_ready` or `development_only`, so a mock or incomplete run cannot be exported as a paper result.

`edutriage_core/metrics/` is pure Python:

| Module | What it computes |
| --- | --- |
| `judge.py` | `is_correct` (token-overlap F1 ≥ 0.6 against `gold_answer`/`gold_option`) and `is_harmful`; `judge_source` is always `"rule"` |
| `metrics.py` | `accuracy`, `selective_accuracy`, `harmful_rate`, `coverage`, `aurc`, premise precision/recall, `abstention_recall`, `over_abstention`, `osr`, mean/p95 latency and `mean_llm_calls` — each `{value, ci_low, ci_high}` from a seeded percentile bootstrap |
| `calibration.py` | `compute_lambda_hat`: the smallest λ̂ whose empirical harmful rate among released items is at most α, with the finite-sample correction `floor(alpha * (n + 1))` |
| `agreement.py` | Cohen's κ (two annotators) and Krippendorff's α (nominal, three or more) |

The NLI/LLM judge is a Phase 8 decision; until then the rule-based judge keeps the harness deterministic and reproducible.

### Management commands

| Command | Purpose |
| --- | --- |
| `seed_demo` | Demo users, textbooks, corpus versions, systems, datasets |
| `run_huey` | The queue worker (one thread) with a heartbeat |
| `run_experiment` | Run an experiment by id, or by system key + dataset, with resume support; `--research` runs back up the database first (`--no-backup` skips it) |
| `archive_experiments` | Write every succeeded experiment's `results.csv`, `metrics.json` and `experiment.json` to `data\exports\experiments\` (never rewrites) |

The research commands (collection, training, calibration, evaluation, reports) are documented in [`docs/research-ready-runbook.md`](../docs/research-ready-runbook.md); their order is in [`docs/phase-9-implementation-guide.md`](../docs/phase-9-implementation-guide.md).

## Conventions

- Errors always look like `{"code", "message", "field_errors"}`. `field_errors` appears on validation errors only.
- Lists the frontend reads as plain arrays (textbooks, conversations, corpus versions, reviews, systems, datasets, experiments, annotation tasks) are not paginated. Other lists use `?page=` and `?page_size=` (20 items by default, at most 100).
- Held-out lessons for a corpus version are a seeded random sample (seed 13), so the same request always holds out the same lessons.
- `Feedback.flag_reason` is **free text** written by the student (max 300 characters), not a fixed choice.
- Admins pass every role check.

## Layout

```text
config/settings/   base.py (shared, reads .env) · dev.py · prod.py · test.py
apps/common/       error format, pagination, role permissions (plain package)
apps/accounts/     custom user (email login, role), register / JWT / me
apps/curriculum/   subjects, textbooks, chapters, lessons, chunks, glossary, suggested questions,
                   corpus versions, ingestion jobs; ingest.py, retrieval.py, tasks.py
apps/tutor/        conversations, questions, runs, trace, responses, feedback, teacher reviews,
                   insights, search
apps/research/     system configs, datasets, items, experiments, results, metrics, calibrations
apps/annotation/   tasks, items, assignments, annotations, agreement
apps/system/       health endpoint, worker heartbeat, seed_demo
pipeline_adapter/  Django side of the contract: jobs, trace sink, registry, context, experiment runner
edutriage_core/    pure Python, no Django imports: contract, mock pipeline, retrieval, metrics
tests/             pytest-django + factory_boy
```

## Tests and lint

```powershell
.venv\Scripts\python manage.py check
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py seed_demo
.venv\Scripts\python -m pytest            # uses PostgreSQL; creates test_edutriage itself
.venv\Scripts\ruff check .
.venv\Scripts\ruff format --check .
.venv\Scripts\python manage.py spectacular --validate --fail-on-warn --file schema.yml
```

`--reuse-db` is on by default. After changing models, run `pytest --create-db` once.

The frontend has its own gates:

```powershell
cd ..\frontend
npm run typecheck
npm test
npm run build
npx playwright test
```

## Backups

`..\scripts\backup_db.ps1` runs `pg_dump` (custom format) using the settings in `.env`. It writes to `edutriage\data\backups\` and keeps the newest 7 dumps.

```powershell
powershell -ExecutionPolicy Bypass -File ..\scripts\backup_db.ps1
```

`..\scripts\nightly_archive.cmd` runs this backup and then `manage.py archive_experiments`, logging to `data\backups\nightly.log`. Register it once with Task Scheduler (daily at 02:30; `-At 03:00` to change, `-Remove` to undo):

```powershell
powershell -ExecutionPolicy Bypass -File ..\scripts\register_nightly_archive.ps1
```

`run_experiment --research` takes its own dump before it writes anything (`data\backups\pre-run\`, never pruned by the nightly rotation) and refuses to start if `pg_dump` fails; the dump's name goes into the experiment's notes. It finds `pg_dump.exe` through `PG_BIN` in `.env`.

To restore, check the result in a scratch database first, then restore over the live one:

```powershell
$env:PGPASSWORD = "<DB_PASSWORD>"
& "$PG_BIN\pg_restore.exe" --clean --if-exists --no-owner -h localhost -U postgres -d EduTriage <file>.dump
```
