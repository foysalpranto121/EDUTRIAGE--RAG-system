# EduTriage — Phase 8: the real EduTriage pipeline, the verifiers, the gate and the baselines

**Status:** ready to implement
**Scope:** one phase — replace the mock pipeline with the real method described in `EduTriage_Research_Proposal.docx` §5, add the nine baselines of §7.1 behind the same contract, and switch the app to `PIPELINE_MODE=real`.
**Prerequisite:** the frontend–backend gap plan (`.kilo/plans/1792472767631-frontend-backend-gap.md`) is complete: the contract, the retrieval stack, the experiment runner and the metrics module are in place.

---

## 1. Context

### What exists today

| Layer | State |
| --- | --- |
| `edutriage_core/contract` | Typed `PipelineInput` / `PipelineOutput` / `TraceStep`, version **1.3** (`PipelineInput.documents`) |
| `edutriage_core/retrieval` | Pure-Python Okapi BM25 + hashing-trick cosine, Django-free, with a self-validating index artifact |
| `edutriage_core/metrics` | Rule-based judge, bootstrap metrics, conformal λ̂, Cohen's κ / Krippendorff's α |
| `edutriage_core/mock` | A scripted mock that exercises all three UI outcomes with real citations |
| `pipeline_adapter` | The Django side: jobs, trace sink, context builder, experiment runner, registry |
| Django apps | Tutor, research, annotation, curriculum, system — all working against PostgreSQL |

### What is missing

Everything in proposal §5. There is no generator client, no verifier, no premise check, no scope check, no triage policy, no release gate and no baseline other than the mock. The app therefore shows a plumbing demo, not the method.

### The method (proposal §5)

```text
E ← GatedRetrieve(q, g, C)                     # BM25 + dense + RRF + rerank, CPU
P ← PremiseCheck(q, E)                         # presuppositions vs. evidence (3-way NLI)
y ← if P.contradicted then CorrectPremise(q, E) else Draft(q, E)
for t = 1 … B:                                 # B = 2 by default
    s ← Signals(q, E, y, P)                    # retrieval, support, scope, confidence
    a ← Triage(s)                              # learned policy, 8 outputs
    if a = ACCEPT: break
    if a = DEFER:  return Defer(q, E)
    (E, y) ← Act(a, q, E, y)                   # local, targeted repair
r ← Reliability(Signals(q, E, y, P))
return y if r ≥ λ̂ else Defer(q, E)
```

LLM calls are bounded by `2 + B`; the mean is about 2.

### The machine

- RTX 3050 Ti, **4 GB VRAM**; 8 GB system RAM; Windows 11.
- The backend venv has **no** numpy, torch, transformers, lightgbm or spaCy, and must stay that way: Django + PostgreSQL + the browser already use most of the 8 GB.
- `llama-server` and the GGUF weights are **not** installed. The network is reachable.

---

## 2. Decisions (locked)

| # | Decision | Why |
| --- | --- | --- |
| P1 | **The generator is a separate process.** `edutriage_core/generation` is a dependency-free HTTP client for llama.cpp's OpenAI-compatible endpoint, using only the standard library (`urllib`). | The generator needs a CUDA build of llama.cpp, not a Python package. Keeping it behind HTTP means the Django venv stays at ~60 MB and the API process never loads a model. It also means the same client works with Ollama or any compatible server. |
| P2 | **The verifiers are pluggable, with a dependency-free default.** `edutriage_core/verification` has a `lexical` backend (pure Python, always available) and a `neural` backend (transformers: MiniCheck, DeBERTa-v3 NLI, bge-small, cross-encoder) that is imported lazily and only when the packages and weights are present. The neural backend degrades to lexical with an explicit signal rather than crashing. | The proposal's verifiers are real models, but the 4 GB VRAM and 8 GB RAM cannot hold them next to Django, and the research core must run in CI. The interface is fixed; the backend is a deployment choice. |
| P3 | **The triage policy is a JSON model file, not a hard-coded rule.** `TriagePolicy` loads weights from `TriageModel.file_path` and scores the 8 actions (accept + 7) with a linear scorer and a softmax. A rule-based policy and an LLM-as-triager policy are the two ablations, selected by the same interface. | The proposal wants a learned policy (LightGBM, 8 outputs, trained on counterfactual outcomes). LightGBM is not installable in this venv, and a linear scorer over the same 18 signals is a faithful, auditable stand-in that the same JSON file can later hold. The ablation comparison (learned vs rules vs LLM) still runs. |
| P4 | **The baselines are re-aligned to the proposal.** `B1`–`B9` become the proposal's nine baselines (closed-book, naive RAG, advanced RAG, Self-Refine, Self-RAG, CRAG, Adaptive-RAG, MAIN-RAG, generic triage) and the ladder that `seed_demo` currently calls B1–B9 becomes the `abl_*` ablation family. | The committed seed data labels B1–B9 as an ablation ladder, which contradicts proposal Table 4 and the plan's Appendix A. The paper's baseline table has to match the proposal. This is a **breaking change to the seeded system keys** and is called out in the migration notes below. |
| P5 | **Every model-dependent path is tested against a stub.** `edutriage_core/testing/stub_llama_server.py` is a stdlib HTTP server that speaks the OpenAI-compatible protocol, so the whole real pipeline — including the control loop, the baselines and the trace — is exercised in CI with no GPU and no weights. | The acceptance criteria for this phase must be checkable on a machine without a model. It also makes the tests deterministic. |
| P6 | **`PIPELINE_MODE=real` is opt-in and defaults to `mock`.** The registry keeps serving `mock` until the setting is flipped, and the app still starts when llama-server is not running (the health page says so). | The app must never be down because a model server is down. The health endpoint reports the generator's real state. |
| P7 | **The judge gains an `nli` source but keeps `rule`.** `judge_source` becomes `rule` (default) or `nli`, and the NLI judge is the same entailment model the pipeline uses, loaded lazily. | The proposal wants normalized match first, then NLI, then an LLM judge only on disagreement. The full three-stage judge is Phase 9 work; this phase wires the NLI stage. |

---

## 3. The target contract (amendment v1.4)

`PipelineInput` and `PipelineOutput` keep their v1.3 shape. The amendment adds the pieces the real method needs to *communicate* rather than to *run*:

| Addition | Where | Why |
| --- | --- | --- |
| `DraftAnswer` | `edutriage_core/generation/schemas.py` | The structured draft the generator returns: short answer, 2–4 explanation sentences, each with chunk-id citations, plus the mean token log-probability |
| `VerifierScores` | `edutriage_core/verification/types.py` | claim support per sentence, answer support, premise verdict, OSR |
| `TriageSignals` | `edutriage_core/triage/signals.py` | the ~18 signals the policy reads |
| `CostOut.peak_vram_mb` is already in v1.3 | — | the health page reports it |

The contract itself is **not** re-versioned: no field of `PipelineInput`/`PipelineOutput` changes shape. The real method only fills in fields the mock already filled with placeholder values. `CONTRACT_VERSION` stays **1.3**, and this note is recorded in `docs/contract/`.

---

## 4. Ordered tasks

### T1 — The generator client

- `edutriage_core/generation/client.py`:
  - `LlamaClient(base_url, model, timeout, api_key=None)`; stdlib `urllib` only.
  - `chat(messages, *, json_schema=None, grammar=None, temperature=0.0, max_tokens=...) -> Completion`
  - `complete(prompt, ...) -> Completion` (for log-probability probes)
  - `props() -> dict` — hits `/props` for the loaded model name and context size.
  - `health() -> dict` — hits `/health`; `{"status": "ok"|"unavailable", "detail": ...}`.
  - `Completion` carries `text`, `json`, `tokens_in`, `tokens_out`, `mean_logprob`, `latency_ms`, `model`.
  - `json_schema` is passed as llama.cpp's `response_format: {"type": "json_schema", "json_schema": {...}}`; `grammar` as `{"type": "grammar", "grammar": ...}`.
  - Errors: `LLMUnavailable` (connection refused / timeout), `LLMError` (HTTP error, bad JSON). The pipeline maps them to the contract's `error` object with the code `llm_unavailable` / `llm_error`.
  - **No retries inside the client** — the pipeline's repair loop is the retry mechanism.
- `edutriage_core/generation/schemas.py`: JSON schemas for the structured draft, the presupposition rewrite, the repair rewrite and the answer-support hypothesis.
- `edutriage_core/generation/prompts.py`: the prompt builders, with the textbook passage, the learner scope and the chunk ids.
- **Accept:** a test against the stub server asserts the request body carries the JSON schema, and that the parsed `Completion` reports tokens and the mean log-probability.

### T2 — The verifiers

`edutriage_core/verification/`:

- `types.py`: `ClaimScore(sentence_index, chunk_id, supported, support_score)`, `AnswerSupport(score, hypothesis)`, `PremiseVerdict(contradicted, statements, contradicting_chunk_id, confidence)`, `ScopeCheck(osr, out_of_scope_terms, in_scope_vocabulary_size)`.
- `lexical.py`: the default backend.
  - *Claim support*: token-overlap F1 between the sentence and the cited chunk, with a negation check (a sentence that negates the chunk is unsupported).
  - *Answer support*: the hypothesis "The answer to q is a" scored against the evidence pool, same overlap measure.
  - *Premise check*: the presupposition statements are scored against the evidence with a contradiction test (high overlap of the statement's content words with the evidence **and** a polarity flip).
  - *Scope check*: content words of the answer that are absent from the in-scope vocabulary and the glossary; OSR = their share.
- `neural.py`: the optional backend. Lazily imports `transformers`; loads MiniCheck (claim support), DeBERTa-v3 (3-way NLI), bge-small (embeddings) and the cross-encoder (rerank) from a local model directory. If anything is missing it raises `BackendUnavailable`, and the facade falls back to lexical and records `verifier_backend="lexical"` in the trace.
- `checks.py`: the facade the pipeline uses — `claim_support`, `answer_support`, `premise_check`, `scope_check`, each taking a backend.
- **Accept:** unit tests for each check, including the negation and polarity cases.

### T3 — The triage policy and the gate

- `edutriage_core/triage/signals.py`: `extract_signals(...) -> TriageSignals` — the ~18 signals of proposal Table 2: top rerank score, top-1/top-2 margin, BM25/dense agreement, claim support (min/mean), answer support, false-premise probability, OSR, generator confidence, number of retrieved chunks, whether the cited chunk is in scope, in-scope evidence share, and so on.
- `edutriage_core/triage/policy.py`:
  - `TriagePolicy.load(path)` — JSON: `{"version": 1, "actions": [...], "weights": {action: {signal: w}}, "bias": {action: b}}`.
  - `TriagePolicy.rule_based()` — the ablation.
  - `TriagePolicy.llm_based(client)` — the ablation that asks the 3B model to triage.
  - `decide(signals, policy) -> TriageDecision` with the class probabilities.
- `edutriage_core/gate/reliability.py`: `platt_scale(features, calibrator) -> float` — the reliability score r(x).
- `edutriage_core/gate/release.py`: `release_decision(r, lambda_hat) -> (released, reason)` plus `lambda_hat_from_calibration(losses, alpha)` implementing the proposal's conformal formula `inf{λ : (n/(n+1))·R̂ₙ(λ) + 1/(n+1) ≤ α}`. The existing `edutriage_core/metrics/calibration.py` stays the app-level calculator; the gate module holds the *decision*.
- **Accept:** unit tests for the signal extraction, the policy scoring, the Platt scaling and the λ̂ selection against hand-computed examples.

### T4 — The EduTriage control loop

`edutriage_core/pipeline/`:

- `actions.py`: the seven repair actions — `re_retrieve` (glossary expansion), `reground` (answer from the supporting sentences only), `decompose` (at most two sub-questions), `repair_claims` (rewrite or delete the unsupported sentences), `correct_premise`, `rescope` (rewrite using in-scope evidence and grade-level vocabulary), `defer`.
- `edu.py`: `run_edu_pipeline(pipeline_input, trace_sink, fast=False, client=None, policy=None, gate=None)`. The loop of proposal §5.3, with:
  - the eight stages in the contract's order, each writing a `TraceStep` with real signals;
  - `B` from `system.params` (default 2);
  - LLM calls bounded by `2 + B`;
  - the gate at the end, converting a blocked answer into a deferral with the nearest lesson.
- **Accept:** a test with the stub server shows the trace stages, a repair round, the gate decision and a bounded number of LLM calls.

### T5 — The baselines

`edutriage_core/baselines/`, one module per baseline, each with the same signature as the mock:

| Key | System | Control logic |
| --- | --- | --- |
| B1 | Closed-book | No retrieval. The generator answers from its parameters. |
| B2 | Naive RAG | Top-5 retrieval, single pass, no verification. |
| B3 | Advanced RAG | Gated hybrid retrieval + rerank, single pass. This is EduTriage's first draft. |
| B4 | Self-Refine + RAG | Three rounds of self-feedback, no external verifier. |
| B5 | Self-RAG | Reflection tokens with the same 3B model. |
| B6 | CRAG, corpus-only | Retrieval evaluator with correct / ambiguous / incorrect; web search replaced by re-retrieval. |
| B7 | Adaptive-RAG | A complexity router: no retrieval / single step / multi step. |
| B8 | MAIN-RAG | Training-free multi-agent document filtering. |
| B9 | Generic triage | EduTriage without the three education-specific types and actions. |

Every baseline shares the generator, the corpus, the chunking and the retriever, and differs only in its control logic (proposal §7.1).

- **Accept:** a contract test runs every baseline over the same fixture and asserts the output validates against the contract, the trace has the right stages and the LLM-call budget is respected.

### T6 — The retrieval upgrade

`edutriage_core/retrieval/`:
- `fusion.py`: reciprocal rank fusion (`rrf`), the proposal's fusion method, and the rerank hook.
- `dense.py`: keeps the hashing-trick cosine as the default; an optional `sentence-transformers` embedder behind the same interface.
- `rerank.py`: an optional cross-encoder reranker (`ms-marco-MiniLM-L-6-v2`), lazily imported.
- The Django side (`apps/curriculum/retrieval.py`) gains `mode=hybrid|bm25|dense` and the RRF fusion.
- **Accept:** the existing retrieval tests still pass, and a new test asserts that RRF and the plain BM25 ordering agree on an obvious case.

### T7 — The Django wiring

- `pipeline_adapter/registry.py`: registers `mock`, `edutriage`, `B1`–`B9` and the `abl_*` family. The real pipelines need a `client`, a `policy` and a `gate`, so the registry gains a `factory` layer that builds them from the settings and the `SystemConfig` row.
- `config/settings/base.py`: `PIPELINE_MODE`, `LLM_SERVER_URL` (exists), `LLM_MODEL`, `LLM_API_KEY`, `LLM_TIMEOUT`, `VERIFIER_BACKEND` (`lexical` | `neural`), `VERIFIER_MODEL_DIR`, `TRIAGE_POLICY_PATH`, `REPAIR_BUDGET`, `GATE_ALPHA`.
- `apps/research/models.py`: `SystemConfig.pipeline_class_path` now holds the dotted path of the registered factory, so the seed data drives the registry instead of a hard-coded mapping.
- `apps/system/management/commands/seed_demo.py`: the baseline keys are re-aligned to the proposal (P4) and the ablation ladder becomes `abl_*`.
- `apps/system/views.py`: the health endpoint reports the generator's real state — model name, tokens/s, peak VRAM and latency — instead of a hard-coded `not_started`.
- `apps/research/views.py` / `experiment_runner.py`: the judge gains the `nli` source (P7) and the runner uses the real pipeline in real mode.
- **Accept:** with `PIPELINE_MODE=real` and the stub server pointed at by `LLM_SERVER_URL`, a question produces a real trace with real signals, and the health endpoint reports the generator as reachable.

### T8 — Tests

- `edutriage_core/testing/stub_llama_server.py`: a stdlib HTTP server that speaks the OpenAI-compatible protocol, returns a scripted JSON completion and reports a model name in `/props`.
- `backend/tests/test_generation_client.py`: request shape, JSON parsing, log-probabilities, error mapping.
- `backend/tests/test_verification.py`: the four checks, both backends.
- `backend/tests/test_triage_gate.py`: signals, policy scoring, Platt scaling, λ̂.
- `backend/tests/test_real_pipeline.py`: the control loop against the stub, with the stage order, the repair round, the gate and the LLM-call budget.
- `backend/tests/test_baselines.py`: the contract test for all nine baselines and the ablations.
- `backend/tests/test_health.py`: extended with the generator's state.
- **Accept:** the whole suite runs on PostgreSQL with no GPU and no weights, in under a minute.

### T9 — Scripts and docs

- `scripts/start_llama_server.cmd`: starts llama-server with the Q4_K_M weights, the JSON-schema flag and log-probabilities.
- `scripts/download_model.ps1`: downloads the weights from Hugging Face into `data/models/`.
- `docs/adr/0002-real-pipeline.md`: decisions P1–P7.
- `docs/contract/pipeline-contract-v1.4.md`: the v1.4 note (no shape change to `PipelineInput`/`PipelineOutput`; new internal types).
- `backend/README.md`, `edutriage/README.md`: the real-mode setup, the memory budget and the scripts.
- `EduTriage_Implementation_Plan.md`: tick Phase 8, correct the §7.2 `SystemConfig` description and the §7.8 command table.

---

## 5. Risks

| Risk | Mitigation |
| --- | --- |
| The 4 GB VRAM cannot hold the generator and the verifiers at once. | The generator is a separate process on the GPU; the verifiers default to the CPU. The `neural` backend is opt-in. The health page reports the actual VRAM, so the paper's cost numbers come from measurement, not from the estimate. |
| The Django venv grows a torch stack and the app stops fitting in 8 GB. | The Django venv keeps **no** ML packages. The neural backend is imported lazily and documented as belonging in a separate environment; the pipeline degrades to lexical and says so in the trace. |
| The `B1`–`B9` key change breaks existing experiments. | The change is explicit and documented: the old ladder becomes `abl_*`. `seed_demo` is idempotent, and the migration note in §7 lists the old → new mapping. |
| A learned triage policy needs 1,500 counterfactually labelled questions (proposal W6). | The policy interface accepts a JSON weight file. This phase ships the rule-based and the LLM policies plus a trained-from-synthetic-weights policy, and the training script is the Phase 9 counterfactual-labelling job. The interface does not change when the real policy arrives. |
| The stub server drifts from llama.cpp's actual API. | The client only uses the documented OpenAI-compatible fields and llama.cpp's `response_format` extension; the stub is written from the same spec, and the real server is exercised by the `start_llama_server.cmd` script. |
| Scope creep into Phase 9 (the LLM judge, the paper's runs). | The LLM judge stage and the main experiments stay out. |

---

## 6. Validation

```powershell
# Backend
cd edutriage\backend
.venv\Scripts\python manage.py check
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check .
.venv\Scripts\ruff format --check .
.venv\Scripts\python manage.py spectacular --validate --fail-on-warn --file schema.yml

# Frontend (unchanged, but the trace screen now shows real signals)
cd ..\frontend
npm run typecheck
npm test
npm run build
npx playwright test
```

Manual acceptance with the real model (optional, needs the weights):

```powershell
cd edutriage\backend
.venv\Scripts\python manage.py run_huey --workers 1      # window 1
..\scripts\start_llama_server.cmd                          # window 2
$env:PIPELINE_MODE = "real"
.venv\Scripts\python manage.py runserver                   # window 3
```

1. Ask a question; the trace shows the real stages with real signals and the gate score.
2. Open `/admin/system`: the generator is reported as reachable, with the model name and tokens/s.
3. Run an experiment over the demo dataset in real mode; the metric cards fill in.

---

## 7. Breaking changes

| Change | Old | New | Migration |
| --- | --- | --- | --- |
| Baseline keys | `B1`…`B9` = the ablation ladder | `B1`…`B9` = the proposal's baselines; the ladder becomes `abl_no_premise`, `abl_no_scope`, `abl_no_gate`, `abl_rules_triage`, `abl_llm_triage`, `abl_self_critique`, `abl_whole_regen`, `abl_b0`, `abl_b1`, `abl_b3` | `seed_demo` renames the old rows; existing `SystemConfig` rows are updated in place by the seed command, and experiments that referenced the old keys are flagged in the UI (the key is stored on `Experiment.system`) |
