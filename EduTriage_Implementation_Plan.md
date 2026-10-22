# EduTriage Implementation Plan

**Project:** An Adaptive Self-Correcting Agentic RAG Framework for Reliable Educational Question Answering
**Document:** Implementation plan for the web application (React frontend + Django REST Framework backend)
**Version:** v1.3 · 20 October 2026 (PostgreSQL; frontend UI stack changed to Tailwind + Radix for a Vercel-style look; frontend built in `edutriage/frontend`; Phases 3–7 implemented against the real backend, see §9)
**Companion document:** `EduTriage_Research_Proposal.docx` (research design, experiments, benchmark)
**Contract version:** pipeline contract **v1.3** (amended 20 October 2026 — `PipelineInput` gained `documents`; see `edutriage/docs/contract/pipeline-contract-v1.3.md`)

---

## 0. At a glance

| Item | Decision |
| --- | --- |
| What we build first | The web application: a student tutor, curriculum management, research tooling (pipeline inspector, experiment runner) and annotation tools |
| Frontend | React + TypeScript (Vite), React Router, TanStack Query, Tailwind CSS + Radix UI (shadcn-style components), Geist font, Recharts |
| Backend | Django 5.2 LTS + Django REST Framework, SimpleJWT, drf-spectacular, Huey job queue |
| Database | PostgreSQL 17 or 18 from day 1 (development and demo), installed natively on Windows |
| AI pipeline | A **mock pipeline** first, swapped for the real EduTriage pipeline later through a fixed interface (the "pipeline contract") |
| GPU usage | One GPU worker only (RTX 3050 Ti, 4 GB VRAM). Every LLM call goes through a single queue |
| Build order | Setup → backend foundation → frontend foundation → tutor flow (mock) → curriculum → research tools → annotation → teacher features → real pipeline → experiments |
| Effort for the app (Phases 0–7) | About 6 weeks with 2 developers (1 backend, 1 frontend) |

**How to use this document:** read sections 1–6 once to understand the design. Then work through section 9 phase by phase and tick the checklists. Section 10 shows how the app work runs alongside the research work from the proposal.

> **Status (21 October 2026):** Phases 0–7 of the app track are implemented and tested — the backend, frontend, mock pipeline, experiment runner, metrics module and annotation tools work against PostgreSQL. Phase 8 has a **partial code scaffold** (llama-server client, contract-compatible control loops, baseline entry points and local labelled-checkpoint verification). Verification safely falls back to lexical checks when compatible local models are unavailable; semantic scope embeddings, bundled model weights and a measured GPU experiment remain unfinished. The default deployment remains the mock pipeline, so its metrics are not paper results. The app-track decisions are recorded in `edutriage/docs/adr/0001-frontend-backend-gap.md`.

---

## 1. What we are building

### 1.1 Purpose

The web app has two jobs:

1. **Demo system.** A student asks a question about a textbook and gets one of three verified responses:
   - an answer with citations;
   - a correction of a misconception in the question;
   - a polite deferral to the teacher, with a pointer to the nearest textbook section.
2. **Research workbench.** It lets the team inspect every step of the pipeline, run experiments on the EduRel datasets, compare systems (B1–B9 and EduTriage), and collect human annotations for the paper.

### 1.2 User roles

| Role | What they do in the app |
| --- | --- |
| **Student** | Chooses a textbook and chapter scope, asks questions, reads answers and citations, sends deferred questions to a teacher, gives feedback |
| **Teacher** | Uploads or imports textbooks, answers deferred and flagged questions, sees common misconceptions |
| **Researcher** | Manages system configurations, imports datasets, runs experiments, inspects traces, compares results, creates annotation tasks |
| **Annotator** | Labels items in assigned annotation tasks (false-premise validation, out-of-syllabus checks, claim support, blind response ratings) |
| **Admin** | Manages users through the built-in Django admin and monitors system health |

### 1.3 What the app is not

- **The paper's numbers do not depend on the UI.** Experiments run as background jobs and can also run from a management command without the UI. The UI is a window into the same database.
- **Not a production platform.** No payments, no multi-school tenancy, no mobile app, no WebSockets in the first version.
- **No custom user-management screens.** User CRUD uses the built-in Django admin, which saves about a week.

---

## 2. Guiding principles

1. **Contract first.** Agree the pipeline input, output and trace format (section 6) on day 1–2. Frontend, backend and ML work can then proceed in parallel.
2. **Mock before real.** A mock pipeline returns realistic responses for all three outcomes. The whole app can be built and demoed before any GPU code exists.
3. **Real retrieval early.** Retrieval (BM25 + a dense half) runs on CPU, so it can replace the mock retrieval step in Phase 4. Only the LLM and verifier steps stay mocked until Phase 8. *As built:* the dense half is a hashing-trick cosine over token vectors rather than embeddings, because the laptop has no room for a torch stack; FAISS and real embeddings arrive in Phase 8 behind the same interface.
4. **One GPU, one queue.** The laptop GPU can serve only one LLM job at a time. All tutor questions and experiment items go through one worker with concurrency 1.
5. **Keep the research core free of Django.** The pipeline lives in a plain Python package (`edutriage_core`). The same code runs from Django, from batch scripts and from notebooks.
6. **Research-critical features first.** Features the paper needs (inspector, experiment runner, annotation) come before nice-to-have features (insights dashboards, PDF auto-parsing).

---

## 3. Architecture

### 3.1 Components

```text
 ┌──────────────────────────┐        HTTPS/JSON         ┌──────────────────────────────┐
 │  React app (Vite)        │ ───────────────────────▶  │  Django + DRF API            │
 │  student / teacher /     │ ◀───────────────────────  │  auth, curriculum, tutor,    │
 │  researcher / annotator  │    poll run status        │  research, annotation        │
 └──────────────────────────┘                           └──────────────┬───────────────┘
                                                                        │ enqueue job
                                                                        ▼
                         ┌────────────────────┐         ┌──────────────────────────────┐
                         │  PostgreSQL        │ ◀──────▶│  Huey worker (1 thread)      │
                         │  (all app data,    │  trace  │  runs the pipeline via the   │
                         │   traces, results) │  steps  │  pipeline adapter            │
                         └────────────────────┘         └──────────────┬───────────────┘
                                                                        │ calls
                                                                        ▼
                                            ┌──────────────────────────────────────────┐
                                            │  edutriage_core (plain Python package)    │
                                            │  mock pipeline · retrieval · verifiers ·  │
                                            │  triage · gate · baselines · metrics      │
                                            └──────────────┬───────────────────────────┘
                                                           │ HTTP (OpenAI-compatible)
                                                           ▼
                                            ┌──────────────────────────────────────────┐
                                            │  llama.cpp llama-server (GPU, 4 GB)       │
                                            │  Qwen2.5-3B-Instruct Q4_K_M               │
                                            └──────────────────────────────────────────┘
```

### 3.2 Processes running on the laptop

| Process | Needed from | Uses | Notes |
| --- | --- | --- | --- |
| PostgreSQL service | Phase 0 | CPU, ~150–300 MB RAM | Native Windows service that starts automatically; holds all app data |
| Django API server | Phase 1 | CPU, ~200 MB RAM | Development server locally; `waitress` for a LAN demo, because gunicorn does not run on Windows |
| Huey worker | Phase 3 | CPU (+ GPU through llama-server) | Exactly one worker thread |
| Vite dev server | Phase 2 | CPU, ~300 MB RAM | Use a production build plus a static server when RAM is tight |
| llama-server | Phase 8 | GPU (~2.6 GB VRAM) | Started separately. Switching models means restarting it |

### 3.3 Lifecycle of a student question

1. The student submits a question with a scope (textbook, chapters 1 to N).
2. The API creates a `Question` and a `PipelineRun` with status **queued**, enqueues a job, and returns **202 Accepted** with the run ID.
3. The frontend polls the run endpoint about once per second and shows a progress stepper.
4. The worker picks up the job, sets status **running**, and calls the pipeline. The pipeline reports each stage through a "trace sink", which writes `TraceStep` rows as they happen.
5. When the pipeline finishes, the worker saves the `Response` and its `Citation` rows, sets status **succeeded**, and records cost statistics.
6. The frontend stops polling and renders the answer card for the outcome: answered, premise corrected or deferred.
7. Deferred responses can be sent to a teacher, which creates a `TeacherReview`.

---

## 4. Tech stack and key decisions

| Area | Choice | Why |
| --- | --- | --- |
| Frontend build | Vite + React + TypeScript | Fast dev server; TypeScript catches API contract mistakes |
| Routing | React Router (data router) | Standard, supports per-role route guards |
| Server state | TanStack Query | Caching, polling (`refetchInterval`) and retries built in, which suits polling run status |
| UI library | Tailwind CSS v4 + Radix UI primitives, with our own shadcn-style components; Geist and Geist Mono fonts; lucide icons; sonner toasts | Vercel-style professional look; accessible primitives (dialogs, menus, selects, tabs); full control over the design tokens, light and dark themes |
| Forms | React Hook Form + Zod | Validation with little re-rendering |
| Charts | Recharts | Risk–coverage curves, bar charts, metric trends |
| API types | Hand-written TypeScript types in `frontend/src/api/types.ts`, treated as the **contract of record**; the backend's OpenAPI schema documents the same shapes and is validated in CI-style commands. `openapi-typescript` generation was never wired up — see ADR 0001, D1 | One canonical vocabulary. Generating the types from the schema would have meant rewriting the whole frontend type surface for no user-visible gain |
| API mocking (frontend) | MSW (Mock Service Worker) | The frontend can start before backend endpoints exist |
| Backend framework | Django 5.2 LTS + DRF | Long-term support, admin panel, ORM, team familiarity |
| Auth | SimpleJWT (access + refresh tokens) | Standard for a React SPA with DRF |
| API docs | drf-spectacular (OpenAPI 3, Swagger UI) | Source of truth for the frontend types |
| Filtering | django-filter | Result tables need filtering by slice, outcome and correctness |
| Background jobs | **Huey**, one thread worker. Its queue file is a small SQLite file in `data/` that holds only pending job messages; all app data lives in PostgreSQL | Works on Windows without Redis or Docker. Celery's default worker pool does not support Windows, and Docker Desktop costs ~2 GB of the 8 GB of RAM |
| Live updates | Polling every 1 s | Simple and reliable. SSE or WebSockets can come later if needed |
| Database | **PostgreSQL 17 or 18**, native Windows install (no Docker), with `django.contrib.postgres` enabled | Safe concurrent writes from the worker and the API, JSONB for trace signals and metrics, `pg_dump` backups, direct SQL access for analysis notebooks |
| Database driver | psycopg 3 (binary package) | The current PostgreSQL driver supported by Django 5.2 |
| Vector search | FAISS index files on disk (pgvector optional, not needed) | Fast and reproducible for experiments; pgvector is awkward to install on Windows |
| Config | django-environ with a `.env` file | Secrets and paths out of the code |
| LLM serving | llama.cpp `llama-server` (prebuilt Windows CUDA binary) | OpenAI-compatible API, JSON-schema constrained output, log-probabilities, fits 4 GB |
| Python | 3.11 virtual environment | Best wheel support for the ML libraries in Phase 8 (the current machine has 3.13 with CPU-only PyTorch) |
| Tests | pytest-django + factory_boy (backend); Vitest + React Testing Library + MSW (frontend); Playwright for a few end-to-end flows | Light but enough to protect the demo |
| Code style | Ruff (lint + format) for Python; ESLint + Prettier for TypeScript; pre-commit hooks | One command formats everything |

> **Tip:** move the repository to a path without spaces, for example `M:\edutriage`. Some build tools and CUDA binaries handle spaces in paths badly (the current folder is `Research Only Conference\team sadia`).

---

## 5. Repository layout

One repository with three top-level parts: the backend, the frontend and the research core.

```text
edutriage/
├── backend/
│   ├── config/                 settings (base, dev, prod), root URLs, WSGI/ASGI
│   ├── apps/
│   │   ├── accounts/           custom user, roles, auth endpoints
│   │   ├── curriculum/         subjects, textbooks, chapters, lessons, chunks, glossary, corpus versions
│   │   ├── tutor/              conversations, questions, pipeline runs, trace steps, responses, citations, feedback, teacher reviews
│   │   ├── research/           system configs, datasets, items, experiments, results, metrics, calibrations, triage models
│   │   ├── annotation/         tasks, items, assignments, annotations, agreement
│   │   └── system/             health checks, queue status
│   ├── pipeline_adapter/       Django side of the contract: job functions, trace sink, system registry
│   └── manage.py
├── edutriage_core/             pure Python, no Django imports
│   ├── contract/               input / output / trace schemas (the pipeline contract)
│   ├── mock/                   mock pipeline with scripted scenarios
│   ├── retrieval/              chunking, BM25, dense index, fusion, curriculum gating
│   ├── generation/             llama-server client, prompts, JSON schemas
│   ├── verification/           claim support, answer support, premise check, scope check
│   ├── triage/                 signal extraction, triage policy loading
│   ├── gate/                   conformal calibration and release decision
│   ├── baselines/              B1–B9 control logic
│   └── metrics/                accuracy, harmful rate, coverage, AURC, bootstrap CIs
├── frontend/
│   └── src/
│       ├── app/                router, providers, theme, role guards
│       ├── api/                generated types, HTTP client, query keys
│       ├── features/
│       │   ├── auth/
│       │   ├── tutor/
│       │   ├── curriculum/
│       │   ├── teacher/
│       │   ├── research/       inspector, playground, systems, datasets, experiments, compare
│       │   ├── annotation/
│       │   └── admin/
│       ├── components/         shared UI (status badges, citation chips, data tables, empty states)
│       └── utils/
├── data/                       git-ignored: raw datasets, indexes, model files, Huey DB
├── docs/                       API contract notes, annotation guidelines, ADRs
├── scripts/                    helper scripts (start llama-server, backups)
├── .env.example
└── README.md
```

---

## 6. The pipeline contract

This is the most important agreement in the project. The mock pipeline, the real EduTriage pipeline and every baseline (B1–B9) must accept the same input and return the same output. The UI then never needs to know which one ran.

Write the contract as typed schemas in `edutriage_core/contract/` during Phase 0, with JSON examples in `docs/`. Freeze it before Phase 3. Any later change needs agreement from all three tracks: backend, frontend and ML.

> **Amendment v1.3 (20 October 2026).** The contract was amended once, after the backend was aligned with the frontend. `PipelineInput` gained a `documents: list[Document]` field, so the retrievable text travels *with* the input and the pipeline never has to import Django. The caller applies the learner scope and excludes the held-out lessons before handing the documents over. Full text, rationale and JSON example: `edutriage/docs/contract/pipeline-contract-v1.3.md`. The ML track has not started, so it signs off on this amendment when Phase 8 adds the real pipeline.

### 6.1 Pipeline input

| Field | Meaning |
| --- | --- |
| `run_id` | ID of the `PipelineRun`; used when writing trace steps |
| `question` | The student's question text |
| `scope.textbook_id` | Textbook the student is studying |
| `scope.max_chapter` | Last chapter the student has studied (the learner scope) |
| `system.key` | Which system to run: `mock`, `edutriage`, `B1` … `B9`, or an ablation key |
| `system.params` | Settings such as the repair budget B, the risk target α, the verifier choice and top-k |
| `corpus_version_id` | Which index snapshot to search (needed for reproducible experiments and held-out lessons) |
| `options` (optional) | Answer options for dataset items, used only for scoring, never shown to the pipeline as hints |
| `documents` (contract v1.3) | The retrievable chunks, already filtered to the learner scope with the held-out lessons removed. The pipeline searches this list instead of reading the database |

### 6.2 Pipeline output

| Field | Meaning |
| --- | --- |
| `outcome` | `answered`, `premise_corrected` or `deferred` |
| `short_answer` | One-line answer (empty when deferred) |
| `explanation` | 2–4 sentences, each with a list of citations (`chunk_id`, `support_score`) |
| `premise.statement` | The false assumption found in the question (only when premise corrected) |
| `premise.correction` | The textbook-correct fact, with its citation |
| `deferral.reason` | `out_of_syllabus`, `low_reliability` or `budget_exhausted` |
| `deferral.nearest_lesson_id` | Closest textbook section to point the student to |
| `reliability_score` | Final score r used by the release gate |
| `gate_threshold` | Calibrated threshold λ̂ that was applied |
| `released` | Whether the gate released the answer (false means it was converted to a deferral) |
| `failure_type` | The last failure type the triage policy diagnosed (empty if the first draft was accepted) |
| `cost` | LLM calls, prompt tokens, generated tokens, total latency, latency per stage, peak VRAM |
| `error` | Present only if the run failed; contains a code and a message |

### 6.3 Trace step (one per pipeline stage)

| Field | Meaning |
| --- | --- |
| `order` | Position in the run (1, 2, 3 …) |
| `stage` | `retrieve`, `premise_check`, `draft`, `verify`, `triage`, `action`, `gate`, `output` |
| `action` | For `action` steps: `re_retrieve`, `reground`, `decompose`, `repair_claims`, `correct_premise`, `rescope`, `defer` |
| `round` | Repair round number (0 for the first pass) |
| `started_at`, `duration_ms` | Timing |
| `summary` | One human-readable sentence, e.g. "Retrieved 5 chunks from Chapter 3 (top score 0.82)" |
| `signals` | Name–value pairs, e.g. rerank score, claim support, out-of-scope term ratio (OSR), contradiction probability |
| `decision` | For triage: chosen action plus class probabilities. For the gate: r, λ̂, released |
| `payload` | Truncated details (retrieved chunk IDs, draft text) for the inspector |

### 6.4 Mock pipeline behaviour

The mock must exercise every UI state, so it follows scripted scenarios:

| Trigger | Scenario | Simulated duration |
| --- | --- | --- |
| Question contains a known misconception phrase, e.g. "Moon make its own light" | Premise corrected, 1 repair round | ~8 s |
| Question mentions a topic absent from the textbook | Deferred (out of syllabus) with a nearest lesson | ~5 s |
| Question contains the word "fail" (test hook) | Run fails with an error | ~2 s |
| Anything else | Answered; randomly accepted on the first draft or after one repair action | 4–12 s |

The mock uses real chunks from the database once curriculum import exists (Phase 4), so citations open real textbook text. It is seeded for reproducibility.

---

## 7. Backend plan (Django + DRF)

### 7.1 Apps and responsibilities

| App | Responsibility |
| --- | --- |
| `accounts` | Custom user model with role, grade and institution; registration; JWT login and refresh; current-user endpoint |
| `curriculum` | Textbooks and their structure; text chunks; glossary; corpus versions and index builds; ingestion jobs |
| `tutor` | Conversations, questions, pipeline runs, trace steps, responses, citations, student feedback, teacher reviews |
| `research` | System configurations, datasets and items, experiments, item results, metric snapshots, gate calibrations, triage model registry |
| `annotation` | Annotation tasks, items, assignments, annotations, agreement statistics, exports |
| `system` | Health checks (database, worker, LLM server, GPU memory) and queue status |
| `pipeline_adapter` (package, not an app) | Job functions for the queue, the trace sink, and the registry that maps a system key to a pipeline from `edutriage_core` |

### 7.2 Data model

Shown as fields and relations only. "FK" means a foreign key.

#### accounts

| Model | Key fields |
| --- | --- |
| **User** (extends Django's user) | role (student / teacher / researcher / annotator / admin), display name, grade level (optional), institution (optional) |
| **Classroom** (optional, *Could*) | name, teacher FK, textbook FK, students (many-to-many) |

#### curriculum

| Model | Key fields |
| --- | --- |
| **Subject** | name, code |
| **Textbook** | subject FK, title, grade level, source (TQA / OpenBookQA / SciQ / local), licence note, uploaded file, status (uploaded / processing / ready / failed), created by |
| **Chapter** | textbook FK, number, title, order |
| **Lesson** | chapter FK, title, order |
| **Chunk** | lesson FK, order, text, word count, page (optional), metadata |
| **GlossaryTerm** | textbook FK, term, definition, lesson FK (optional) |
| **CorpusVersion** | name, textbooks (many-to-many), held-out lessons (many-to-many), index path on disk, status, built at, embedding model name, chunking settings |
| **IngestionJob** | textbook FK, status, progress percent, log text, started at, finished at |

`CorpusVersion` matters for the research: the out-of-syllabus slice (S4) needs an index with 10% of TQA lessons held out. Every experiment records which corpus version it used.

#### tutor

| Model | Key fields |
| --- | --- |
| **Conversation** | student FK, textbook FK, scope max chapter FK, created at |
| **Question** | conversation FK, text, created at |
| **PipelineRun** (UUID key) | question FK (empty for experiment items), system config FK, corpus version FK, status (queued / running / succeeded / failed / cancelled), queued at, started at, finished at, latency ms, LLM calls, tokens in, tokens out, peak VRAM MB, error code, error message, model name |
| **TraceStep** | run FK, order, stage, action, round, started at, duration ms, summary, signals (JSON), decision (JSON), payload (JSON, truncated) |
| **Response** | run FK (one-to-one), outcome, short answer, explanation sentences (JSON), premise statement, premise correction, deferral reason, nearest lesson FK, reliability score, gate threshold, released, failure type |
| **Citation** | response FK, sentence index, chunk FK, support score |
| **Feedback** | response FK, user FK, helpful (yes/no), flag reason, comment, created at |
| **TeacherReview** | response FK, requested by FK, assigned teacher FK (optional), status (open / answered / dismissed), teacher answer, created at, resolved at |

#### research

| Model | Key fields |
| --- | --- |
| **SystemConfig** | key (e.g. `B3`, `B9`, `edutriage`, `abl_no_premise`), name, description, pipeline class path, parameters (JSON: budget B, α, verifier, top-k, generator model), is baseline, is active |
| **Dataset** | name, slice (S1–S5), source, split (train / calibration / dev / test), corpus version FK, item count, licence note |
| **DatasetItem** | dataset FK, external ID, question, options (JSON), gold answer, gold option, lesson FK (optional), scope max chapter FK, is answerable, has false premise, false-premise statement, metadata |
| **Experiment** (UUID key) | name, system config FK, datasets (many-to-many), corpus version FK, generator model name, seed, status, items done, items total, started at, finished at, created by, notes |
| **ItemResult** | experiment FK, dataset item FK, pipeline run FK, predicted answer, outcome, is correct, is harmful, abstained, premise detected, OSR, latency ms, LLM calls, judge label, judge source (rule / NLI / LLM) |
| **MetricSnapshot** | experiment FK, metrics (JSON: accuracy, harmful rate, coverage, AURC, premise detection, abstention recall, mean latency, mean LLM calls, CIs), computed at |
| **GateCalibration** | system config FK, calibration dataset FK, α, λ̂, n, computed at, is active |
| **TriageModel** | version, training dataset FK, file path, cross-validation metrics (JSON), is active, created at |

#### annotation

| Model | Key fields |
| --- | --- |
| **AnnotationTask** | type (premise validation / OOS verification / claim support / response rating / judge validation), title, description, guidelines (Markdown), label schema (JSON: allowed labels or rating scales), blind, status, created by |
| **AnnotationItem** | task FK, payload (JSON: question, response, evidence), source dataset item FK (optional), source item result FK (optional), display order (randomised per annotator in blind mode) |
| **Assignment** | task FK, annotator FK, target count |
| **Annotation** | item FK, annotator FK, labels (JSON), comment, time spent ms, created at. One annotation per annotator per item |

### 7.3 API endpoints

All endpoints sit under `/api/v1/`. Lists are paginated (20 per page by default) and support filtering and ordering.

#### Auth and users

| Method | Path | Purpose | Who |
| --- | --- | --- | --- |
| POST | `auth/register/` | Create a student account | Public |
| POST | `auth/token/` | Log in (returns access + refresh tokens) | Public |
| POST | `auth/token/refresh/` | Get a new access token | Logged in |
| GET | `auth/me/` | Current user and role | Logged in |

#### Curriculum

| Method | Path | Purpose | Who |
| --- | --- | --- | --- |
| GET, POST | `textbooks/` | List or upload textbooks | Teacher, researcher |
| GET, PATCH | `textbooks/{id}/` | Textbook detail or edit | Teacher, researcher |
| POST | `textbooks/{id}/ingest/` | Start parsing and chunking | Teacher, researcher |
| GET | `textbooks/{id}/structure/` | Chapters and lessons tree (used by the scope selector) | All logged in |
| GET | `lessons/{id}/` | Lesson with its chunks | All logged in |
| GET | `chunks/{id}/` | One chunk with breadcrumb (opened from a citation) | All logged in |
| GET | `textbooks/{id}/glossary/` | Glossary terms | All logged in |
| GET | `textbooks/{id}/suggested-questions/` | Example questions shown on the Ask page (with a tag: direct, misconception, out-of-syllabus …) | All logged in |
| GET | `ingestion-jobs/{id}/` | Ingestion progress | Teacher, researcher |
| GET, POST | `corpus-versions/` | List or create corpus versions (with held-out lessons) | Researcher |
| POST | `corpus-versions/{id}/build-index/` | Build BM25 and dense indexes in the background | Researcher |

#### Tutor

| Method | Path | Purpose | Who |
| --- | --- | --- | --- |
| GET, POST | `conversations/` | List own conversations or start one (textbook + scope) | Student |
| GET | `conversations/{id}/` | Conversation with questions and responses | Owner |
| POST | `conversations/{id}/questions/` | Ask a question. Returns **202** with the run ID | Owner |
| GET | `runs/{id}/` | Run status, queue position and response when finished | Owner, researcher |
| GET | `runs/{id}/trace/` | All trace steps for the inspector | Owner (summary only), researcher (full) |
| POST | `runs/{id}/cancel/` | Cancel a queued or running job | Owner, researcher |
| POST | `responses/{id}/feedback/` | Helpful / not helpful / flag | Owner |
| POST | `responses/{id}/send-to-teacher/` | Create a teacher review from a deferral or flag | Owner |
| GET | `history/` | The current user's questions across conversations (filter by outcome, search) | Logged in |

#### Teacher

| Method | Path | Purpose | Who |
| --- | --- | --- | --- |
| GET | `reviews/` | Review queue (filter by status) | Teacher |
| PATCH | `reviews/{id}/` | Answer or dismiss | Teacher |
| GET | `insights/` | Totals, outcomes per day, most frequent corrected premises and out-of-syllabus topics (*Could*) | Teacher |

#### Research

| Method | Path | Purpose | Who |
| --- | --- | --- | --- |
| GET, POST | `systems/` | List or add system configurations | Researcher |
| GET, PATCH | `systems/{id}/` | View or edit a configuration | Researcher |
| POST | `playground/` | Run one question through several systems side by side (returns several run IDs) | Researcher |
| GET, POST | `datasets/` | List datasets or create one | Researcher |
| POST | `datasets/import/` | Import items from a JSONL or CSV file | Researcher |
| GET | `datasets/{id}/items/` | Browse items (filter by slice, answerable, false premise) | Researcher |
| GET, POST | `experiments/` | List or create experiments | Researcher |
| GET | `experiments/{id}/` | Status, progress and estimated time remaining | Researcher |
| POST | `experiments/{id}/start/` · `cancel/` · `resume/` | Control the run | Researcher |
| GET | `experiments/{id}/results/` | Per-item results (filter by slice, outcome, correct, harmful) | Researcher |
| GET | `experiments/{id}/metrics/` | Latest metric snapshot | Researcher |
| GET | `experiments/{id}/breakdown/` | Per-slice accuracy, harmful rate and deferral rate | Researcher |
| POST | `experiments/{id}/metrics/recompute/` | Recompute metrics, including bootstrap CIs, in the background | Researcher |
| GET | `experiments/compare/?ids=…` | Side-by-side metrics, risk–coverage data, failure-type counts | Researcher |
| GET | `experiments/{id}/export/` | CSV export of results | Researcher |
| GET, POST | `calibrations/` | List or run gate calibrations | Researcher |
| GET | `triage-models/` | Registered triage policy versions | Researcher |

#### Annotation

| Method | Path | Purpose | Who |
| --- | --- | --- | --- |
| GET, POST | `annotation-tasks/` | List own tasks or create a task | Annotator (own), researcher (all) |
| POST | `annotation-tasks/{id}/items/import/` | Fill a task from dataset items or experiment results | Researcher |
| GET | `annotation-tasks/{id}/next-item/` | Next unlabelled item for the current annotator | Annotator |
| POST | `annotation-items/{id}/annotations/` | Save a label | Annotator |
| GET | `annotation-tasks/{id}/progress/` | Progress per annotator | Researcher |
| GET | `annotation-tasks/{id}/agreement/` | Cohen's κ or Krippendorff's α | Researcher |
| GET | `annotation-tasks/{id}/export/` | CSV export | Researcher |

#### System

| Method | Path | Purpose | Who |
| --- | --- | --- | --- |
| GET | `system/health/` | Database, worker heartbeat, LLM server reachable, model loaded, free VRAM | Admin, researcher |
| GET | `system/queue/` | Jobs waiting and the job running now | Admin, researcher |

### 7.4 Background jobs

| Topic | Design |
| --- | --- |
| Queue | Huey with its small SQLite queue file in `data/` (job messages only); **one** worker thread, because there is one GPU. Job results, runs and traces are written to PostgreSQL |
| Database connections | Jobs use Huey's Django database-task helper so each job closes its PostgreSQL connection when it finishes; long experiment batches never hold one connection open for hours |
| Job types | Answer a question; build a corpus index; ingest a textbook; run an experiment batch; recompute metrics; calibrate the gate |
| Fairness | Experiments run as batches of about 20 items per job, so a student's question waits for at most one batch. Interactive questions also get a higher Huey priority (`QUESTION_PRIORITY = 100` against `EXPERIMENT_PRIORITY = 10`); `SqliteHuey` orders the task table by `priority desc, id asc`, so the priority is honoured |
| Resume | Each item result is saved as soon as it finishes. "Resume" skips items that already have a result |
| Cancel | A cancel flag on the run or experiment is checked between pipeline stages and between items |
| Timeouts | 120 s per question; the run is marked failed with a clear error code |
| Retries | One automatic retry only for "LLM server unreachable"; never for pipeline logic errors |
| Live progress | The trace sink writes one `TraceStep` per stage; the frontend polls `runs/{id}/`, which includes the latest stage and the queue position |
| Worker health | The worker writes a heartbeat timestamp every 10 s; the health endpoint reports "worker offline" if it is older than 30 s |

### 7.5 Permissions

| Capability | Student | Teacher | Researcher | Annotator | Admin |
| --- | :---: | :---: | :---: | :---: | :---: |
| Ask questions, see own history | ✓ | ✓ | ✓ | — | ✓ |
| See own run's simple progress | ✓ | ✓ | ✓ | — | ✓ |
| See full trace (signals, payloads) | — | — | ✓ | — | ✓ |
| Manage textbooks and corpus versions | — | ✓ | ✓ | — | ✓ |
| Answer teacher reviews | — | ✓ | — | — | ✓ |
| Systems, datasets, experiments, calibrations | — | — | ✓ | — | ✓ |
| Create annotation tasks, see agreement | — | — | ✓ | — | ✓ |
| Label assigned annotation items | — | ✓ (if assigned) | ✓ | ✓ | ✓ |
| Manage users (Django admin) | — | — | — | — | ✓ |

### 7.6 Configuration

Keep these settings in `.env`, with a `.env.example` committed to git:

- Django: secret key, debug flag, allowed hosts, CORS allowed origins
- PostgreSQL: database URL (host, port 5432, database `edutriage`, user `edutriage_app`, password), persistent connection age (about 60 s)
- JWT: access token lifetime (15 min), refresh token lifetime (7 days)
- Paths: data directory, media directory, index directory
- Pipeline: mode (`mock` or `real`), LLM server base URL, default system key, request timeout
- Throttling: questions per minute per student (protects the single GPU queue)

### 7.7 PostgreSQL setup and usage

| Topic | Plan |
| --- | --- |
| Version | PostgreSQL 17 or 18. Every team member installs the **same major version** so migrations and dumps behave identically |
| Install | Official EDB installer for Windows, running as a Windows service. Do not use Docker (RAM cost). Use the bundled pgAdmin, or DBeaver, to browse data |
| Encoding and time | Create the database with UTF-8 encoding (needed later for Bengali or other national-language textbooks); store all timestamps in UTC with Django's time-zone support on |
| Databases | `edutriage` for the app; the test runner creates and removes `test_edutriage` automatically |
| Roles | `edutriage_app`: owns the database and is used by Django and the worker. It needs the create-database permission so tests can build their test database. `edutriage_readonly`: read-only access for analysis notebooks and paper figures |
| Connections | API: persistent connections of about 60 s. Worker: closes its connection after each job (section 7.4). Set `max_connections` to about 30; the app needs fewer than 10 |
| Postgres features used | `django.contrib.postgres` for GIN indexes and full-text search. JSONB (Django JSON fields) for trace signals, triage decisions, metrics, label schemas and annotations. Full-text search powers the "search the textbook" box in the UI only; the research pipeline keeps its own BM25 index so experiments stay reproducible. The `pg_trgm` extension for fuzzy title search is optional |
| Indexes | PipelineRun (status, queued at); TraceStep (run, order); ItemResult (experiment, outcome, is correct, is harmful); DatasetItem (dataset, slice); unique Annotation (item, annotator); Chunk (lesson, order). Add a GIN index on TraceStep signals only if the inspector needs to filter by signal values |
| Expected size | The main experiments create roughly 200k–500k trace rows. Truncate trace payloads to about 2 KB each, so the database stays around 1 GB |
| Memory tuning for 8 GB RAM | shared_buffers 256 MB, work_mem 8 MB, effective_cache_size 1 GB, max_connections 30. PostgreSQL then uses about 150–300 MB |
| Backups | Nightly `pg_dump` in custom format to `data/backups/`, keeping the last 7. Take an extra dump before every major experiment run. Test one full restore with `pg_restore` during Phase 1, so the procedure is known before it is needed |
| Migrations | Never edit a migration that teammates have already applied. Data fixes go through management commands, not manual SQL. Squash migrations only once, before the first demo, if they become slow |
| Research access | Notebooks query results directly with the read-only role (pandas + SQL), so figures for the paper come straight from the experiment tables without CSV round trips |

### 7.8 Management commands

These let experiments run without the UI. They are also how you load data.

| Command | Purpose | Exists |
| --- | --- | --- |
| `seed_demo` | Create demo users for each role, the demo textbooks, corpus versions, system configurations and demo datasets | Yes |
| `run_huey` | The queue worker (one thread), with a heartbeat while it is idle | Yes |
| `run_experiment` | Run an experiment by ID or by system key + dataset, with resume support | Yes |
| `import_tqa` / `import_openbookqa` / `import_sciq` | Load the source corpora as textbooks, and their questions as dataset items | **No** — use `POST /datasets/import/` (JSONL/CSV) and the textbook uploader instead |
| `import_edurel` | Load prepared EduRel slices (S3 false-premise and S4 out-of-syllabus) from JSONL | **No** — the same JSONL import endpoint covers it |
| `build_index` | Build BM25 and dense indexes for a corpus version | **No** — `POST /corpus-versions/{id}/build-index/` does it in the worker |
| `calibrate_gate` | Compute λ̂ for a system on the calibration split | **No** — `POST /calibrations/` does it |
| `register_triage_model` | Register a trained triage policy file and its CV metrics | **No** — Phase 8 |
| `export_results` | Export results and metrics to CSV for the paper | **No** — `GET /experiments/{id}/export/` does it |

### 7.9 Backend testing

- **Database:** tests run against PostgreSQL, not SQLite, so JSONB queries and constraints behave exactly as in the app. Reuse the test database between runs to keep the suite fast.
- **Models and serializers:** factories for every model; validation rules (e.g. a premise-corrected response must have a premise statement).
- **Permissions:** one test per row of the permission matrix.
- **API flows:** ask a question → 202 → run succeeds (Huey in immediate mode) → response has citations.
- **Contract tests:** the mock pipeline, and later the real pipeline and every baseline, must produce output that validates against the contract schema. Run this on a few fixed questions.
- **Experiment runner:** resume skips finished items; cancel stops between items; metrics match a hand-computed small example.

---

## 8. Frontend plan (React)

### 8.1 Pages and routes

| Route | Role | Purpose | Phase | Priority |
| --- | --- | --- | --- | --- |
| `/login`, `/register` | Public | Sign in, create a student account | 2 | MVP |
| `/ask` | Student | Pick a textbook and chapter scope, then ask | 3 | MVP |
| `/ask/:conversationId` | Student | Continue a conversation; answer cards with citations | 3 | MVP |
| `/history` | Student | Past questions with outcome badges | 3 | Should |
| `/textbooks` | Teacher, researcher | List, upload, import; ingestion status | 4 | MVP |
| `/textbooks/:id` | Teacher, researcher | Chapters → lessons → chunks; glossary | 4 | MVP |
| `/corpus-versions` | Researcher | Create versions, choose held-out lessons, build indexes | 4 | MVP |
| `/reviews` | Teacher | Queue of deferred and flagged questions; answer or dismiss | 5 | Should |
| `/insights` | Teacher | Common misconceptions and out-of-syllabus topics | 5 | Could |
| `/research/inspector/:runId` | Researcher | Step-by-step trace of one run | 6 | MVP |
| `/research/playground` | Researcher | One question through several systems side by side | 6 | Should |
| `/research/systems` | Researcher | System configurations | 6 | MVP |
| `/research/datasets`, `/research/datasets/:id` | Researcher | EduRel slices and their items | 6 | MVP |
| `/research/experiments`, `/new`, `/:id` | Researcher | Create, monitor and read experiment results | 6 | MVP |
| `/research/compare` | Researcher | Compare experiments: metrics, risk–coverage, failure types | 6 | Should |
| `/annotate` | Annotator | My tasks and progress | 7 | MVP |
| `/annotate/:taskId` | Annotator | Labelling workspace | 7 | MVP |
| `/research/annotation/:taskId` | Researcher | Task setup, progress, agreement, export | 7 | MVP |
| `/admin/system` | Admin, researcher | Health of the database, worker, LLM server and queue | 5 | Should |

### 8.2 Navigation by role

- **Student:** Ask · History
- **Teacher:** Textbooks · Reviews · Insights · Ask (to try the tutor)
- **Researcher:** Experiments · Datasets · Systems · Playground · Corpus · Annotation · Textbooks · System health
- **Annotator:** Annotate

After login, redirect to the role's home page. Route guards block pages the role cannot use and show a "no access" page.

### 8.3 Key screens in detail

#### Ask (student)

- A scope selector (textbook → "studied up to chapter N") stays visible above the conversation.
- While waiting, a stepper shows: Searching your textbook → Checking the question → Writing an answer → Checking the answer → Fixing problems (round k) → Final check. It is driven by the latest trace stage. When queued, show "You are number 2 in line".
- The answer card has three layouts:
  - **Answered:** a "Checked against your textbook" badge, the short answer in large text, explanation sentences with small citation chips.
  - **Misconception corrected:** first "Your question assumes *X*", then "Your textbook says *Y*" with a citation, then the answer to the corrected question.
  - **Not in your textbook:** an explanation, a link to the nearest lesson, and a "Send to my teacher" button.
- Clicking a citation chip opens a side drawer with the chunk text, its breadcrumb (Textbook › Chapter › Lesson) and the support score.
- Feedback buttons (helpful / not helpful / flag) sit under each card.

#### Pipeline inspector (researcher)

- A header with the system, model, corpus version, outcome and total cost (LLM calls, tokens, latency, peak VRAM).
- A vertical timeline of trace steps with durations. Each step expands to its signals table and truncated payload.
- The triage step shows a bar chart of class probabilities and the chosen action.
- The gate step shows a meter of r against λ̂ and whether the answer was released.
- This screen supplies example traces for the paper's figures and qualitative analysis.

#### Experiment detail (researcher)

- Status, progress bar and estimated time remaining.
- Metric cards: accuracy, harmful-response rate, coverage, AURC, premise detection, abstention recall, mean latency, mean LLM calls.
- A results table with filters (slice, outcome, correct, harmful). Clicking a row opens the inspector for that item's run.
- Buttons for Start, Cancel, Resume, Recompute metrics and Export CSV.

#### Compare (researcher)

- Choose 2–6 experiments, then see a metrics table with differences and confidence intervals.
- Charts: risk–coverage curves (one line per system), failure-type distribution (stacked bars), and per-slice accuracy (grouped bars).

#### Annotation workspace (annotator)

- The item on the left (question, response, evidence) and the labelling controls on the right, built from the task's label schema.
- Keyboard shortcuts: 1–5 to choose a rating or label, Enter to save and go to the next item, S to skip, G to open the guidelines.
- Blind mode hides system names and shuffles item order per annotator.
- A progress bar ("37 of 150") and time tracking per item, saved with each label.

### 8.4 Shared components

Status badge (run, experiment and ingestion states), outcome badge, citation chip, evidence drawer, progress stepper, trace timeline, signals table, metric card, table and pagination components, risk–coverage chart, empty state, error panel, confirm dialog, scope selector, file upload with progress.

### 8.5 Data fetching and state

- **Server state:** TanStack Query for everything that comes from the API. A run's status query polls every 1 s and stops when the status is final. An experiment's progress polls every 5 s while running.
- **Auth state:** a small context holds the current user. The access token is kept in memory and the refresh token in local storage. Refresh on a 401 response, then retry once. This is acceptable for local research use; if the app is ever deployed publicly, move the refresh token to an httpOnly cookie.
- **Form state:** React Hook Form with Zod schemas; show server validation errors next to their fields.
- **API types:** regenerate TypeScript types from the backend's OpenAPI schema whenever the API changes. Add an npm script for this.
- **Before the backend is ready:** MSW handlers return contract-shaped fake data, so frontend Phases 2–3 can start on day 1.

### 8.6 UX and accessibility

- Every list has a loading skeleton, an empty state and an error state with a retry button.
- Keyboard focus is visible and every control has a label; colour is never the only signal (outcome badges also carry an icon and text).
- Student-facing text uses plain language. Researcher views can show raw signal names.
- The layout works on a laptop screen and stays usable on a phone (the student pages at least).

### 8.7 Frontend testing

- **Component tests** (Vitest + React Testing Library + MSW): answer card in all three layouts, scope selector, annotation workspace shortcuts, route guards.
- **End-to-end tests** (Playwright, 3–4 flows): student asks and sees an answer; researcher starts an experiment and opens a result in the inspector; annotator labels three items; teacher answers a review.

---

## 9. Phased build plan

Priority labels: **MVP** = needed for the demo or the paper · **Should** = valuable, build if on schedule · **Could** = only if time remains.

### Phase 0 — Project setup (2–3 days)

**Goal:** everyone can run an empty backend and frontend, and the contract is agreed.

- [x] Create the git repository with the layout from section 5 — **done**, except that the repository lives at `M:\Research Only Conference\team sadia`, a path *with* spaces; the setup README warns about this (§4 tip). The `.env.example` templates live in `backend/` and `frontend/` rather than at the repository root
- [x] Python 3.13 virtual environment (3.11+ supported); Node LTS; `.env.example`; README with setup steps (`backend/README.md`)
- [x] Install PostgreSQL (same major version on every machine); apply the memory settings from section 7.7; create the `edutriage` database (UTF-8) and the `edutriage_app` and `edutriage_readonly` roles; document these steps in the README
- [ ] Ruff, ESLint, Prettier and pre-commit hooks — **partly done**: Ruff (lint + format) is configured and enforced for the backend (`backend/pyproject.toml`). ESLint, Prettier and the pre-commit hooks are **not** set up; the frontend currently relies on `tsc -b` for type checking and `vite build` for the build
- [x] Write the pipeline contract (section 6) as schemas plus JSON examples in `docs/` — **done**: typed schemas in `edutriage_core/contract/`, the JSON example and the v1.3 amendment in `edutriage/docs/contract/pipeline-contract-v1.3.md`. The backend and frontend tracks signed off; the ML track signs off when Phase 8 adds the real pipeline
- [x] Agree branch naming, the PR checklist and the definition of done (section 13)

**Done when:** a new team member can clone the repository, connect to their local PostgreSQL database, and start both servers in under 30 minutes following the README.

### Phase 1 — Backend foundation (1 week) · MVP

**Goal:** authenticated API with roles, curriculum models and API docs.

- [x] Django project with split settings (base, dev, prod) and django-environ
- [x] Connect Django to PostgreSQL through psycopg 3; enable `django.contrib.postgres`; persistent connections for the API
- [x] Custom user model with roles **before the first migration**
- [x] SimpleJWT login, refresh and current-user endpoints; registration for students
- [x] CORS for the Vite dev server; DRF defaults (pagination, filtering, error format, throttling)
- [x] drf-spectacular schema and Swagger UI
- [x] Curriculum models and Django admin screens
- [x] Role-based permission classes
- [x] `seed_demo` command
- [x] System health endpoint (database only for now)
- [x] Nightly `pg_dump` backup script, and one tested restore with `pg_restore`
- [x] Tests for auth, permissions and curriculum endpoints, running against PostgreSQL

**Done when:** Swagger UI lists the auth and curriculum endpoints, the demo users can log in, the tests pass on PostgreSQL, and a backup has been restored successfully once.

### Phase 2 — Frontend foundation (1 week, in parallel with Phase 1) · MVP

**Goal:** a navigable app shell with working login.

- [x] Vite + React + TypeScript project; Tailwind design tokens (light and dark); app layout with a role-based sidebar
- [x] React Router with route guards and role home pages
- [x] HTTP client with token refresh; TanStack Query provider
- [x] API types and MSW mocks — **done, with a correction**: the types in `frontend/src/api/types.ts` are hand-written and are the contract of record, not generated from the OpenAPI schema (ADR 0001, D1). The MSW mock implements the same shapes
- [x] Login and register pages with validation
- [x] Shared components: status badge, empty state, error panel, data table wrapper

**Done when:** each demo user logs in, lands on their role's home page, and is blocked from other roles' pages.

### Phase 3 — Tutor flow with the mock pipeline (1 week) · MVP

**Goal:** the full student experience works end to end, without any GPU.

- [x] Backend: tutor models; mock pipeline in `edutriage_core/mock`; pipeline adapter and trace sink
- [x] Backend: Huey set up with one worker; question job; run status endpoint with queue position; cancel
- [x] Backend: conversations, questions, runs, trace, feedback and send-to-teacher endpoints
- [x] Frontend: scope selector, Ask page, progress stepper, answer card (3 layouts), evidence drawer, feedback
- [x] Frontend: History page (*Should*)
- [x] Contract test for the mock pipeline; Playwright flow "student asks a question" — `backend/tests/test_contract_tutor.py` and `frontend/e2e/student-flow.spec.ts` (login → ask → citation → evidence drawer)

**Done when:** a student can trigger all three outcomes plus a failure, watch live progress, and open citations.

### Phase 4 — Curriculum import and real retrieval (4–5 days) · MVP

**Goal:** real textbook content and real (CPU) retrieval.

- [ ] Importers for TQA, OpenBookQA and SciQ (textbooks + dataset items) — **not done**. The importer that exists is `POST /datasets/import/` (JSONL/CSV) and the textbook uploader (`.txt`/`.md`); the three source-corpus importers are still missing
- [x] Chunking (~150 words) and ingestion job with progress — **done** for chunking and the job; *glossary import is not part of ingestion*, the glossary terms come from the seed data
- [x] Corpus versions with held-out lessons; background index build (BM25 + dense, CPU) — **done**. The dense half is a pure-Python hashing-trick cosine: no numpy, no FAISS, no whoosh. The artifact at `data/index/corpus_{id}.json` carries a corpus fingerprint, so a stale artifact is rejected and the corpus is searched on the fly instead
- [x] Replace the mock's retrieval step with real retrieval from `edutriage_core/retrieval`; keep LLM steps mocked
- [x] Frontend: textbooks list and detail, ingestion progress, corpus versions page
- [ ] Upload of local textbooks as plain text or DOCX with manual chapter mapping (*Should*); automatic PDF chapter detection (*Could*) — **partly done**: plain-text upload (`.txt`/`.md`) with automatic chapter mapping works. DOCX and PDF are rejected with a clear message, because parsing them is out of scope for this phase

**Done when:** TQA is imported, an index is built, and mock answers cite chunks found by real retrieval.

### Phase 5 — Teacher features and system health (3–4 days) · Should

- [x] Teacher review queue: list, answer, dismiss; students see the teacher's answer under the deferred card
- [x] System health page: database, worker heartbeat, LLM server status (shows "not started" until Phase 8), queue
- [x] Insights: top corrected misconceptions and top out-of-syllabus topics (*Could*) — `GET /insights/`

**Done when:** a deferred question can be sent to a teacher, answered, and the answer appears to the student.

### Phase 6 — Research tooling (1 week) · MVP

**Goal:** run and analyse experiments from the UI, using the mock pipeline to prove the plumbing.

- [x] System configs for mock, B1–B9, EduTriage and the ablation variants (real pipelines plug in during Phase 8) — **partly done**: `seed_demo` registers `mock` plus `B1`–`B9`. The `edutriage` key and the ablation variants arrive with the real pipelines in Phase 8; asking for a key with no registered pipeline returns a clear `400`
- [x] Dataset import (JSONL/CSV) and item browser
- [x] Experiment runner: batched jobs, progress, resume, cancel, per-item results
- [x] Metrics module in `edutriage_core/metrics` (accuracy, harmful rate, coverage, AURC, premise detection, abstention recall, cost); background bootstrap CIs
- [x] Frontend: experiments list, create form, detail page, results table, metric cards, CSV export
- [x] Frontend: pipeline inspector · MVP
- [x] Frontend: compare page with risk–coverage and failure-type charts (*Should*); playground (*Should*)
- [ ] `run_experiment` and `export_results` commands — **partly done**: `run_experiment` exists (`manage.py run_experiment`); results are exported to CSV through `GET /experiments/{id}/export/`, but a separate `export_results` command is still missing

**Done when:** a 100-item mock experiment runs, can be cancelled and resumed, shows metrics, and every result row opens in the inspector.

### Phase 7 — Annotation tools (4–5 days) · MVP

**Goal:** human labelling for the paper, done in the app.

> **Schedule note:** the research plan needs the **false-premise validation** and **out-of-syllabus verification** task types in research week 3, when the EduRel slices are built. Build those two task types first. Response rating and judge validation can follow, since they are needed only in research week 10.

- [x] Task types and label schemas: premise validation, OOS verification, claim support, response rating, judge validation
- [x] Fill tasks from dataset items or experiment results; assignments
- [x] Annotation workspace with keyboard shortcuts, blind mode, guidelines drawer, time tracking
- [x] Agreement (Cohen's κ for two annotators, Krippendorff's α for more) and CSV export
- [x] Researcher task page with progress per annotator

**Done when:** two annotators can label the same 20 items and the agreement score appears.

### Phase 8 — Real EduTriage pipeline (runs with research weeks 4–6) · MVP

**Goal:** replace the mock with the real pipeline and baselines, without UI changes.

- [x] llama-server start script, health check and model-name reporting — `scripts\start_llama_server.cmd`; strict runs attest the served GGUF
- [x] Generator client with JSON-schema constrained output and log-probabilities
- [x] Verifiers (claim support, answer support), premise check, scope check — weights still downloading (see `docs/research-preparation-status.md`)
- [x] Triage policy loading (`TriageModel` registry) and conformal gate (`GateCalibration`)
- [x] Repair actions and the control loop with budget B; the ten §7.2 ablations are registered systems
- [x] Baselines B1–B9 in `edutriage_core/baselines`, each passing the contract test (against the stub server)
- [ ] Switch the pipeline mode setting to `real`; real signals appear in the inspector — needs the GPU server running
- [x] Measure tokens/s, VRAM and latency on the laptop and show them on the health page — measured by `pilot_generator` on 22 Oct 2026 (about 54 tokens/s, 1.8 s per draft, 2.5 GB VRAM); the health page's "Measured performance" panel shows the newest pilot next to the proposal's estimates, plus the last 20 real runs (Phase 9 guide)

**Done when:** a student question runs through the real EduTriage pipeline on the GPU, and the inspector shows real signals, triage decisions and the gate score.

### Phase 9 — Experiments, hardening and demo (research weeks 7–12)

The build work and the run order are in [`edutriage/docs/phase-9-implementation-guide.md`](edutriage/docs/phase-9-implementation-guide.md).

- [ ] Run the main experiments, ablations and scale study (from the UI or with `run_experiment` overnight) — the run order (stages 0–10) is in the Phase 9 guide; it waits for the review campaign and the research-ready gate
- [x] Nightly `pg_dump` backups (plus one before every major run) and CSV exports of finished experiments — `run_experiment --research` backs up first and refuses to run without a dump; `scripts\nightly_archive.cmd` (backup + `archive_experiments`) is registered with `register_nightly_archive.ps1`; `export_research_report --csv-dir` writes the paper's tables as CSV with experiment UUIDs on every row
- [x] Fix performance hot spots (indexes on result filters, trimming trace payloads) — the N+1 queries on the polled experiment list and queue are gone, polled endpoints no longer load the ~10 KB runtime provenance, and the health page's run query has an index. Stored trace payloads are kept: calibration and the human study read them (decision in the guide)
- [ ] Human evaluation in the annotation tool (response rating, judge validation) — the tool is built (`prepare_human_study`, α/κ in the report); the ratings wait for the TEST runs
- [ ] ~~Demo polish: seed data, a 2–3 minute demo video, screenshots of the inspector and compare pages for the paper~~ — dropped on 22 Oct 2026: Phase 9 targets the real research system only

**Done when:** every number in the paper can be traced to an experiment in the app and exported as CSV.

---

## 10. Combined schedule (app track + research track)

The app is built first. The research work from the proposal runs alongside it where people are available. With 4 people (2 app developers, 1 system/ML lead, 1 data lead), the proposal's 12-week research plan holds. With only 2–3 people, expect the research track to slip by about 3–4 weeks. In that case, cut every *Should* and *Could* item.

| Week | Backend developer | Frontend developer | Research track (ML lead + data lead) |
| --- | --- | --- | --- |
| 1 | Phase 0 + Phase 1 | Phase 0 + Phase 2 (with MSW mocks) | Agree the contract (days 1–2); GPU pilot (tokens/s, VRAM); download TQA, OpenBookQA, SciQ |
| 2 | Phase 3 backend (mock pipeline, Huey, runs, trace) | Phase 3 frontend (Ask, answer card, stepper, drawer) | Retrieval in `edutriage_core` (BM25, dense, fusion, gating); recall@k |
| 3 | Phase 4 (importers, corpus versions, index build); Phase 7 backend for premise validation and OOS verification | Phase 7 workspace for those two task types; textbook pages | Build EduRel S3/S4 and label them in the annotation tool; baselines B1–B3 |
| 4 | Phase 6 backend (datasets, experiment runner, metrics) | Phase 6 frontend (experiments, results, inspector) | Verifiers, premise check, scope check |
| 5 | Phase 5 (reviews, health); Phase 8 adapter work | Compare page, playground, teacher review UI | Repair actions, control loop, triage training, gate calibration |
| 6 | Remaining Phase 7 task types; tests and hardening | Polish; Playwright flows | Integrate the real pipeline and baselines (Phase 8); start the main experiments |
| 7–12 | Support experiments, fixes, backups | Paper figures, screenshots, demo video | Proposal weeks 7–12: main runs, ablations, human evaluation, analysis, writing |

---

## 11. Team split and working in parallel

| Person | Owns | Hands over |
| --- | --- | --- |
| Backend developer | Django apps, API, jobs, permissions, importers, metrics endpoints | OpenAPI schema (regenerated on every API change); Swagger UI |
| Frontend developer | All React screens, API client, route guards, charts, tests | Screenshots per phase for review |
| System / ML lead | `edutriage_core` (retrieval, generation, verification, triage, gate, baselines) | Each component behind the contract, with a contract test |
| Data / evaluation lead | Importers' data mapping, EduRel slices, annotation guidelines, experiment plans | JSONL files for `import_edurel`; guideline Markdown for annotation tasks |

Three habits keep the tracks unblocked:

1. **The contract is the boundary.** The frontend codes against the contract with MSW. The backend codes against the mock pipeline. ML code only has to satisfy the contract test.
2. **Short integration demo every Friday.** Each track shows what works end to end, using the shared demo seed.
3. **One owner per shared file.** Settings, contract schemas and the router file each have one owner who reviews every change.

---

## 12. Development environment on this laptop

**Hardware:** RTX 3050 Ti Laptop GPU (4 GB VRAM), Ryzen 7 4800H (8 cores / 16 threads), 8 GB RAM, Windows 11.

### 12.1 Memory budget during development

| Situation | What runs | Approx. RAM |
| --- | --- | --- |
| App development (Phases 0–7) | Windows, VS Code, browser, PostgreSQL, Django, Huey, Vite | 5.7–6.8 GB (fits) |
| Pipeline development (Phase 8) | The above plus llama-server, verifier models on CPU | Tight; close extra browser tabs, close pgAdmin, and use the production frontend build instead of Vite |
| Overnight experiments | PostgreSQL, Huey, llama-server (Django optional) | ~4.7 GB; close VS Code, pgAdmin and the browser |

### 12.2 Windows notes

- **PostgreSQL:** install it natively with the EDB installer, not in Docker. Apply the memory settings from section 7.7 in its configuration file and restart the service. Leave the service on automatic start, because the worker writes results to it all night.
- **Background jobs:** use Huey's thread worker. Do not use Celery's default worker pool (unsupported on Windows), and avoid Docker Desktop during GPU runs because of its RAM cost.
- **LAN demo server:** use `waitress` to serve Django; gunicorn does not run on Windows.
- **GPU:** use the prebuilt Windows CUDA build of llama.cpp. Install the CUDA build of PyTorch in the Python 3.11 environment; the machine currently has a CPU-only build on Python 3.13.
- **Power:** keep the laptop plugged in and in performance mode during experiments; a cooling pad helps avoid thermal throttling.
- **Page file:** set at least 16 GB so that a memory spike slows the machine down instead of crashing a run.

### 12.3 Starting the stack

Document this in the README as a numbered list. Optionally add one helper script per process in `scripts/`:

1. Check that the PostgreSQL service is running (it starts with Windows)
2. Django API server
3. Huey worker (one thread)
4. Vite dev server (or the built frontend)
5. llama-server (from Phase 8, only when real mode is needed)

---

## 13. Conventions

| Topic | Convention |
| --- | --- |
| Branches | `main` always runs; feature branches named `feat/…`, `fix/…`, `docs/…` |
| Commits | Short imperative subject ("Add run status endpoint"); one logical change per commit |
| Pull requests | Description, screenshots for UI changes, tests updated, API types regenerated if the API changed, reviewed by one other person |
| API style | Plural nouns, `/api/v1/` prefix, snake_case JSON, ISO 8601 timestamps, UUIDs for runs and experiments, one consistent error format (code + message + field errors) |
| Naming | System keys as in the proposal (`B1`–`B9`, `edutriage`, `abl_…`); slices `S1`–`S5`; failure types and actions as in the contract |
| Secrets | Never commit `.env`, datasets, indexes or model files; `data/` is git-ignored |
| Decisions | Record significant choices as short decision notes (ADRs) in `docs/` |

**Definition of done for any task:** it works in the running app; it has tests where the plan asks for them; lint passes; the README or docs are updated if setup changed; another team member has reviewed it.

---

## 14. Risks and mitigations (app-specific)

| Risk | Mitigation |
| --- | --- |
| App work eats research time | Build MVP items only until Phase 8 is done; *Should* and *Could* items wait. Experiments never depend on UI polish |
| The contract changes late and breaks both sides | Freeze it before Phase 3; changes need sign-off from all tracks; contract tests run in CI or pre-commit |
| Long LLM jobs make the UI feel broken | Return 202 immediately, show queue position and a stage-by-stage stepper; enforce a 120 s timeout with a clear message |
| Experiments block the live demo | Experiments run in small batches; interactive questions get priority; schedule big runs overnight |
| 8 GB RAM is exhausted during Phase 8 | Production frontend build, close VS Code during runs, verifiers on CPU only when VRAM is short, larger page file |
| PostgreSQL versions differ between team members | Everyone installs the same major version; dumps are restored only into that version |
| Lost experiment data (disk failure, bad migration) | Nightly `pg_dump` plus a dump before every major run; restore tested in Phase 1; finished experiments also exported to CSV |
| PostgreSQL uses too much of the 8 GB RAM | Memory settings from section 7.7 keep it at about 150–300 MB; close pgAdmin during runs |
| Annotation tool is late for EduRel construction | Build premise validation and OOS verification first (Phase 7 note); a spreadsheet is the emergency fallback |
| Textbook licences | Store a licence note per textbook; only import sources the team may use; keep local textbooks out of any public release |
| Student privacy | Everything runs locally; exports anonymise user IDs; no real student data in the study |

---

## 15. Final checklist (MVP complete)

- [x] Demo users for every role; login and role-based navigation work
- [ ] TQA, OpenBookQA and SciQ imported; corpus versions built, including the held-out version for S4 — **partly done**: the corpus versions, the held-out slice and the demo datasets exist and their index artifacts are built, but the three source-corpus importers are missing
- [x] Student flow: scope → ask → live progress → answer, premise correction or deferral → citations → feedback → send to teacher
- [ ] Pipeline inspector shows every stage with signals, triage decision and gate score — **partly done**: the inspector shows every stage the mock emits, with real retrieval signals; the triage decision and the gate score become real in Phase 8
- [ ] Systems B1–B9, EduTriage and ablations are registered and pass the contract test — **partly done**: `B1`–`B9` are registered, but only `mock` has a pipeline, so the baselines cannot pass the contract test until Phase 8
- [x] Experiments run, resume, cancel, compute metrics and export CSV; the compare page shows risk–coverage curves
- [x] Annotation tasks for all five types; agreement scores and exports work
- [ ] Real pipeline runs on the RTX 3050 Ti within the memory budget — Phase 8
- [x] README lets a new member set up and run everything
- [x] PostgreSQL backups (`pg_dump`) and CSV exports exist for every experiment used in the paper, and a restore has been tested — the nightly `pg_dump` script, a tested `pg_restore` and the per-experiment CSV export all work; the paper's experiments themselves are still Phase 9

---

## Appendix A. Terms used in this plan

| Term | Meaning |
| --- | --- |
| **EduTriage** | The proposed framework: diagnoses why an answer is unreliable and applies a targeted fix |
| **Pipeline contract** | The fixed input, output and trace format shared by the mock, the real pipeline and the baselines |
| **Trace step** | A record of one pipeline stage, with timing, signals and decisions |
| **Learner scope** | The textbook and chapters the student has studied so far; retrieval and the scope check use it |
| **Outcome** | `answered`, `premise_corrected` or `deferred` |
| **Failure types** | Retrieval miss, grounding failure, compositional gap, partial hallucination, false premise, scope drift, out-of-syllabus |
| **Actions** | Re-retrieve, reground, decompose, repair claims, correct premise, rescope, defer |
| **r and λ̂** | The final reliability score and the calibrated release threshold of the conformal gate |
| **α** | The target maximum rate of harmful released answers (e.g. 0.10) |
| **OSR** | Out-of-scope term ratio, used to detect answers that go beyond the learner's curriculum |
| **EduRel slices S1–S5** | S1 answerable, S2 compositional, S3 false premise, S4 out-of-syllabus, S5 local curriculum |
| **B1–B9** | Baselines: closed-book, naive RAG, advanced RAG, Self-Refine, Self-RAG, CRAG, Adaptive-RAG, MAIN-RAG, generic triage |
| **Corpus version** | A snapshot of the indexed textbooks (with any held-out lessons) used for reproducible experiments |
| **AURC** | Area under the risk–coverage curve; lower is better |
