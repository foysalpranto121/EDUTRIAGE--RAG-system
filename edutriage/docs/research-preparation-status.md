# Research preparation status — 22 October 2026 (second update)

Implementation and preparation are verified below. This is **not a paper-ready result or a completed research study**: no research experiment has run, no model has been trained, no gate certified and no human label collected. The demo configuration (`PIPELINE_MODE=mock`) is unchanged.

| Area | Implemented / verified | Still required |
| --- | --- | --- |
| Public sources | Attributed TQA text, OpenBookQA and SciQ downloads with source hashes/licenses | Observe source-specific license conditions |
| EduRel candidates (schema 2) | 31,125 retained questions; whole syllabus as evidence (1,076 TQA lessons, 1,326 OpenBookQA facts, all SciQ supports); OpenBookQA official splits restored; open-form TQA questions; S1/S2/S3/S4 slice candidates; seeded 10% TQA lesson hold-out | Human review of every research item; far out-of-syllabus set (100); decide whether to raise the hold-out for S4 test (204 of 300) and accept S3 test at 222 of 300 |
| Curriculum | Draft corpus **6**, textbooks 9–11, 21,996 chunks, 437 held-out lesson records excluded from retrieval | Freeze after review (`freeze_reviewed_corpus`, complete-syllabus scope) |
| Review campaign | Stratified `--quota SLICE:SPLIT=N` selection; proposal-shaped dry run selects 5,388 items | Two real reviewers per item, adjudication, export |
| Ablations (§7.2) | All ten registered and runnable; `dev` research purpose; inherit the full method's policy/calibrator/certified λ̂; dev evidence kept apart from test evidence | Run on the 600-question dev subset after training and calibration |
| B7 / B9 | Separate training paths (unchanged) | Real supervision, trained artifacts, B9 Platt and CRC |
| Generation | Qwen2.5-3B-Instruct Q4_K_M GGUF hash-verified; llama.cpp b11493 (Windows CUDA 13.4, release digests checked); `scripts\start_llama_server.cmd`; week-1 pilot run on the RTX 3050 Ti (below) | Pilot with full-length retrieval prompts during the first real runs |
| Verification/evaluation | Internal NLI downloaded; claim-support, evaluation NLI, AlignScore and 7B judge downloads in progress; ordinal Krippendorff's α for 1–5 ratings | Remaining weights, official AlignScore reference validation, independent judge |
| Integrity | All-shard GGUF hashing; source/protocol binding; strict attestation; ablation family identity | Retain exact artifacts alongside every experiment |
| Human study | Blinded task preparation (test evidence only) | Eligible real TEST runs and actual overlapping ratings |

## Executed checks

- Backend regression suite passed in full (isolated test database), including new tests for the ablations, schema-2 normalization, the shared open book, S3/S4 candidates, review quotas, complete-syllabus freezing, ordinal α and the generator pilot.
- Frontend: TypeScript check, 37 unit tests and the production build passed.
- Ruff lint and formatting passed for the backend and research core; no missing migrations.
- The pending live migration `annotation.0004_dataset_review` was applied (dataset review was unusable on the live database before).
- `research_preflight` still reports `research_ready: false`, as expected before training, calibration and frozen datasets.

## Review phase set up (22 October 2026)

Decisions: S3/S4 reviewed in full; S1/S2 keep upstream gold with a 100-per-slice audit (release only at ≤10% audit error); S3 222 and S4 204 test questions accepted; answer options hidden; far set from MMLU.

| Item | State |
| --- | --- |
| Review campaign | **Task 6**, draft: 1,576 questions to review (S3 632, S4 744, S1/S2 audit 200); release pool 3,097 S1/S2 questions fixed in the protocol |
| Far out-of-syllabus | 100 MMLU non-science candidates (15 subjects, pinned revision, MIT); draft check **task 5** (two unanimous "Out of syllabus" labels to enter) |
| Release assembly | `build_edurel_release`: reviewed S3/S4 + audited pool + checked far set → `import_edurel` input; refuses incomplete reviews or a failed audit |
| Answer options | Hidden by default (`GENERATION_SHOW_ANSWER_OPTIONS=false`), recorded in the configuration identity |
| Semantic index | `build_semantic_index`: one embedding per chunk text, scope filtered at query time; strict runs require it. Without it each question re-embedded its whole scope (median 3,448 TQA / 6,986 SciQ chunks at about 20–25 chunks/s on this CPU) |
| End-to-end check | `smoke_real_pipeline` runs one test question per source/slice through a real system |

**Next human step:** create reviewer accounts, assign two reviewers to tasks 5 and 6, activate them. The research runs (training, calibration, experiments) start after the release is imported.

## Week-1 pilot (generator only)

`data/evaluation/pilot-generator-20261022.json`: 18 calls of the real presupposition and draft prompts under their JSON schemas, served model attested against the hashed GGUF. Pilot measurements, not benchmark results.

| Measure | Pilot | Proposal estimate |
| --- | --- | --- |
| Generated tokens/s | 53.6 mean (57.3 median) | 35–55 |
| Prompt tokens/s | 470 mean, on short 120–240-token prompts | 800–1,500 |
| Latency per call | 1.24 s mean; drafts 1.80 s mean, 2.45 s p95 | — |
| Valid constrained JSON / log-probabilities | 18 of 18 / 18 of 18 | required |
| GPU-0 device total during the run | 2.47 GB (about 0.29 GB of it display/idle) | 2.6–2.8 GB subtotal |

**Fixed during the pilot:** `LLM_SERVER_URL` pointed at `localhost`. On this Windows machine that tries IPv6 `::1` first and costs about 2.05 s per request before falling back to `127.0.0.1`, where the server listens (16 ms). It tripled call latency (3.50 s mean; kept as `pilot-generator-20261022-localhost-ipv6-fallback.json`) and would have added 6–10 s to every question. The default, `.env.example`, the local `.env` and the client default now use `127.0.0.1`.

## Decisions taken in this update (review them)

1. **OpenBookQA splits.** Its open book is shared by every official split by design, so a shared fact is no longer leakage; questions are checked individually. Without this, S2 had 19 test questions.
2. **Complete-syllabus corpus.** The frozen corpus defaults to the whole syllabus minus deliberate hold-outs, with hash-bound upstream provenance instead of a per-chunk human approval. The earlier policy (only lessons behind approved questions) remains as `--corpus-scope approved-evidence`; it makes retrieval much easier than the proposal's setting.
3. **Targeted claim repair.** The repair prompt now names the unsupported sentences, which the proposal's "rewrite or delete only the unsupported sentences" requires and which makes the whole-regeneration ablation meaningful. This changes the pipeline identity; nothing was trained on the old prompt.
4. **Answer options.** Options are shown to the generator (an earlier implementation choice); the proposal says they are hidden. Decide which one the paper reports.

See [research-ready-runbook.md](research-ready-runbook.md) for the commands.
