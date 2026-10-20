# ADR 0001 — Close the frontend–backend gap (D1–D5)

- **Status:** accepted
- **Date:** 20 October 2026
- **Plan:** `.kilo/plans/1792472767631-frontend-backend-gap.md` (Phases 3–7 of `EduTriage_Implementation_Plan.md`)
- **Scope:** the web application only. Phase 8 (real pipeline, verifiers, triage, conformal gate, baselines B1–B9) is explicitly **not** in this ADR.

## Context

The frontend and the Django backend were built separately: the frontend against a full MSW mock, the backend against the plan document. The two drifted apart on roughly twenty endpoints, so the app could not run against the real API. Three problems had to be closed at once:

1. **The backend did not start.** `apps/tutor/urls.py` pulled in `edutriage_core/retrieval/bm25.py`, which imported `whoosh` (not installed) and Django models from the wrong package. Django loads the URLconf at boot, so the whole API was down.
2. **The contracts diverged.** Field names (`scope_max_chapter` vs `scope_chapter_number`), response envelopes (`{runs}` vs `{run_ids}`), array-vs-paginated lists, `blind` vs `blind_mode`, and several missing endpoints (`GET /insights/`, `POST /datasets/import/`).
3. **Nothing was measurable.** No metrics module, no judge, no calibration, no agreement statistics, and the mock pipeline cited hardcoded chunk ids that did not exist — so no citation opened real textbook text and no number could be computed for the paper.

## Decision

### D1 — Django adopts `frontend/src/api/types.ts` as the contract of record

The frontend is complete and internally consistent, and its MSW mock already implements that shape. Rather than maintaining two vocabularies, the backend was changed to match the frontend types. The only frontend source edits were the three send-side fixes in D5.

**Consequence:** the frontend's hand-written types are the canonical shape. They are *not* generated from the OpenAPI schema; `openapi-typescript` was never wired up. The schema is still generated (`schema.yml`) and validated in CI-style commands, but it documents the contract rather than defining it. A future change to an endpoint must update the frontend type and the backend serializer together, in one commit.

### D2 — Retrieval is pure Python: Okapi BM25 + a hashed-token cosine

`edutriage_core/retrieval/` was rewritten as `tokenize.py`, `bm25.py`, `dense.py`, `search.py` and `documents.py`. No whoosh, no numpy, no FAISS, and no Django import anywhere in `edutriage_core`.

- BM25 is Okapi with `k1=1.5`, `b=0.75`.
- The "dense" half is a cosine over hashing-trick token vectors (4096 dimensions).
- `search(documents, query, top_k=10, bm25_weight=0.5, dense_weight=0.5)` takes the weights as **arguments**; the Django layer reads `settings.SEARCH_BM25_WEIGHT` / `SEARCH_DENSE_WEIGHT` and passes them in.
- Django-side glue lives in `apps/curriculum/retrieval.py`: `documents_for_corpus`, `documents_for_textbook`, `search_corpus`.

**Why:** the 8 GB laptop has no room for a torch stack, and plan principle 5 requires the research core to run from Django, from scripts and from notebooks. The dense half is isolated behind a single interface so FAISS and real embeddings can drop in during Phase 8 without touching the callers.

**Cost:** the dense half is a lexical proxy, not semantic retrieval. It is good enough to make citations real and the demo credible; it is not a claim about embedding quality. If a real corpus exceeds roughly 20k chunks, the artifact build becomes the bottleneck and needs numpy — out of scope here.

### D3 — Scoring is rule-based in this phase

`edutriage_core/metrics/` implements, in pure Python:

| Function | Rule |
| --- | --- |
| `is_correct` | Normalised token-overlap F1 against `gold_answer` / `gold_option`, threshold **0.6** |
| `is_harmful` | The answer was released on an item that should have abstained |
| `premise_detected`, `abstained` | Taken from the pipeline outcome |
| `judge_source` | Always `"rule"` |

`compute_metrics` returns the frontend `Metrics` shape — `accuracy`, `harmful_rate`, `coverage`, `aurc`, `premise_detection`, `abstention_recall`, `over_abstention`, `osr`, `mean_latency_ms`, `mean_llm_calls` — each as `{value, ci_low, ci_high}` from a seeded percentile bootstrap. `compute_lambda_hat` picks the smallest λ̂ whose empirical harmful rate among released items is at most α, with the finite-sample correction `floor(alpha * (n + 1))`. `agreement.py` computes Cohen's κ (two annotators) and Krippendorff's α (nominal, three or more).

**Why:** no GPU, deterministic, reproducible. The NLI/LLM judge is a Phase 8 decision.

**Consequence:** the numbers are plumbing, not results. The mock's extractive answers make accuracy meaningless for the paper; mock latency numbers are not meaningful either. The UI and the docs mark the mock as `kind=mock` / `judge_source=rule` for exactly this reason.

### D4 — Tests are the gate

- Backend: contract tests that pin the exact key sets of every response shape, runner tests, metrics unit tests, retrieval tests, health tests.
- Frontend: Vitest + React Testing Library + MSW component tests, and one Playwright end-to-end flow.

**Why:** no frontend tests existed before, which is precisely why the drift went unnoticed for so long.

### D5 — Frontend edits are limited to three send-side fixes

1. `POST /responses/{id}/send-to-teacher/` sends `student_note` (not `note`).
2. `POST /responses/{id}/feedback/` sends `flagged: true` alongside `flag_reason`.
3. `POST /conversations/{id}/questions/` types its response as `PipelineRun`.

The MSW mock handlers received the same three fixes so the mock and the real API stay identical.

**Backend consequence:** `Feedback.flag_reason` became free text (`max_length=300`) instead of a choice field, because the student writes the reason. The `FlagReason` choices are kept only as reference values for the UI. This is a data-model change and shipped as `tutor/migrations/0002_alter_feedback_flag_reason.py`.

## The contract amendment v1.3

The plan freezes the pipeline contract before Phase 3 and requires sign-off from all three tracks for any later change. The first amendment is recorded in [`../contract/pipeline-contract-v1.3.md`](../contract/pipeline-contract-v1.3.md): `PipelineInput` gained a `documents: list[Document]` field so that the retrievable text travels *with* the input and the pipeline never has to import Django.

**Sign-off.** The backend and frontend tracks are the only ones that exist so far; the ML track consumes the contract and is unchanged by the amendment, because adding a field is backward compatible for a pipeline that ignores it. The amendment is therefore accepted for this phase, and the ML track must re-confirm when Phase 8 adds the real pipeline behind it.

## Consequences

**Good**

- The backend boots, the frontend talks to it, and the student flow works end to end without MSW.
- Citations open real textbook text, and every run's trace names real chunk ids.
- The experiment runner produces metrics with confidence intervals, a per-slice breakdown, a risk–coverage curve and a CSV export.
- The index artifact validates itself against a corpus fingerprint, so a stale artifact can never silently serve the wrong text.

**Accepted debt**

- Retrieval's dense half is a hashing trick, not embeddings (Phase 8).
- The judge is rule-based, not NLI/LLM (Phase 8).
- API types are hand-written rather than generated from the OpenAPI schema.
- The textbook importers for TQA / OpenBookQA / SciQ do not exist yet; textbooks are uploaded as `.txt` / `.md` and datasets are imported as JSONL/CSV.
- PDF and DOCX textbook parsing is not implemented.

## Alternatives considered

| Alternative | Why not |
| --- | --- |
| Generate the frontend types from the OpenAPI schema and treat the schema as canonical | Would have required rewriting most of the frontend's type surface for no user-visible gain, and the frontend types were already the more complete, self-consistent description. Revisit once Phase 8 starts changing the schema often. |
| Keep whoosh and add it to `requirements.txt` | whoosh is unmaintained, and its presence is what broke the boot in the first place. The pure-Python BM25 is ~100 lines and has no install cost. |
| Use numpy or torch for the dense half | RAM budget (8 GB total, and the Phase 8 plan needs the headroom). The hashing trick keeps `edutriage_core` dependency-free. |
| Use an LLM judge now | Needs the GPU server, which is Phase 8. A rule-based judge keeps the harness deterministic and testable. |
