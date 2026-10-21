# Research preparation status — 22 October 2026

Implementation and preparation are verified below. This is **not a paper-ready result or a completed research study**. The existing demo configuration remains unchanged.

| Area | Implemented / verified | Still required |
| --- | --- | --- |
| Public sources | Attributed TQA text, OpenBookQA and SciQ downloads with source hashes/licenses | Observe source-specific license conditions |
| Leakage-safe normalization | 25,616 retained questions; 20,280 quarantined records; upstream DEV/TEST preserved; original TRAIN groups reserved for separate Platt/CRC roles | Review curriculum scope, answerability, premise and S1–S6 slice labels |
| Evidence-only curriculum | New draft corpus **5**, textbooks **6–8**, 16,798 evidence lessons, **20,057 chunks**; linked question output | Review mechanical chapter ordering and chunks, then freeze a new research release; all current rows remain unreviewed |
| B7 | Question-only learned router, independent three-route TRAIN collection, grouped five-fold CV | Real supervision and a trained artifact; compact TF-IDF/logistic variant is **not** exact upstream T5/IRCoT |
| B9 | Separate generic six-action / thirteen-feature training and reliability paths | Real generic supervision, trained policy, Platt fitting and CRC certificate |
| Generation | Public MCQ options reach all systems and repairs; explicit labels normalize to option text without gold leakage | Real generator server and complete GGUF |
| Verification/evaluation | Native MiniCheck format; sentence-based AlignScore `nli_sp`; real-reference validation gate | Remaining model weights, numerical comparison against pinned official inference, independent judge |
| Integrity | All-shard GGUF hashing; pipeline-source and verifier-protocol binding; strict served-model attestation; partial-download recovery | Retain exact artifacts alongside every experiment |
| Human study | Deterministic blinded paired-response and judge-validation task preparation, no fabricated ratings | Eligible real TEST runs and actual overlapping human ratings |

## Executed checks

- Backend regression suite: **539 passed** (isolated test database, including localhost integration tests).
- Frontend unit tests: **28 passed**; TypeScript check passed; **1 browser student-flow test passed** (demo UI regression, not research evidence).
- Backend and research-core Ruff lint and formatting checks passed.
- Django system check, migration consistency and API schema validation passed.
- Four pending additive live-database migrations were applied: research `0004–0006`, tutor `0003`.
- Real sequential, local-only CPU smoke checks passed for embedding, reranking and the spaCy parser. These tiny checks are not benchmark scores.

Smoke evidence: `data/evaluation/smoke-{embedding,reranker,scope}-20261022.json`.

Public import evidence: `data/datasets/public-curriculum-v1/curriculum-import-manifest.json`; linked questions are in the same directory. Source/normalization manifests remain in `data/datasets/public/` and `data/datasets/normalized-public-v1/`.

The generator download is partial and resumable; a `.partial` file never counts as an installed model. Other large verifier/evaluator weights are not yet prepared. Resume setup explicitly from `backend`:

```powershell
.\.venv\Scripts\python.exe manage.py prepare_research_models --role generator --download
.\.venv\Scripts\python.exe manage.py research_preflight
```

Do not enable real/strict research mode until the remaining prerequisites pass. The observed laptop has roughly 7.4 GiB RAM and a 4 GiB GPU: staged capacity testing is required, and no other user applications are closed automatically.

See [research-ready-runbook.md](research-ready-runbook.md) for review, training, calibration, evaluator validation and study commands.
