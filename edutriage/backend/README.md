# EduTriage backend

Django 5.2 + Django REST Framework API for EduTriage, on PostgreSQL. This is **Phase 1** of the implementation plan (`EduTriage_Implementation_Plan.md`, §9):

- authentication with roles;
- curriculum models and endpoints;
- OpenAPI docs;
- demo seed data;
- database health check;
- backups.

The tutor flow, research tooling and annotation endpoints come in later phases.

## Setup

Requirements: Python 3.11+ (tested with 3.13) and PostgreSQL 18 running locally.

```powershell
cd edutriage\backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt

copy .env.example .env      # then set DJANGO_SECRET_KEY and DB_PASSWORD
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py seed_demo
.venv\Scripts\python manage.py runserver
```

- API: <http://localhost:8000/api/v1/>
- Swagger UI: <http://localhost:8000/api/v1/docs/> (raw schema at `/api/v1/schema/`)
- Django admin: <http://localhost:8000/admin/> (user management happens here)

### Daily start

After setup, double-click `edutriage\scripts\start_dev.cmd`, or run it from any terminal. It opens two windows, the backend (port 8000) and the app (port 5173), and opens the app in your browser. Close a window to stop that server.

Always run backend commands from `edutriage\backend` with `.venv\Scripts\python`. A plain `python` (for example Conda's `(base)`) doesn't have Django installed.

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

It also loads the five demo textbooks, their suggested questions and four draft corpus versions, using the same content as the frontend mock. It is safe to run more than once. It refuses to run when `DEBUG` is off unless you pass `--force`.

## Using it from the frontend

`npm run dev` uses this backend by default (`VITE_USE_MOCKS=false` in `frontend/.env.development`). The Vite dev server proxies `/api` to `http://localhost:8000`, so start Django first.

Only the endpoints below exist so far. Login, registration, textbooks, corpus versions and system health work against Django. Pages for later phases (asking questions, history, reviews, experiments, annotation) show empty states until their endpoints exist.

## Endpoints (all under `/api/v1/`)

| Method | Path | Who |
| --- | --- | --- |
| POST | `auth/register/` | Public (always creates a student) |
| POST | `auth/token/` · `auth/token/refresh/` | Public |
| GET | `auth/me/` | Logged in |
| GET | `textbooks/` · `textbooks/{id}/` | Logged in (students and annotators see only `ready` textbooks) |
| POST, PATCH | `textbooks/` · `textbooks/{id}/` | Teacher, researcher (multipart upload: title, subject, grade_level, source, license_note, file) |
| GET | `textbooks/{id}/structure/` · `glossary/` · `suggested-questions/` | Logged in |
| GET | `lessons/{id}/` · `chunks/{id}/` | Logged in |
| GET | `ingestion-jobs/{id}/` | Teacher, researcher |
| GET | `corpus-versions/` | Teacher, researcher |
| POST | `corpus-versions/` | Researcher (`name`, `textbook_ids`, `held_out_percent`) |
| GET | `system/health/` | Researcher |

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
curl "http://localhost:8000/api/v1/search/?corpus_id=1&q=moon" \
  -H "Authorization: Bearer <access_token>"
```

Admins pass every role check.

### Conventions

- Errors always look like `{"code", "message", "field_errors"}`. `field_errors` appears on validation errors only.
- Lists the frontend reads as plain arrays (textbooks, corpus versions) are not paginated. Other lists use `?page=` and `?page_size=` (20 items by default, at most 100).
- Held-out lessons for a corpus version are a seeded random sample (seed 13), so the same request always holds out the same lessons.

## Layout

```text
config/settings/   base.py (shared, reads .env) · dev.py · prod.py · test.py
apps/common/       error format, pagination, role permissions (plain package)
apps/accounts/     custom user (email login, role), register / JWT / me
apps/curriculum/   subjects, textbooks, chapters, lessons, chunks, glossary, suggested questions,
                   corpus versions, ingestion jobs; demo_data.py
apps/system/       health endpoint; seed_demo command
tests/             pytest-django + factory_boy
```

## Tests and lint

```powershell
.venv\Scripts\python -m pytest            # uses PostgreSQL; creates test_edutriage itself
.venv\Scripts\ruff check .
.venv\Scripts\ruff format .
.venv\Scripts\python manage.py spectacular --validate --fail-on-warn --file schema.yml
```

`--reuse-db` is on by default. After changing models, run `pytest --create-db` once.

## Backups

`..\scripts\backup_db.ps1` runs `pg_dump` (custom format) using the settings in `.env`. It writes to `edutriage\data\backups\` and keeps the newest 7 dumps.

```powershell
powershell -ExecutionPolicy Bypass -File ..\scripts\backup_db.ps1
```

Schedule it nightly in Windows Task Scheduler, and run it by hand before every major experiment.

To restore, check the result in a scratch database first, then restore over the live one:

```powershell
$env:PGPASSWORD = "<DB_PASSWORD>"
& "$PG_BIN\pg_restore.exe" --clean --if-exists --no-owner -h localhost -U postgres -d EduTriage <file>.dump
```
