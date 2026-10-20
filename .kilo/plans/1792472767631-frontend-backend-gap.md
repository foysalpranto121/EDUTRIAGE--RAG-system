# EduTriage — Close the frontend–backend gap (finish Phases 3–7 against the real backend)

**Status:** ready to implement
**Scope:** one phase — make the app work end to end against Django/PostgreSQL, with a working experiment runner, real retrieval and real metrics.
**Explicitly out of scope:** Phase 8 (llama.cpp generator, verifiers, triage policy, conformal gate, baselines B1–B9). That is the next plan.

---

## 1. Context

### What exists today

| Layer | State |
| --- | --- |
| Backend | Django 5.2 + DRF on PostgreSQL. Auth/roles (5 roles), curriculum models + endpoints, `seed_demo`, DB health, `pg_dump` backups, pytest suite (auth, permissions, curriculum, system, search). Tutor models + endpoints (conversations, questions, runs, trace, responses, feedback, teacher reviews), Huey job + trace sink + system registry, typed pipeline contract in `edutriage_core/contract`, scripted mock pipeline (3 outcomes + failure hook). Research and annotation apps with models and most read endpoints. `edutriage_core/retrieval` (bm25/dense/search) and `GET /search/`. |
| Frontend | Complete React + TS app: theme, role guards, ~20 screens (Ask, Conversation, History, Textbooks, Corpus, Reviews, Insights, Health, Inspector, Playground, Systems, Datasets, Experiments, Compare, Annotation), TanStack Query layer, full MSW mock API with seeded demo data. `frontend/src/api/types.ts` is a complete, self-consistent contract. |
| Docs | `EduTriage_Implementation_Plan.md` (v1.2) — checkboxes are stale (only Phase 1 ticked). `backend/README.md` says "Phase 1" and lists only Phase 1 endpoints. |

### The three problems this plan fixes

**P1 — The backend does not start.** `apps/tutor/urls.py` → `search_views.py` → `edutriage_core/retrieval/search.py` → `bm25.py`, which does `import whoosh` (not installed, and not in `requirements.txt`) and `from ..apps.curriculum.models import Chunk, CorpusVersion` (that resolves to `edutriage_core.apps`, which does not exist). Django loads the URLconf at boot, so the whole API is down. `GET /search/` is broken for the same reason.

**P2 — Frontend and backend drifted on ~20 endpoints.** The frontend was built against the MSW mock; Django was built against the plan. Examples: `POST /conversations/` sends `scope_max_chapter`, Django wants `scope_chapter_number` (the student flow 400s on its first call); `POST /playground/` returns `{run_ids}`, the frontend wants `{runs}`; `GET /experiments/compare/` returns an array, the frontend wants `{experiments, risk_coverage, failure_types, per_slice}`; `GET /annotation-tasks/{id}/next-item/` returns the item, the frontend wants `{item, done, total}`; `blind` vs `blind_mode`; experiment create wants `system_config`, the frontend sends `system_key`. Missing endpoints: `GET /insights/` (404), `POST /datasets/import/` (501). Non-functional: experiment start/cancel/resume flip a status but nothing runs, so no metrics exist; λ̂ is hardcoded to 0.5; agreement κ/α are `null`; ingestion and index-build jobs are no-ops; health always reports the worker offline.

**P3 — Nothing is measurable.** `edutriage_core` has no `metrics/`, `judge`, `calibration` or `agreement` code. The mock pipeline cites hardcoded `DUMMY_CHUNKS` (chunk ids 1–5 that usually do not exist, so citation rows are dropped with a warning). Without real citations, real retrieval and real metrics, the paper's numbers have nowhere to come from, and the demo is not credible.

### Why now

Phases 3–7 of the plan document are the app; Phase 8 is the research method. The experiment runner and metrics module are prerequisites for every experiment in the paper, and the app cannot be demoed until P1–P3 are closed. Doing this first means Phase 8 plugs into a working harness instead of needing one.

---

## 2. Decisions (locked)

| # | Decision | Why |
| --- | --- | --- |
| D1 | **Django adopts `frontend/src/api/types.ts` as the contract of record.** The frontend is complete and self-consistent; the mock already implements it. | One canonical shape, no dual vocabulary. The only frontend edits are three send-side fixes (D5). |
| D2 | **Retrieval is pure Python:** Okapi BM25 + a hashed-token cosine as the dense half. No whoosh, no numpy, no FAISS. `edutriage_core` stays free of Django imports. | The 8 GB laptop has no room for a torch stack, and `edutriage_core` must run from Django, scripts and notebooks (plan principle 5). The dense side is isolated behind one interface so FAISS/embeddings drop in during Phase 8. |
| D3 | **Scoring is rule-based in this phase:** `is_correct` = normalised token-overlap F1 against `gold_answer`/`gold_option` (threshold 0.6); `is_harmful` = the answer was released on an item that should have abstained; `premise_detected`/`abstained` come from the outcome; `judge_source = "rule"`. | No GPU, deterministic, reproducible. The NLI/LLM judge is a Phase 8 decision. |
| D4 | **Tests:** backend contract tests + runner tests + metrics unit tests, plus frontend Vitest + React Testing Library + MSW and one Playwright flow. | Zero frontend tests exist today; that is why the drift went unnoticed. |
| D5 | **Frontend edits are limited to:** send `student_note` (not `note`) on send-to-teacher; send `flagged: true` alongside `flag_reason`; type the ask-question response as `PipelineRun`. The MSW mock handlers get the same three fixes so mock and real stay identical. | Keeps the polished UI untouched; the contract moves to the backend. |

---

## 3. Target API contract

Canonical source: `frontend/src/api/types.ts`. Every row below is a change to Django unless marked "frontend".

### 3.1 Tutor

| Method + path | Request | Response |
| --- | --- | --- |
| `POST /conversations/` | `{textbook_id:int, scope_max_chapter:int (chapter number), question?:string}` | `201 ConversationDetail` — when `question` is present the question and its run are created and the pipeline job is enqueued |
| `POST /conversations/{id}/questions/` | `{text}` | `202 PipelineRun` (unchanged; frontend type fixed) |
| `GET /conversations/` · `GET /conversations/{id}/` | — | `Conversation[]` / `ConversationDetail` (plain arrays, no pagination) |
| `GET /runs/{id}/` | — | `PipelineRun` (unchanged) |
| `GET /runs/{id}/trace/` | — | `Trace` (unchanged) |
| `POST /runs/{id}/cancel/` | — | `PipelineRun` (unchanged) |
| `POST /responses/{id}/feedback/` | `{helpful?:bool, flagged?:bool, flag_reason?:str, comment?:str}` | `{status:"ok"}` |
| `POST /responses/{id}/send-to-teacher/` | `{student_note?:str}` | `201 TeacherReview` |
| `GET /history/` | `?page&outcome&search` | `Paginated<HistoryItem>` (unchanged) |
| `GET /reviews/` | `?status` | `TeacherReview[]` — **plain array**, no pagination |
| `GET /insights/` | — | `Insights` — **new**: `{totals:{questions,answered,premise_corrected,deferred}, misconceptions:[{label,count,detail}], deferred_topics:[{label,count,detail}], outcomes_by_day:[{date,answered,premise_corrected,deferred}]}` |

### 3.2 Curriculum

| Method + path | Request | Response |
| --- | --- | --- |
| `GET /textbooks/` | — | `Textbook[]` (plain array; `subject` is the subject **name string**) |
| `POST /textbooks/` | multipart `title, subject, grade_level, source, license_note, file` | `201 Textbook`; accepts **.txt/.md only** (pdf/docx → `400` with a clear message) |
| `POST /textbooks/{id}/ingest/` | — | `202 IngestionJob`; the job parses the file into chapters → lessons → ~150-word chunks and sets the textbook to `ready` |
| `GET /corpus-versions/` | — | `CorpusVersion[]` with `held_out_lesson_ids: number[]` (ids, not objects) |
| `POST /corpus-versions/{id}/build-index/` | — | `202 CorpusVersion`; the task writes a real index artifact to `data/index/corpus_{id}.json` and sets `ready` |
| `GET /search/` | `?corpus_id&q&page&page_size` | `Paginated<{chunk_id,score}>` (unchanged shape, real scores) |

### 3.3 Research

| Method + path | Request | Response |
| --- | --- | --- |
| `GET /systems/` | — | `SystemConfig[]` with computed `kind` (`mock`/`baseline`/`ablation`/`ours`) and `est_seconds_per_question` |
| `GET /datasets/` | — | `Dataset[]` with `corpus_version` as the **name string** and a `description` field |
| `POST /datasets/import/` | multipart `file` (.jsonl/.csv) + `name, slice, source, split, corpus_version_id, license_note` | `201 Dataset` — **implemented**, creates the dataset and its items |
| `GET /datasets/{id}/items/` | `?page&is_answerable&has_false_premise` | `Paginated<DatasetItem>` with `lesson_title: str` and `scope_max_chapter: int\|null` |
| `POST /experiments/` | `{name, system_key, dataset_ids[], corpus_version_id, generator_model, seed, notes, start?}` | `201 Experiment` — `system_key` and `corpus_version_id` are resolved to FKs; `start:true` enqueues the run |
| `GET /experiments/` | `?status` | `Experiment[]` — **plain array**, `?status` filter honoured |
| `GET /experiments/{id}/` | — | `Experiment` — nested shape: `{id, name, system:{key,name,kind}, datasets:[{id,name,slice}], corpus_version, generator_model, seed, status, items_done, items_total, eta_seconds, created_at, started_at, finished_at, created_by, notes, metrics}` |
| `GET /experiments/{id}/results/` | `?page&slice&outcome&correct&harmful` | `Paginated<ItemResult>` with `item_id` and `slice` |
| `GET /experiments/{id}/breakdown/` | — | `SliceBreakdown[]` = `{slice, n, accuracy, harmful_rate, abstention_rate}` |
| `GET /experiments/{id}/metrics/` | — | `MetricSnapshot` (`{id, experiment, metrics, computed_at}`) |
| `GET /experiments/{id}/metrics/recompute/` → `POST` | — | `202 {detail}`; recomputes in the background |
| `GET /experiments/compare/?ids=a,b` | — | `CompareData` = `{experiments:[Experiment], risk_coverage:[{coverage,<system_key>:risk}], failure_types:[{failure_type,<system_key>:count}], per_slice:[{slice,<system_key>:accuracy}]}` |
| `POST /experiments/{id}/start/` · `cancel/` · `resume/` | — | `Experiment` — start/resume **enqueue the runner**; resume skips items that already have a result |
| `GET /experiments/{id}/export/` | — | CSV (unchanged) |
| `POST /calibrations/` | `{system_key, calibration_dataset, alpha}` | `201 GateCalibration` with a **computed** λ̂, `n`, `alpha` |
| `GET /triage-models/` | — | unchanged |
| `POST /playground/` | `{question, textbook_id, scope_max_chapter, system_keys[]}` | `202 {runs: PipelineRun[]}` |

### 3.4 Annotation

| Method + path | Request | Response |
| --- | --- | --- |
| `GET /annotation-tasks/` | `?scope=mine\|all` | `AnnotationTask[]` (plain array) with `description`, `blind`, `my_done`, `my_target`, `annotators:[{name, done, target}]` |
| `POST /annotation-tasks/` | `{title, type, description?, guidelines?, label_schema?, blind, status?, source_dataset_id, per_annotator}` | `201 AnnotationTask` — imports `per_annotator` items from the dataset and creates an assignment for every annotator |
| `GET /annotation-tasks/{id}/` | — | `AnnotationTask` |
| `GET /annotation-tasks/{id}/next-item/` | — | `NextItem` = `{item: AnnotationItem\|null, done, total}` |
| `POST /annotation-items/{id}/annotations/` | `{labels, comment?, time_spent_ms}` | `201 Annotation` |
| `GET /annotation-tasks/{id}/progress/` | — | per-annotator progress (unchanged) |
| `GET /annotation-tasks/{id}/agreement/` | — | `Agreement` = `{metric:"cohen_kappa"\|"krippendorff_alpha", value, interpretation, overlap_items, label_distribution:[{label,count}]}` |
| `GET /annotation-tasks/{id}/export/` | — | CSV (unchanged) |
| `POST /annotation-tasks/{id}/items/import/` | `{source, ids[]}` | unchanged (researcher) |
| `POST /annotation-tasks/{id}/assignments/` | `{annotator, target_count}` | **new** — `201 Assignment` |

### 3.5 System

| Method + path | Response |
| --- | --- |
| `GET /system/health/` | `SystemHealth` — `worker:{status:"online"\|"offline", last_heartbeat, concurrency}` from a real heartbeat row; `queue:{running: QueueJob\|null, waiting: QueueJob[]}` built from queued/running `PipelineRun` and `Experiment` rows; `QueueJob = {id, kind, label, enqueued_at, priority}` |

---

## 4. Ordered tasks

Each task lists the files to touch and its acceptance check. Do them in order; T1 unblocks everything.

### T1 — Unblock the backend, make the core Django-free

- Rewrite `edutriage_core/retrieval/`:
  - `tokenize.py` — lowercase, strip punctuation, drop stopwords, optional light suffix stripping.
  - `bm25.py` — Okapi BM25 (`k1=1.5`, `b=0.75`) over a `list[Document]`. **No whoosh, no Django import.**
  - `dense.py` — cosine over hashing-trick token vectors (e.g. 4096 dims), pure Python. Same signature as today so it can be swapped for FAISS later.
  - `search.py` — `search(documents, query, top_k=10, bm25_weight=0.5, dense_weight=0.5) -> list[tuple[chunk_id, score]]`. Weights are **arguments**, not Django settings.
  - `documents.py` — `Document` dataclass `{chunk_id, text, lesson_id, chapter_number}`.
- Add `apps/curriculum/retrieval.py` (Django side): `documents_for_corpus(corpus_version, max_chapter=None)` (excludes held-out lessons), `documents_for_textbook(textbook, max_chapter)`, `search_corpus(corpus_id, query, top_k)` (loads the index artifact if present, else builds on the fly — **both paths must return identical rankings**).
- Update `apps/tutor/search_views.py` to call `search_corpus` and pass the weights from `settings.SEARCH_BM25_WEIGHT` / `SEARCH_DENSE_WEIGHT`.
- Delete the whoosh dependency reference; `requirements.txt` gains nothing.
- **Accept:** `manage.py check` passes; `manage.py runserver` boots; `GET /api/v1/search/?corpus_id=1&q=moon` returns 200 with real scores; a unit test asserts the chunk containing the query text ranks first.

### T2 — Fix the Huey layer, add the worker heartbeat and queue reporting

- `pipeline_adapter/jobs.py`: define the Huey tasks **at module level** (the current code builds a `@huey.task` inside a function on every call, and passes `context=True` while the function takes one argument). Use `@task()` without `context`, `priority=10` for questions, `priority=20` for experiment batches. **Verify that `SqliteHuey` honours priority in Huey 2.5.3** (the plan document flagged this as unverified); if it does not, fall back to "one batch of ≤20 items per job" so an interactive question never waits behind a long run.
- Add `apps/system/models.py::WorkerState` (`name` unique, `heartbeat_at`, `current_job_kind`, `current_job_label`) + migration.
- Worker heartbeat: a `@task(schedule=("every", 10))` task refreshes `heartbeat_at`; every job also refreshes it on start and finish. If the periodic schedule does not fire under the thread consumer, the job-level refresh plus a "last job finished at" signal is the fallback — decide by testing, then delete the dead branch.
- `GET /system/health/`: `worker.status = "online"` when `heartbeat_at` is younger than 30 s; `queue.running` = the running `PipelineRun`/`Experiment`; `queue.waiting` = queued runs/experiments ordered by `queued_at`.
- `scripts/start_dev.cmd`: add a third window running `.venv\Scripts\python.exe manage.py run_huey --workers 1` (the worker is currently never started, so enqueued questions would sit in the queue forever).
- **Accept:** with the worker running, a question posted through the API reaches `succeeded`; the health page shows the worker online and the queue draining.

### T3 — Pipeline contract amendment v1.3 + real retrieval inside the mock pipeline

- `edutriage_core/contract/schemas.py`: add `documents: list[Document] = []` to `PipelineInput` (the pipeline receives its corpus, it does not read the database) and export `Document`. Amend the contract version constant and note the change in `docs/` — this is the first change to a frozen contract, so it needs the sign-off the plan document asks for.
- `pipeline_adapter/context.py` (new): builds the document list for a run —
  - corpus version = `run.corpus_version`, else the newest `ready` corpus version containing the conversation's textbook, else none;
  - filter: `chapter.number <= scope.max_chapter` (learner scope) and exclude held-out lessons when a corpus version is used;
  - no corpus version → the textbook's own chunks.
- `edutriage_core/mock/pipeline.py`: replace `DUMMY_CHUNKS` with real retrieval over `pipeline_input.documents` —
  - `retrieve` stage: rank the documents, keep the top 5, record the real chunk ids and scores in `signals`/`payload`;
  - `draft` stage: extractive answer — the most relevant sentence(s) of the top chunk become `short_answer` + one explanation sentence per source chunk, each with a real `chunk_id` citation;
  - `premise_check`: keep the misconception triggers, but the correction sentence must come from the retrieved chunk when one matches;
  - `deferred`: triggered by an out-of-syllabus phrase **or** when the best retrieval score falls below a threshold; `nearest_lesson_id` = the lesson of the best-scoring chunk (or the scope chapter's first lesson);
  - the "fail" test hook stays.
- `pipeline_adapter/jobs.py`: pass `documents` into the `PipelineInput`; keep persisting `Citation` rows (they will now resolve to real chunks).
- **Accept:** a student question produces citations whose chunk ids exist in the database; clicking a citation opens real textbook text; the deferred path names a real lesson.

### T4 — Tutor and curriculum contract alignment

- `apps/tutor/serializers.py`:
  - `ConversationCreateSerializer`: rename the field to `scope_max_chapter` (chapter number); accept optional `question`.
  - `ConversationViewSet.create`: when `question` is present, create the `Question` + `PipelineRun` and enqueue the job inside the same transaction; return `201 ConversationDetail`.
  - `ConversationSerializer`: keep `textbook:{id,title}`, `scope_max_chapter:{number,title}`.
  - `FeedbackCreateSerializer`: accept `flagged`; the frontend now sends it (D5).
  - `SendToTeacherSerializer`: canonical field `student_note`.
- `apps/tutor/views.py`: `reviews/` returns a plain array (`pagination_class = None`); add `InsightsView` at `GET /insights/` (teacher, researcher, admin) computing totals, the top corrected misconceptions, the top deferred topics and outcomes per day from `Response`/`Question` rows.
- `apps/tutor/urls.py`: wire `insights/`.
- `apps/curriculum/serializers.py`: `TextbookSerializer.subject` → subject name string; `CorpusVersionSerializer.held_out_lesson_ids` → list of ids.
- `apps/curriculum/tasks.py`: make the two jobs real —
  - `ingest_textbook_task`: parse the uploaded .txt/.md into chapters (markdown `#` headings) → lessons (`##` headings, or one lesson per chapter when absent) → ~150-word chunks; set the textbook to `ready`; write progress into the job log;
  - `build_corpus_index_task`: write the index artifact (tokenised documents + BM25 stats) to `data/index/corpus_{id}.json`, set `index_path`, `status=ready`, `built_at`.
- `apps/curriculum/models.py`: restrict the file validator to `txt`/`md` (pdf/docx rejected with a clear message — parsing them is out of scope).
- **Accept:** the student flow works end to end against Django with no MSW: create conversation with a question → 201 → live progress → answer card with real citations → feedback → send to teacher → teacher answers.

### T5 — Research contract alignment + the experiment runner, judge and metrics

- `edutriage_core/metrics/` (new, pure Python, no Django):
  - `judge.py` — `is_correct(predicted, gold_answer, gold_option, options)` via normalised token-overlap F1 ≥ 0.6; `is_harmful(outcome, released, is_answerable, has_false_premise, premise_detected)`.
  - `metrics.py` — `compute_metrics(items, seed=42, bootstrap=1000)` returning the frontend `Metrics` shape: `accuracy`, `harmful_rate`, `coverage`, `aurc`, `premise_detection`, `abstention_recall`, `over_abstention`, `osr`, `mean_latency_ms`, `mean_llm_calls`, each `{value, ci_low, ci_high}` (percentile bootstrap, seeded).
  - `risk_coverage.py` — sort by reliability score, sweep the coverage, emit the risk at each point (lower AURC is better).
  - `calibration.py` — `compute_lambda_hat(items, alpha)`: the smallest λ̂ such that the empirical harmful rate among released items is ≤ α, with the finite-sample correction `floor(alpha * (n + 1))`.
  - `agreement.py` — Cohen's κ (2 annotators) and Krippendorff's α (nominal, ≥3).
- `pipeline_adapter/experiment_runner.py` (new):
  - iterate the experiment's dataset items in order, **skipping items that already have an `ItemResult`** (resume);
  - per item: build a `PipelineInput` (question, options, scope from `scope_max_chapter`, documents from the experiment's corpus version), call the registered pipeline with the Django trace sink, persist `PipelineRun` + `Response` + `Citation`, then score the item and write the `ItemResult` (`judge_source="rule"`);
  - update `items_done` after every item; check the cancel flag between items; on completion compute the metrics and write a `MetricSnapshot`, set `status=succeeded`;
  - run the mock pipeline in **fast mode** (`fast=True`, no sleeps) so a 100-item experiment finishes in seconds; note in the UI/docs that mock latency numbers are not meaningful.
- `apps/research/views.py`:
  - `ExperimentViewSet.start/resume` → enqueue the runner (Huey, priority 20); `cancel` → set the flag;
  - `recompute_metrics` → enqueue a background metrics job;
  - `results` → `item_id` + `slice` fields, `?slice` filter;
  - `breakdown` → `{slice, n, accuracy, harmful_rate, abstention_rate}`;
  - `compare` → the `CompareData` object (risk–coverage, failure types, per slice) computed from the stored item results;
  - `calibrations` → compute λ̂ for real and store `lambda_hat`, `n`;
  - `playground` → `{runs: [...]}`;
  - `experiments` list → plain array with a `?status` filter.
- `apps/research/serializers.py`: `ExperimentSerializer` (nested `system`, `datasets`, `metrics`, `eta_seconds`), `SystemConfigSerializer` (computed `kind`, `est_seconds_per_question`), `DatasetSerializer` (`corpus_version` name, `description`), `ItemResultSerializer` (`item_id`, `slice`).
- `apps/research/models.py`: add `Dataset.description` (migration).
- `apps/research/management/commands/run_experiment.py` (new): run an experiment by id or by system key + dataset from the command line, with resume (plan §7.8).
- `apps/research/views.py` → `POST /datasets/import/`: accept an uploaded .jsonl/.csv, create the `Dataset` and its `DatasetItem`s (fields mapped from the EduRel JSONL shape: `external_id`, `question`, `options`, `gold_answer`, `gold_option`, `is_answerable`, `has_false_premise`, `false_premise_statement`, `scope_max_chapter`), and return `201 Dataset`.
- **Accept:** a 100-item mock experiment starts from the UI, runs to `succeeded` in seconds, shows metric cards with confidence intervals, a per-slice breakdown, a CSV export, and a compare page with a risk–coverage curve; cancelling stops it and resuming skips finished items.

### T6 — Annotation contract alignment, agreement and assignment

- `apps/annotation/models.py`: rename `AnnotationTask.blind_mode` → `blind` (migration), add `AnnotationTask.description` (migration).
- `apps/annotation/serializers.py`: `AnnotationTaskSerializer` gains `description`, `blind`, `my_done`, `my_target`, `annotators:[{name, done, target}]`; `AnnotationTaskWriteSerializer` accepts the create payload.
- `apps/annotation/views.py`:
  - `list` honours `?scope=mine|all` (mine = assigned to me; all = every task, researcher/admin only);
  - `create` accepts `source_dataset_id` + `per_annotator`: creates the task, imports that many items from the dataset and creates an `Assignment` for every annotator;
  - `next_item` returns `{item, done, total}`;
  - `agreement` computes κ / α from the stored labels and returns the `Agreement` shape;
  - new `assignments` action: `POST /annotation-tasks/{id}/assignments/ {annotator, target_count}`.
- **Accept:** two annotators label the same 20 items and the task page shows a real κ/α value with the label distribution.

### T7 — Seed data and demo readiness

- `apps/system/management/commands/seed_demo.py`: also seed
  - `SystemConfig` rows: `mock` (kind mock) plus `B1`–`B9` (kind baseline, `is_active=False`, empty `pipeline_class_path` — the real pipelines arrive in Phase 8; the playground and runner must return a clear `400` for a key with no registered pipeline);
  - one demo dataset (slice `S1`) with ~30 items and one with ~10 items carrying `has_false_premise=True` and `is_answerable=False`, so the harmful-rate and abstention-recall metrics are not degenerate;
  - mark the demo corpus versions `ready` and build their index artifacts.
- `seed_demo` must stay idempotent.
- **Accept:** after `migrate` + `seed_demo`, every screen in the app has content without manual setup.

### T8 — Tests

Backend (pytest, against PostgreSQL):
- `tests/test_contract_tutor.py` — assert the exact key sets of `ConversationDetail`, `PipelineRun`, `PipelineResponse`, `Trace`, `HistoryItem`, `TeacherReview`, `Insights`; assert `POST /conversations/` accepts `scope_max_chapter` and creates the question and run.
- `tests/test_contract_research.py` — the same for `SystemConfig`, `Dataset`, `Experiment`, `ItemResult`, `SliceBreakdown`, `CompareData`, `GateCalibration`, `playground`.
- `tests/test_contract_annotation.py` — the same for `AnnotationTask`, `NextItem`, `Agreement`.
- `tests/test_experiment_runner.py` — resume skips finished items, cancel stops between items, metrics match a hand-computed 4-item example.
- `tests/test_metrics.py` — accuracy, coverage, AURC, bootstrap CI sanity, λ̂ selection, κ/α on hand-built label matrices.
- `tests/test_retrieval.py` — BM25 ranking, artifact-vs-on-the-fly parity, scope filtering, held-out exclusion.
- `tests/test_health.py` — worker online/offline from the heartbeat row, queue contents.

Frontend:
- Add `vitest`, `@testing-library/react`, `@testing-library/user-event`, `jsdom`, `@playwright/test`; `npm test`, `npm run test:e2e`.
- Component tests (Vitest + RTL + MSW): answer card in all three layouts, scope selector, annotation workspace shortcuts, route guards.
- One Playwright flow: student logs in → asks a question → sees the answer with a citation → opens the citation drawer.

### T9 — Docs

- `backend/README.md`: rewrite — it currently claims "Phase 1" and lists only Phase 1 endpoints. Replace with the real endpoint list (section 3 of this plan), the worker command, and the ingestion/index behaviour.
- `EduTriage_Implementation_Plan.md`: tick the boxes that are now true (Phases 3–7), correct the Phase 0/4 wording where reality differs (no whoosh, pure-Python retrieval), and record the contract amendment v1.3.
- `docs/`: a short decision note for D1–D5 and the contract amendment (the plan's ADR convention).

---

## 5. Risks

| Risk | Mitigation |
| --- | --- |
| The contract alignment touches ~25 endpoints and can break a screen that currently works against MSW. | Every shape is pinned by a backend contract test; the frontend type-check (`npm run typecheck`) plus the Playwright flow gate the merge. Work endpoint-family by endpoint-family, running the contract test after each. |
| The pure-Python retrieval is slow on a large corpus. | The demo corpus is small (hundreds of chunks). The index artifact caches the tokenised documents; Phase 8 replaces the dense side with FAISS. If a real corpus exceeds ~20k chunks, the artifact build becomes the bottleneck and needs numpy — out of scope here. |
| The Huey priority behaviour is unverified (the plan document flagged it). | T2 verifies it first and has a documented fallback (batch size ≤ 20 items per job). |
| The mock's extractive answers make accuracy meaningless for the paper. | They are plumbing, not results: the mock is labelled `kind=mock`, `judge_source=rule`, and the UI/docs mark mock latency as not meaningful. Real numbers come from Phase 8. |
| 8 GB RAM: the dev stack plus a running experiment plus a browser. | Experiment batches are small; the mock runs in fast mode; close pgAdmin during runs. The plan does not add heavy dependencies (no numpy, no torch). |
| A teacher's or student's real data leaks into an experiment. | Experiment items come only from `DatasetItem` rows; no user questions are ever scored. Exports anonymise user ids. |

---

## 6. Validation

Run in this order; every command must pass before the plan is considered done.

```powershell
# Backend
cd edutriage\backend
.venv\Scripts\python manage.py check
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py seed_demo
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check .
.venv\Scripts\ruff format --check .
.venv\Scripts\python manage.py spectacular --validate --fail-on-warn --file schema.yml

# Frontend
cd edutriage\frontend
npm run typecheck
npm run lint            # if an ESLint config is added; otherwise npm run build
npm test
npm run build
npx playwright test
```

Manual acceptance (stack up: `edutriage\scripts\start_dev.cmd`, which now also starts the Huey worker):

1. **Student** — log in as `student@edutriage.dev` / `demo1234`; pick a textbook and chapter; ask a question; watch the stepper; see the answer with a citation; open the citation drawer and read real textbook text; trigger the misconception question (suggested questions cover it) and the out-of-syllabus question; give feedback; send a deferred answer to the teacher.
2. **Teacher** — log in as `teacher@edutriage.dev`; see the review; answer it; confirm the student sees the teacher's answer; open `/insights` and see non-zero totals.
3. **Researcher** — log in as `researcher@edutriage.dev`; open `/research/datasets` and import a .jsonl; create an experiment over the demo dataset and start it; watch progress; read the metric cards, the breakdown and the compare page; open a result in the inspector and read the trace; export the CSV; check `/admin/system` shows the worker online.
4. **Annotator** — log in as `annotator@edutriage.dev`; label items with the keyboard shortcuts; confirm the progress bar and that the researcher sees a κ value after two annotators finish.

---

## 7. Out of scope (next plan)

- **Phase 8 — the real EduTriage pipeline:** llama-server client with JSON-schema constrained output and log-probabilities, claim/answer verifiers, premise check, scope check, triage policy loading, the conformal gate, repair actions with budget B, and baselines B1–B9 behind the same contract; switching `PIPELINE_MODE` to `real`.
- **The NLI/LLM judge** replacing the rule-based judge (`judge_source` becomes `nli`/`llm`).
- **PDF and DOCX textbook parsing** (this plan accepts .txt/.md only).
- **FAISS / real embeddings** for the dense retrieval half.
- **Multi-turn conversation memory** beyond the current scope model.
- **EduRel S3/S4 slice construction** — the data lead's track; the app side only imports the JSONL that arrives.
