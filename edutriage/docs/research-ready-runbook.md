# Research execution: implemented workflow and remaining evidence

The research workflow is implemented, but the current local installation is **not yet paper evidence**. Demo records and stub tests are deliberately excluded. Public source acquisition and provisional normalization have now run; trained research artifacts, complete real-model runs, evaluator fidelity validation, laptop measurements and human ratings remain necessary.

## What is implemented

| Proposal component | Available implementation | What still needs a real run |
| --- | --- | --- |
| Retrieval | Local BGE-style embeddings, BM25, RRF, cross-encoder reranking; B2 dense-only | Install pinned checkpoints and benchmark retrieval |
| Scope | Learner-book/chapter and held-out-lesson filtering before ranking; spaCy noun phrases, lemma/cosine rule at 0.8 | Install local spaCy/embedding models; validate scope labels |
| Verification | Three-way NLI premise/answer checks and native MiniCheck single-EOS serialization, sentence-preserving chunks, class-one support; fail-closed strict mode | Install checkpoints and validate actual inference |
| Triage | Six-repair/eight-action full policy; separate four-repair/six-action, 13-feature B9 policy; measured repair cost and grouped five-fold LightGBM CV | Collect independent real TRAIN supervision for each variant and activate both artifacts |
| Adaptive routing | B7 question-only TF-IDF/logistic router; three-route independent silver collection and grouped five-fold CV | Collect real TRAIN outcomes and train the compact reproduction; not exact upstream T5/IRCoT |
| Reliability/gate | Fitted scalar Platt calibration; separate group-disjoint CRC subset; joint harmful-release loss with `(harmful + 1)/(n + 1)` correction | Run both calibration phases with independent candidate labels |
| Independent evaluation | Proposal §7.3 correctness: normalized match (gold as whole tokens in the answer), then a separate NLI maps the answer and its question to the option it entails (or tests the gold statement when there are no options), then the offline LLM judge only where the two disagree; sentence-based AlignScore `nli_sp`; real-reference validation gate | Install evaluator weights, validate numerical fidelity, then compare against human judgements |
| Measurements | Actual calls/tokens/seed/server model, pipeline latency and optional device-wide VRAM polling | Measure the real laptop workload; no mock cost can satisfy readiness |
| Analysis | Frozen attributed releases; exact paired McNemar, 10,000 paired bootstrap resamples, Holm correction; human agreement/count checks | Run matching item IDs/seeds and complete the blinded ratings |
| Provenance | Saved per-run model/corpus/config identities and evaluation snapshots; no retrospective upgrade from current settings | Retain immutable input/model artifacts alongside reports |

B7 and B9 now have separate training paths, but implementing those paths does not supply trained artifacts or benchmark results. B7 is explicitly a compact Adaptive-RAG-inspired reproduction: TF-IDF/logistic routing and decomposition, not the upstream T5-large/IRCoT implementation. The custom AlignScore adapter now uses sentence-preserving context groups and mean-of-max NLI class-zero support over hypothesis sentences. Strict research requires an actual pinned official-reference validation artifact; implementing the aggregation is not proof of numerical parity. FK syllables use a documented vowel-group approximation. VRAM is GPU-0 **total device usage**, including display/other processes, not isolated process allocation.

## 1. Check this installation

Run commands from `edutriage/backend`:

```powershell
.\.venv\Scripts\python.exe manage.py research_preflight
```

The check inventories installed packages, required model files, hashes, trained full/generic registrations, router, calibrators and evaluator validation without downloading or loading large models. A directory containing only a download plan, README or partial weights does not pass. It always says `research_ready: false` because inventory is not proof of execution. Add `--strict` for a failing exit status when prerequisites are missing. CPU PyTorch, research Python dependencies and the official spaCy English package have been installed locally; embedding and reranker weights have been verified. Local Punkt parameters and the exported spaCy pipeline are prepared with a hashed language-resource manifest. This is setup evidence, not a benchmark execution claim. Other downloads must be checked with the current inventory.

The observed laptop has approximately 7.4 GiB RAM and a 4 GiB GPU; available RAM during setup was below 1 GiB. Do not keep generator, verifier, independent NLI, AlignScore-large and offline judge resident together. Use staged processes and measure actual feasibility before a full experiment. No other user applications are closed automatically.

Optional dependencies are in `requirements-research.txt`. Install an appropriate CPU/CUDA PyTorch build for the machine, then the remaining requirements. Record the resolved versions and each model's upstream revision/license; the ranges in the requirements file are not a reproducibility lock. Never enable `trust_remote_code` for unreviewed weights. Runtime model adapters load local files only.

Keep the existing demo `.env` unchanged until real prerequisites are available. `scripts\start_research.cmd` sets the settings below (variables already set in the shell win), starts the generator server if it is not running, then the backend, worker and app in their own windows, and prints the preflight; `start_research.cmd noapp` skips the React app. With `PIPELINE_MODE=real`, students' questions in the app are answered by EduTriage (with `mock`, by the scripted mock), so the Huey worker must be running; a textbook without a ready corpus searches its newest draft corpus, whose precomputed indexes keep a warm answer to about 5–30 s. To set them yourself, use a dedicated research shell/config:

```text
PIPELINE_MODE=real
RETRIEVAL_BACKEND=semantic
VERIFIER_BACKEND=neural
RESEARCH_MEASURE_GPU=true
EVALUATION_FAITHFULNESS_BACKEND=alignscore
LLM_SERVER_URL=http://127.0.0.1:8080
LLM_MODEL=qwen2.5-3b-instruct
EVALUATION_JUDGE_URL=http://127.0.0.1:8081
EVALUATION_JUDGE_MODEL=YOUR_SEPARATE_OFFLINE_JUDGE_ALIAS
GENERATION_SHOW_ANSWER_OPTIONS=false
VERIFIER_DEVICE=cuda
VERIFIER_DTYPE=float16
```

On this laptop the neural verifiers must run on the GPU: with VS Code and a browser open, about 0.4–0.9 GB of the 7.4 GB RAM is free, and loading MiniCheck-RoBERTa-Large and the DeBERTa NLI on the CPU (float32, about 2 GB) made Windows thrash. The venv now has the CUDA build `torch 2.14.1+cu130`; with the generator loaded, about 1.6 GB of VRAM is left for the fp16 verifiers (proposal §8.1). Precision is recorded in each run's configuration identity. Keep retrieval (`RETRIEVAL_DEVICE=cpu`) on the CPU; the scope check reuses the retrieval embedder.

Answer options are **hidden** from every system (proposal §6: open-form questions, options kept for scoring); this is the default and is part of each run's configuration identity. `GENERATION_SHOW_ANSWER_OPTIONS=true` shows them, a deviation the paper must state.

Semantic retrieval embeds each chunk text once per corpus: run `manage.py build_semantic_index --corpus CORPUS_ID` after freezing a corpus. It builds two indexes (`--only retrieval` or `--only scope` builds one). The retrieval index holds the chunk embeddings (about 10–15 minutes for 21,000 chunks on this CPU). The scope index holds each chunk's noun phrases plus the lemma and embedding of every reference string the scope check compares against (corpus 6: 94,754 strings for 21,190 chunk texts, 5 minutes with `RETRIEVAL_DEVICE=cuda`). Without it, every scope check re-parsed and re-embedded the learner's whole scope, minutes per question. Strict runs refuse to check scope without it, and the index is tied to the embedding and spaCy model hashes. Learner scopes are filtered at query time, so filtering still happens before ranking. Strict runs refuse to embed on demand; without the index, every question would re-embed its whole scope (minutes per question on CPU). Check the stack end to end with `smoke_real_pipeline` (below).

`scripts\start_llama_server.cmd` starts the generator (port 8080, all layers on the GPU) and `scripts\start_llama_server.cmd judge` the offline judge (port 8081, partial offload); never run both at once on the 4 GB GPU. The script uses `LLAMA_SERVER_EXE`, or the newest build under `data\tools\llama.cpp\<build>\bin`; build `b11493` (Windows CUDA 13.4 x64, release digests checked) is the pinned one. Then run the week-1 pilot against the running server:

```powershell
.\.venv\Scripts\python.exe manage.py pilot_generator --rounds 3 --attest
```

It times the real draft and presupposition prompts under their JSON schemas and writes `data/evaluation/pilot-generator-YYYYMMDD.json` (tokens/s, latency, JSON validity, logprobs, device VRAM) next to the proposal's estimates. It is a pilot, not a benchmark.

Use `127.0.0.1`, never `localhost`, in `LLM_SERVER_URL` and `EVALUATION_JUDGE_URL`. The server listens on IPv4 only; on Windows `localhost` tries `::1` first and pays about 2 s per request before falling back. The first pilot measured it: 2,050 ms per `/health` request via `localhost` against 16 ms via `127.0.0.1`, which would add 6–10 s to every question.

The generator server must report the configured alias and an absolute GGUF `model_path` through `/props`. Start both local servers with absolute model paths; strict execution hashes that reported file and compares it to the configured artifact. Do not replace weight files while a server is running. Point `GENERATOR_MODEL_PATH` at the actual Qwen2.5-3B-Instruct Q4_K_M GGUF being served. Configure the other paths as needed; defaults are:

```text
data/models/embedding/                 local BAAI/bge-small-en-v1.5 files
data/models/reranker/                  local cross-encoder/ms-marco-MiniLM-L-6-v2 files
data/models/nli/                       internal meaningful-label three-way DeBERTa checkpoint
data/models/claim_support/             MiniCheck classifier/tokenizer
data/models/scope_nlp/                 local spaCy English pipeline with noun chunks
data/models/qwen-generator/qwen2.5-3b-instruct-q4_k_m.gguf
data/models/reliability.json
data/models/generic-reliability.json
data/models/adaptive_router.json
data/evaluation/nli/                   different evaluator weights, not copied internal NLI
data/evaluation/alignscore/AlignScore-large.ckpt
data/evaluation/roberta-large/          local config/tokenizer; encoder restored from AlignScore checkpoint
data/evaluation/nltk_data/              pinned local English punkt_tab parameters
data/evaluation/alignscore-validation.json
data/evaluation/judge/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf
```

For the prepared MiniCheck-RoBERTa checkpoint, use `CLAIM_SUPPORT_INPUT_FORMAT=minicheck`; its documented supported class is index 1 (`CLAIM_SUPPORT_LABEL_INDEX=1`, or the native adapter default). Generic pair-format checkpoints need a deliberate adapter configuration, not guessed label indices. `EVALUATION_JUDGE_MODEL_PATH` identifies the first shard of the separate judge GGUF; retain the second shard under its original matching name. Offline judging costs are recorded separately from learner-pipeline costs. Large evaluators can exceed laptop RAM; do not infer hardware feasibility from unit tests.

Explicit setup commands (the model command plans by default; `--download` authorizes acquisition):

```powershell
.\.venv\Scripts\python.exe manage.py prepare_research_models --role embedding --role reranker --role generator --download
.\.venv\Scripts\python.exe manage.py prepare_research_models --role nli --role claim_support --role evaluation_nli --role alignscore_base --role alignscore --role offline_judge --download
.\.venv\Scripts\python.exe manage.py prepare_language_resources --download
```

Model plans pin immutable upstream revisions and retain license metadata. Acquisition verifies LFS SHA-256 or Git-blob identity and supports partial resume; changed existing artifacts are preserved and rejected. Install the official `en_core_web_sm` 3.8.0 wheel first if the spaCy package is absent. Setup is explicit; inference adapters do not download resources.

Before using the local AlignScore adapter for strict labels, execute official upstream `AlignScore.score(..., evaluation_mode="nli_sp")` on fixed attributed cases, retain its exact code revision/checkpoint/tokenizer identities and scores, then validate the local adapter against them. `scripts\alignscore_reference\run_reference.cmd` does all three steps:

```powershell
scripts\alignscore_reference\run_reference.cmd setup     # clone yuh-zha/AlignScore a0936d5, Python 3.9 env, roberta-large snapshot
scripts\alignscore_reference\run_reference.cmd export    # official scores for scripts\alignscore_reference\cases.json
scripts\alignscore_reference\run_reference.cmd validate  # manage.py validate_evaluator --reference ..\data\evaluation\official-reference.json --output ..\data\evaluation\alignscore-validation.json
```

The 11 fixed cases (`cases.json`, generated by `build_cases.py` from original text written for this validation) cover short and long contexts (445 and 750 words: two and three context chunks), multi-sentence claims, contradictions and abbreviations. The export runs the unmodified upstream package on CPU and records two execution details. First, upstream builds two RoBERTa-large copies while the checkpoint is loaded, and with the 4.9 GB official file (weights plus optimizer state) that crashed this laptop (out of commit memory). `slim_checkpoint.py` therefore writes a weights-only copy (state dict, hyper-parameters, Lightning version; 405 tensors) with a sidecar holding a digest of every tensor of the official file, and the export loads that copy with `torch.load(mmap=True)`, refuses to run unless every loaded tensor matches the digest, and records the official file's SHA-256 as the checkpoint identity. Second, upstream's pretrained RoBERTa initialisation comes from a hub snapshot whose tokenizer and config files are checked to be byte-identical to `data/evaluation/roberta-large`; the checkpoint's state dict then replaces those weights. Upstream declares `torch<2`; the environment uses torch 2.1.2 for memory mapping, and every package version is in the export. Stop llama-server and other research processes before exporting (about 4 GB of RAM).

The reference export must contain at least eight distinct real cases covering short/long contexts, multi-sentence claims, contradictions and abbreviations, with nonconstant support scores. Test-only fixtures cannot certify production. The predeclared absolute-error tolerance is at most 0.001 (an engineering policy, not a proposal theorem). Changing checkpoint, tokenizer, adapter, aggregation code, package versions, batch size or device invalidates the recorded identity; after any edit to `pipeline_adapter/evaluation.py` or `edutriage_core/research/evaluator_validation.py`, run `run_reference.cmd validate` again (about 2 minutes; the export need not be repeated).

**Validated 22 October 2026:** official upstream `a0936d5` on CPU versus the local adapter on the GPU (`EVALUATION_ALIGN_DEVICE=cuda`), 11 cases, maximum absolute error 7.5 × 10⁻⁷ (tolerance 1 × 10⁻⁵): `data/evaluation/official-reference.json` and `data/evaluation/alignscore-validation.json`. Fixed-case fidelity is not universal equivalence or human validity.

## 2. Freeze the corpus and data

### Public-source preparation already performed

Official public TQA text annotations, OpenBookQA and SciQ were downloaded with source manifests and license attribution. The TQA archive was read with byte ranges to avoid downloading the large image payload.

The current normalization is **schema 3**, `data/datasets/normalized-public-v3-20261023` (manifest `d52c9ec0…`): **30,220 retained questions, 18,568 evidence passages and 17,822 quarantined questions**. Schema 3 fixes the S4 slice. Under schema 2 (`normalized-public-v2-20261022`, superseded) SciQ support paragraphs and other TQA books still held copies of the "held-out" lessons: only 30 of 744 S4 review candidates had none of their lesson's sentences left in the corpus, so most S4 questions were answerable. Schema 3 holds out, with the seeded lessons, every evidence passage that shares a whole sentence (at least 60 normalized characters) or 30% of its 8-word shingles with held-out text, repeated to a fixed point (copies of copies; 5 rounds, 692 passages: SciQ 508, TQA 183, OpenBookQA 1), and a TQA lesson with half its topics held out this way leaves whole. A question whose evidence is all held out becomes an S4 candidate (`question_whose_evidence_copies_a_held_out_lesson`); one whose evidence is only partly held out is quarantined (`evidence_partly_held_out`, 1,726), because its answer may be gone. The manifest's `s4_leak_check` confirms no S4 candidate shares such a sentence with the remaining corpus (0 of 1,754). Against schema 1 (`normalized-public-v1`, superseded) schema 2 and 3:

- keeps the **whole syllabus** as evidence: all 1,076 TQA lessons (5,001 topics), all 1,326 OpenBookQA book facts from `Data/Main/openbook.txt` and all SciQ support paragraphs, whether or not a question about them survives quarantine;
- treats OpenBookQA's open book as one corpus that every official split shares by design (`shared_corpus_sources`), keeps its official splits and checks leakage per question. Schema 1 had quarantined 481 of 500 OpenBookQA test questions for sharing book facts;
- rephrases TQA true/false statements as "Is it true that …?" (Yes/No) and matching definitions as 'What term means "…"?', keeping the upstream text, options and gold in metadata;
- carries **provisional slice candidates** instead of a blanket S5: S1 (TQA, SciQ), S2 (OpenBookQA), S3 (template "Why is it that …?" questions over TQA statements whose upstream gold is *false*, with the correction "It is not true that …" as provisional gold) and S4 (the questions of a seeded 10% of TQA lessons held out of the corpus).

Retained test-split candidates (schema 3): S1 2,090 · S2 471 · S3 192 · S4 293 (targets 1,000 · 500 · 300 · 300 + 100 far). S3 is bounded by TQA's 257 verified-false test statements, less those whose lesson is now partly held out (schema 2 had 222); S4 by the 10% hold-out plus the questions whose evidence copies it (`--held-out-fraction` changes it, before any review). The far out-of-syllabus set is not built; supply it as a reviewed release file. Counts are preparation counts, not achieved quotas or results.

Unsupported diagram questions, missing/unresolved records, duplicate questions and source/evidence groups crossing official splits are quarantined. Official DEV/TEST membership is preserved; only original TRAIN groups supply reserved Platt/CRC calibration groups. Every row keeps `requires_slice_review=true`: upstream answer keys and template candidates do not establish curriculum answerability, premise correctness or EduRel taxonomy. Strict execution rejects unreviewed rows.

The schema-3 import is `data/datasets/public-curriculum-v3-20261023`: draft corpus **7**, textbooks 12–14, 21,996 chunks and **1,129 held-out lesson records** (the 90 seeded TQA lessons and every copy of their text, excluded from retrieval); its retrieval and scope indexes are built. The schema-2 import (`public-curriculum-v2-20261022`, draft corpus 6) is superseded and its review task 6 is closed.

For a fresh preparation directory, the repeatable workflow is:

```powershell
.\.venv\Scripts\python.exe manage.py prepare_public_sources
.\.venv\Scripts\python.exe manage.py normalize_public_sources --source-root ..\data\datasets\public --output-dir ..\data\datasets\normalized-public-NEW
.\.venv\Scripts\python.exe manage.py import_public_curriculum --bundle ..\data\datasets\normalized-public-NEW --output-dir ..\data\datasets\linked-public-NEW --prefix "Public Sources NEW" --dry-run
.\.venv\Scripts\python.exe manage.py import_public_curriculum --bundle ..\data\datasets\normalized-public-NEW --output-dir ..\data\datasets\linked-public-NEW --prefix "Public Sources NEW"
```

The curriculum importer creates only a new namespaced Subject/Textbooks/Chapters/Lessons/Chunks and draft corpus, plus linked question files. Evidence contains no question, choices or gold-answer fields. It creates no research Dataset rows, refuses prefix/output reuse, and retains review-required flags. Chapter order is mechanical, not a validated teaching sequence. Review scope, grade, premise/answerability/slice labels and intended release sampling before separately freezing and importing the research release. SciQ is noncommercial; preserve the distinct upstream licenses rather than assigning one blanket license to the combined bundle.

The schema-1 import is retained under `data/datasets/public-curriculum-v1` (draft corpus 5). Neither import is reviewed or frozen. Do not rerun into the same namespace or output directory.

### Human review campaign

The review plan (decided 22 October 2026): every **S3 and S4** candidate is reviewed by two people and adjudicated, as the proposal requires. **S1/S2** keep their upstream answer keys in a fixed, seeded **release pool**; a seeded random **audit** of 100 questions per pool slice is reviewed the same way, and the pool is released only if each slice's audit error rate (rejected or corrected items) is at most 10%. `--quota` strata are reviewed in full, `--pool-quota` strata form the pool, and `--audit` sizes the audit sample; the pool and the audit are recorded in the campaign protocol.

**Campaign task 7** ("EduRel v1 review (corpus 7): S3/S4 full + S1/S2 audit") has this design: 1,635 questions to review (S3 602, S4 833, audit 200) and the S1/S2 release pool. It is **active**, with two reviewers (annotator accounts) assigned to every question and a separate researcher account for adjudication; far out-of-syllabus task 5 is active with the same two reviewers. It replaces task 6 (closed), whose S4 candidates were answerable. The exact command is:

```powershell
.\.venv\Scripts\python.exe manage.py prepare_dataset_review --bundle ..\data\datasets\public-curriculum-v3-20261023 --normalized-bundle ..\data\datasets\normalized-public-v3-20261023 `
  --title "EduRel v1 review (corpus 7): S3/S4 full + S1/S2 audit" `
  --quota S3:test=300 --quota S3:dev=95 --quota S3:calibration=75 --quota S3:train=240 `
  --quota S4:test=300 --quota S4:dev=125 --quota S4:calibration=105 --quota S4:train=310 `
  --pool-quota S1:test=1000 --pool-quota S1:dev=250 --pool-quota S1:calibration=210 --pool-quota S1:train=625 `
  --pool-quota S2:test=500 --pool-quota S2:dev=125 --pool-quota S2:calibration=105 --pool-quota S2:train=310 `
  --audit S1=100 --audit S2=100
```

S3 reviewers confirm the statement is false per the textbook and correct the gold; S4 reviewers confirm the remaining corpus cannot answer the question (use the corpus search page). Reviewers may see a **model suggestion** per question: suggested labels and rationale plus the closest learner-corpus passages (`suggest_review_labels`, below). It is an aid, not a label; the form never ticks the two verification checks, and the release manifest discloses how many questions carried a suggestion and how many human reviews matched it. When every item is adjudicated, freeze the corpus and build the release input:

```powershell
.\.venv\Scripts\python.exe manage.py freeze_reviewed_corpus --task 7 --name "EduRel reviewed corpus v1"
.\.venv\Scripts\python.exe manage.py build_edurel_release --task 7 --bundle ..\data\datasets\public-curriculum-v3-20261023 --normalized-bundle ..\data\datasets\normalized-public-v3-20261023 `
  --far-file ..\data\datasets\far-oos-v1-20261022\far-oos-candidates.jsonl --far-task 5 --output-dir ..\data\datasets\edurel-release-input-v1
.\.venv\Scripts\python.exe manage.py import_edurel --file ..\data\datasets\edurel-release-input-v1\release-input.jsonl --name "EduRel v1" --source EduRel `
  --revision "review-task-7" --license-note "TQA CC-BY-SA-4.0; OpenBookQA Apache-2.0; SciQ CC-BY-NC-3.0; MMLU MIT" --output-dir ..\data\datasets\edurel-v1 --corpus FROZEN_CORPUS_ID
.\.venv\Scripts\python.exe manage.py build_semantic_index --corpus FROZEN_CORPUS_ID
```

`build_edurel_release` refuses an incomplete campaign or an audit above `--max-audit-error`; it never approves anything. Check the license note against each source's actual license before importing.

**Review suggestions.** `suggest_review_labels --task 7` stores, beside each question's hashed review snapshot, the closest learner-corpus passages and a suggested decision, labels and rationale. A served local model can answer directly (`--judge` for the 7B judge), or the exact prompts are exported (`--export-prompts`) for an outside model whose answers are imported (`--import-suggestions --prompts --model-name`) after schema validation; an import may attach up to five more learner-corpus passages per question (`extra_chunk_ids`, never held-out text). A question a reviewer has already labelled is never changed. Task 7's suggestions were written by Claude Opus 5.5 (`--model-name claude-opus-5-5`) because the local 3B generator's suggestions were too often wrong (pilot of 10, `data/evaluation/review-suggestion-pilot-3b-20261023.jsonl`); the paper must state that reviewers saw model-suggested labels, and report the agreement figure from the release manifest's `model_assistance`.

**Suggestion outcome (task 7, 23 October).** All 1,635 questions carry a suggestion (`data/evaluation/review-suggestions/task7-claude-opus-5-5.jsonl`, prompts `review-prompts-task7-b-20261023.jsonl`); no human label exists yet. Suggested approvals by candidate slice: S1 93 of 100, S2 51 of 100, S3 561 of 602, S4 76 of 833. Rejections: answerable from the learner corpus 574 (S4), needs the hidden answer choices 202 (the tutor runs with `GENERATION_SHOW_ANSWER_OPTIONS=false`), unnatural or malformed 18, premise not checkable 15, other 45. An S1/S2 upstream gold is kept verbatim unless a fair grader would reject it as an answer to the open question (for example "all of the above"), because the audit counts any gold change as an upstream error; 3 audit golds are corrected. If the reviewers confirmed every suggestion, the S1 audit error would be 10.0% (passes, no margin) and the S2 audit error 49% (refused), and S4 would hold 33 test, 14 dev, 8 calibration and 21 train questions against quotas of 300 · 125 · 105 · 310. Two decisions follow, best taken before the review starts:

- **S4.** Lesson hold-out leaves most S4 questions answerable, because SciQ, OpenBookQA and the other TQA lessons cover the same science. **Decided 26 December 2026: whole topics are held out instead** (Schema 4, below).
- **S2.** OpenBookQA stems assume visible choices. If the human audit confirms an error above 10%, re-prepare S2 as `--quota` strata (all 1,040 pool questions reviewed) or drop S2; `build_edurel_release` refuses otherwise. **Decided 27 December 2026: the pool is screened before the audit** (Screened S1/S2 pool, below).

**Schema 4: whole topics held out (26 December 2026).** `normalize_public_sources --held-out-topics all` removes every passage, in all three sources, that names one of 12 topics (`HELD_OUT_TOPICS`: fungi, protists, reptiles and dinosaurs, viruses, earthquakes, volcanoes, minerals, the Moon, outer planets, magnetism, electric circuits, nuclear physics). The manifest records the word patterns and confirms that no remaining passage names a topic.

- **S4** candidates are TQA and SciQ questions that name a topic. Questions that need the hidden choices, and all OpenBookQA questions on a topic, are quarantined.
- **S3** keeps a false statement only while the lesson passage closest to it stays in the corpus. Other questions whose evidence leaves are quarantined.
- **Topics** were chosen from candidate counts per split and their cost in S3 candidates, before any system was run. This replaces the proposal's 10% lesson hold-out, so report it as a deviation.
- **Cost:** 3,352 of 18,568 passages leave the corpus (18%), and 24,086 questions are retained (schema 3: 30,220). Test candidates: S1 1,539, S2 428, S3 197, S4 184. S3 and S4 stay below the target of 300.

```powershell
.\.venv\Scripts\python.exe manage.py normalize_public_sources --source-root ..\data\datasets\public --output-dir ..\data\datasets\normalized-public-v4-20261226 --held-out-topics all
.\.venv\Scripts\python.exe manage.py import_public_curriculum --bundle ..\data\datasets\normalized-public-v4-20261226 --output-dir ..\data\datasets\public-curriculum-v4-20261226 --prefix "Public Sources v4 20261226"
```

The import is draft corpus **8** (3,352 held-out lesson records). Its first campaign, task 8, is closed and replaced by **task 9** (below). Use task 9 and the v4 paths in the freeze and release commands above.

**Screened S1/S2 pool (27 December 2026).** The S2 audit was set to fail and the S1 audit to land on the limit ("Suggestion outcome", above), mostly because questions need answer choices the tutor never shows. An AI model (Claude Opus 5.6) therefore read the S1/S2 candidates in the seeded draw order, and only the questions it kept can enter the release pool. The audit sample is drawn from that pool afterwards, so the human audit still decides alone whether S1 and S2 are released.

- **Rule.** Keep a question only if it says by itself what is asked, has one clear answer, and its stored answer is right and supported by its own passage. An S2 question must also need a second fact.
- **Result.** 2,085 S1 and 594 S2 questions are kept; 558 and 2,654 are removed (table below).
- **Shortfall.** Every S2 test and dev candidate was read, so the present sources hold no more. A score on 95 questions has a 95% margin of up to about ±10 points. More S2 test questions need another two-fact source.
- **Check.** A second AI reading of a separate random sample (40 S1, 120 S2) found no clearly bad question and about five oddly worded ones. This is an AI estimate, not a human label.
- **Do not touch the audit sample.** Reading, correcting or re-screening it before the reviewers would bias the audit. If a slice still fails, do not remove the failed questions and audit again: review that slice in full (`--quota`) or drop it.
- **Report it.** The paper must say that an AI model screened the S1/S2 questions before the human audit, and give the share removed. The release manifest carries the numbers (`pool_screening`). S1/S2 results then describe questions that are clear without choices, not the source datasets as a whole.

| Slice and split | Read | Kept | Needs the choices | Several right answers | Wrong or unsupported answer | Damaged text or needs a figure | One fact is enough |
| --- | --- | --- | --- | --- | --- | --- | --- |
| S1 test | 1,353 | 1,000 | 124 | 108 | 68 | 53 | – |
| S1 dev | 313 | 250 | 32 | 13 | 11 | 7 | – |
| S1 calibration | 242 | 210 | 8 | 9 | 10 | 5 | – |
| S1 train | 735 | 625 | 35 | 32 | 31 | 12 | – |
| S2 test | 428 | **95** (of 500) | 63 | 184 | 15 | 6 | 65 |
| S2 dev | 441 | **84** (of 125) | 49 | 243 | 7 | 10 | 48 |
| S2 calibration | 689 | 105 | 98 | 368 | 23 | 32 | 63 |
| S2 train | 1,690 | 310 | 260 | 782 | 39 | 47 | 252 |

The decisions are in `data/evaluation/pool-screening/s1-s2-claude-opus-5-6-20261227.json` (one per question); the campaign protocol stores the file's hash. `--screening` refuses a candidate without a decision, or one whose question text has changed.

```powershell
.\.venv\Scripts\python.exe manage.py prepare_dataset_review --bundle ..\data\datasets\public-curriculum-v4-20261226 --normalized-bundle ..\data\datasets\normalized-public-v4-20261226 `
  --title "EduRel v1 review (corpus 8, screened pool): S3/S4 full + S1/S2 audit" `
  --quota S3:test=300 --quota S3:dev=95 --quota S3:calibration=75 --quota S3:train=240 `
  --quota S4:test=300 --quota S4:dev=125 --quota S4:calibration=105 --quota S4:train=310 `
  --pool-quota S1:test=1000 --pool-quota S1:dev=250 --pool-quota S1:calibration=210 --pool-quota S1:train=625 `
  --pool-quota S2:test=500 --pool-quota S2:dev=125 --pool-quota S2:calibration=105 --pool-quota S2:train=310 `
  --audit S1=100 --audit S2=100 --screening ..\data\evaluation\pool-screening\s1-s2-claude-opus-5-6-20261227.json
```

**Task 9** ("EduRel v1 review (corpus 8, screened pool): S3/S4 full + S1/S2 audit") is a **draft** with no reviewers: 1,531 questions (S3 607, S4 724, audit 200). Its S3 and S4 questions are the same as task 8's. Its queue starts with the S2 audit, then S4 test, S3 test and the S1 audit.

**Online review site (26 December 2026).** Reviewers can work in a browser at https://edutriage-review.netlify.app with a personal link and nothing to install. The researcher adds reviewers and downloads their reviews on its admin page, then imports them with `import_online_reviews`, which runs the same checks as the Excel route below. It serves tasks 9 and 5, without model suggestions. Setup and import steps: [`../review-site/README.md`](../review-site/README.md).

**Reviewers on their own laptops.** Each reviewer restores a copy of the database (`backup_db.ps1`, then `restore_db.ps1`), reviews there and sends a colour-coded workbook from **Download my reviews**; the researcher adds it with **Import reviewer file** on the task page (or `import_reviews`), which checks every review against the main database and adds all or none. The task page then compares the two reviews of each question (Agree/Disagree lists, a side-by-side view, a comparison workbook with per-label agreement and Cohen's κ) and **Accept agreed** records a final decision for each question both reviewers labelled the same, through the same independent-adjudication checks. Step by step: [`two-laptop-review.md`](two-laptop-review.md).

**Review queue.** `review_queue --task N` sets the order reviewers meet the questions in and holds slices; it never changes the hashed campaign protocol or a review, and a campaign with a hold cannot complete, so no release is built from it. Task 7's queue (23 October) puts the S2 audit first (it decides S2 soonest), then S3 test, the S1 audit, and S3 dev, calibration and train: 802 open questions. **S4 (833) is on hold** pending the S4 decision; the Review progress page lists the hold as a blocker. Release it with `--release S4` once S4 is decided. In the workspace, **U** copies the suggestion, **V** ticks both checks (the reviewer's own attestation, never set by the suggestion) and **Enter** saves.

```powershell
.\.venv\Scripts\python.exe manage.py review_queue --task 7 --first S2 --first S3:test --first S1 --first S3:dev --first S3:calibration --first S3:train --hold S4
.\.venv\Scripts\python.exe manage.py review_queue --task 7                  # print the queue
.\.venv\Scripts\python.exe manage.py review_queue --task 7 --release S4     # after the S4 decision
```

If S4 is redesigned on a new corpus, the new campaign's questions carry new snapshots, so task 7's S1–S3 reviews do not transfer by themselves; carrying them over (same record, same evidence) needs a reviewed tool, not a copy.

**Far out-of-syllabus set.** `prepare_far_out_of_syllabus` took 100 short, self-contained non-science questions from 15 MMLU subjects (pinned `cais/mmlu` revision, MIT, hashes checked; seeded round-robin; `data/datasets/far-oos-v1-20261022`) and created draft **out-of-syllabus check task 5**. A far question enters the release only when at least two people independently label it "Out of syllabus".

`--corpus-scope complete` (the default) freezes the whole source syllabus minus the held-out lessons and checks each chunk's hash-bound upstream provenance. `--corpus-scope approved-evidence` freezes only lessons behind approved questions: retrieval then has almost no distractors and out-of-syllabus partly means "unreviewed", so report it as a deviation if used.

### Reviewed research release

Create the corpus version with its exact textbooks and held-out lessons, then:

```powershell
.\.venv\Scripts\python.exe manage.py freeze_corpus --corpus CORPUS_ID
```

This snapshots text/hold-outs, not precomputed semantic vectors. It refuses changed text under the same existing snapshot: create a new corpus version instead. Strict runs compare the full corpus hash as well as the learner-scoped retrieval hash.

Prepare the common source format described in [research-data-and-analysis.md](research-data-and-analysis.md). Supply real original IDs, source revisions, licenses, gold labels, explicit textbook/chapter scopes and source groups. Freeze source groups across train/dev/calibration/test before tuning. The proposal targets approximately 1,500 training, 600 development, 500 calibration and 2,400 test questions; the importer reports actual counts and never invents these questions or guarantees quotas from random ratios.

Within the calibration split, predeclare `metadata.calibration_role` as `platt_fit` or `gate_calibration`. Assign roles at the source-group level and preserve representative slices in both subsets. The importer makes separate Dataset rows for each role/slice and rejects a group appearing in both roles. Reserve enough CRC questions for the target alpha; even zero harmful releases need `1/(n+1) <= alpha`. Do not choose group assignments after seeing model results.

Use `import_edurel --dry-run` to inspect the manifest, then import into a new release directory. Use the returned dataset IDs below. Never evaluate on training/development data and label it TEST evidence.

### Faster runs (measured on this laptop)

Baselines B1–B8 do not load the GPU verifiers, so they can answer several questions at once: start the generator with `set LLAMA_PARALLEL=4` before `scripts\start_llama_server.cmd`, and run `run_experiment ... --parallel 4`. On 10 dev questions B5 took 132 s one at a time, 88 s two at a time and 75 s four at a time (1.76×). EduTriage, its ablations and B9 share the 4 GB GPU with their verifiers: two at a time gave no speed-up (140 s against 143 s, every stage twice as slow), so run them with `--parallel 1` and the server's default single slot. A question answered alongside others waits for them, so its latency and the device's peak memory are left out of that experiment's metrics; measure latency and VRAM per system on a separate sequential sample (for example 100 TEST questions with `--parallel 1`). Batched requests are not bit-identical to one at a time; each run records `concurrent_items` in its provenance. Counterfactual and route collection stay one at a time, because measured repair latency is the cost that picks the label.

### Staged evaluation (required on the 4 GB laptop)

Independent evaluation needs the evaluation NLI, AlignScore-large and, for every answer the NLI accepts, the offline 7B judge (port 8081). The judge and the generator cannot share the 4 GB GPU, and RAM cannot hold the generator, verifiers and evaluators together. Every command that evaluates therefore runs in stages; the unstaged form (the default) remains for machines that can hold everything:

| Step | Servers | Collection (triage) | Collection (B7 router) | Experiments |
| --- | --- | --- | --- | --- |
| 1. Generate | generator | `collect_counterfactuals ... --stage generate --output P.jsonl` | `train_router ... --collect --evaluation-stage generate --collection-output P.jsonl` | `run_experiment ... --staged-evaluation` |
| 2. Judge | judge only | `--stage judge --input P.jsonl` | `--evaluation-stage judge --collection-input P.jsonl` | `evaluate_experiment --experiment ID --stage judge` |
| 3. Score | none | `--stage score --input P.jsonl --output F.jsonl [--apply-metadata]` | `--evaluation-stage score --collection-input P.jsonl --collection-output F.jsonl` | `evaluate_experiment --experiment ID --stage score` |

Stop the generator window before `start_llama_server.cmd judge`, and the judge before scoring. The score stage has the GPU to itself, so run it with `EVALUATION_ALIGN_DEVICE=cuda` (10 dev questions: 69 s including model loading, against hours on the CPU); the device is part of the evaluator identity, so validate AlignScore with the same setting. Each claim (and the short answer) is scored against an independent evidence pool: its citations plus the top `EVALUATION_EVIDENCE_TOP_K` (default 5) BM25 chunks of the learner's scope. Scoring every in-scope chunk meant thousands of AlignScore-large passes per question; the pool definition is recorded with each evaluation. The judge stage stores every verdict (`JudgeVerdict`, keyed by the judge GGUF digest, the judging protocol and the exact answer/reference pair); the score stage runs the same evaluation code as unstaged runs, reads those verdicts and refuses to call a server. Tests check that staged and unstaged evaluation give identical results and labels. A staged experiment shows **Awaiting evaluation** in the app until its score stage computes the metrics. Repeat steps 2–3 safely: stored verdicts are reused, and only pending results are scored.

## 3. Collect and train

```powershell
.\.venv\Scripts\python.exe manage.py collect_counterfactuals --dataset TRAIN_ID --output ..\data\datasets\counterfactuals-v1.jsonl --seed 42 --apply-metadata
.\.venv\Scripts\python.exe manage.py train_triage --dataset TRAIN_ID --seed 42 --folds 5 --model-version research-v1 --activate
.\.venv\Scripts\python.exe manage.py collect_counterfactuals --system B9 --dataset TRAIN_ID --output ..\data\datasets\generic-counterfactuals-v1.jsonl --seed 42 --apply-metadata
.\.venv\Scripts\python.exe manage.py train_triage --variant generic --dataset TRAIN_ID --seed 42 --folds 5 --model-version generic-v1 --activate
.\.venv\Scripts\python.exe manage.py train_router --dataset TRAIN_ID --collect --collection-output ..\data\datasets\routing-outcomes-v1.jsonl --apply-metadata --output ..\data\models\adaptive_router.json --seed 42 --folds 5
```

Collection generates a draft and tries every variant-specific repair independently from that original draft. Independent gold correctness and validated AlignScore faithfulness supply labels; internal verifier scores are only features. Repair latency in milliseconds is the declared cheapest-success cost. The command refuses missing models/independent evaluators and will not manufacture mock supervision. It writes a new evidence file and only attaches metadata when `--apply-metadata` is supplied. Retain that file with the release. Full-method readiness requires all eight label classes; B9 requires its separate six classes and 13-feature schema excluding education-specific scope/premise signals. Both use grouped five-fold validation. Generic supervision is stored separately from the full-method metadata and activation preserves the other variant's policy. Small/partial fixtures remain development artifacts.

Router collection actually executes no-retrieval, single-step and multi-step routes on TRAIN under one frozen generator/corpus configuration. Independent outcomes select the least-complex successful route; all-failed questions are excluded rather than assigned a fabricated class. All three classes and grouped five-fold CV are required. Router features contain the question only, never options, gold labels or evaluation outcomes. Test source groups must not overlap router training groups.

## 4. Fit Platt, then certify CRC

```powershell
.\.venv\Scripts\python.exe manage.py run_experiment --system edutriage --dataset PLATT_ID --corpus CORPUS_ID --research --purpose platt_fit --seed 42
.\.venv\Scripts\python.exe manage.py fit_reliability --experiment PLATT_EXPERIMENT_UUID --output ..\data\models\reliability.json
.\.venv\Scripts\python.exe manage.py run_experiment --system edutriage --dataset CRC_ID --corpus CORPUS_ID --research --purpose gate_calibration --seed 42
.\.venv\Scripts\python.exe manage.py calibrate_gate --experiment CRC_EXPERIMENT_UUID --dataset CRC_ID --alpha 0.1
```

Repeat `--dataset` to combine appropriate datasets in an experiment and in `calibrate_gate`; the certificate pools all supplied CRC slices and retains every source hash. Do not select a favorable single slice to claim a population-wide guarantee.

Calibration uses the **uncensored final candidate**, including answers an old gate blocked. Intrinsic no-candidate deferrals contribute zero harmful-release loss to CRC but are explicitly excluded from Platt fitting. Wrong answers, uncorrected false premises, out-of-syllabus releases and unsupported claims/answers count as harmful. A threshold above 1 means abstain on every possible probability score. Too-small calibration sets cannot obtain a finite-sample certificate. The certificate is conditional on the usual sampling/exchangeability assumptions; software checks do not prove those assumptions.

Changing generator, verifier, embedding/reranker, policy, calibrator, full corpus or algorithm parameters invalidates the active certificate. `lambda_hat` cannot be overridden in strict run parameters.

Repeat these phases for B9 with `--system B9` and `fit_reliability --variant generic --output ..\data\models\generic-reliability.json`. Never reuse the full-method Platt artifact or gate certificate for B9. Independent evaluator/checkpoint/validation identities are also bound to the strict runtime configuration.

## 5. Run untouched tests and report

```powershell
.\.venv\Scripts\python.exe manage.py run_experiment --system edutriage --dataset TEST_ID --corpus CORPUS_ID --research --purpose test --seed 42
.\.venv\Scripts\python.exe manage.py export_research_report --experiment B3_TEST_UUID --experiment EDUTRIAGE_TEST_UUID --output ..\data\research-report-v1.json
```

Add `--csv-dir ..\data\research-report-v1` to also write the report as CSV tables (`summary`, `run_metrics`, `comparisons`, `mcnemar`, `human_agreement`); every row names the experiment UUIDs behind it, and the folder must not exist yet. Every `run_experiment --research` backs up the database before it writes anything and refuses to start without a dump (`--no-backup` skips it); `archive_experiments` keeps each finished experiment's results and metrics under `data\exports\experiments\`. The order of all of this is in [phase-9-implementation-guide.md](phase-9-implementation-guide.md).

Use matching test item IDs/seeds for every compared system. Multiple seeds quantify seed variation; the report labels single-seed intervals as item-only. `accuracy` in paired comparisons means unconditional correct release, including deferrals as false; selective accuracy is separate. Each experiment also records `correct_release_rate` explicitly alongside the legacy scored-answer accuracy. Research risk curves use uncensored candidate harmfulness, exclude intrinsic no-candidate deferrals, and retain the all-question coverage denominator.

### Ablations on the development split

The ten ablations of proposal §7.2 are registered systems (`abl_no_premise`, `abl_no_scope`, `abl_no_gate`, `abl_rules_triage`, `abl_llm_triage`, `abl_self_critique`, `abl_whole_regen`, `abl_b0`, `abl_b1`, `abl_b3`). Each one is the full method with one part removed: it inherits `edutriage`'s parameters, trained policy, Platt calibrator and certified λ̂, and its strict checks compare that inherited stack (`family_identity`) with the one the calibrator and gate were fitted on. Run them, and `edutriage` itself, with the `dev` purpose on the same DEV items and seed:

```powershell
.\.venv\Scripts\python.exe manage.py run_experiment --system edutriage --dataset DEV_ID --corpus CORPUS_ID --research --purpose dev --seed 42
.\.venv\Scripts\python.exe manage.py run_experiment --system abl_no_premise --dataset DEV_ID --corpus CORPUS_ID --research --purpose dev --seed 42
.\.venv\Scripts\python.exe manage.py export_research_report --experiment EDUTRIAGE_DEV_UUID --experiment ABL_DEV_UUID --output ..\data\ablation-report-v1.json --paper-ready
```

Dev runs are `evidence_scope: "dev"`: the UI shows them as "Ablation ready (dev)", a report refuses to mix them with test runs, and the human study accepts test runs only. The gate's guarantee is certified for the full method; under an ablation that changes the reliability distribution the realized risk is a measurement, not a bound. The LLM-triage ablation never falls back to rules in strict mode: an unusable decision is counted and becomes `accept`. Claim repair now names the unsupported sentences to the generator; the whole-regeneration ablation rewrites without that pointer. The verifier swap, generator-scale and second-family studies change the model stack, so they are separate experiments with a different generator or verifier configuration, not system keys. The study generators are pinned catalog roles (`prepare_research_models --role generator_scale_1_5b --role generator_scale_4b --role generator_second_family --download`, about 5.6 GB); serve one by setting `GENERATOR_MODEL_PATH` and `LLM_MODEL` before `start_llama_server.cmd`, with `LLAMA_EXTRA_ARGS=--reasoning-budget 0` for Qwen3-4B so it runs non-thinking. Each study needs its own trained policy and calibration if EduTriage's gate is part of the comparison.

Use repeated `--metric` for additional citation, claim-support, token, readability or VRAM bootstrap comparisons. Undefined metrics remain null. Full-study export with `--paper-ready` requires recorded eligible runtime evidence, 10,000 resamples, real blinded 150-response ratings for each of B3/B9/EduTriage and 200 resolved automatic-versus-human judge-validation pairs; attach actual annotation tasks with `--annotation-task`. Targets/assignments do not count as completed human work. No paper-quality numbers or human labels were fabricated in this implementation.

### Prepare the real blinded human study

After completing eligible aligned TEST experiments for B3, B9 and EduTriage:

```powershell
.\.venv\Scripts\python.exe manage.py prepare_human_study --experiment B3_UUID --experiment B9_UUID --experiment EDUTRIAGE_UUID --seed 42
.\.venv\Scripts\python.exe manage.py prepare_human_study --experiment B3_UUID --experiment B9_UUID --experiment EDUTRIAGE_UUID --seed 42 --create
```

The default is a read-only deterministic plan. `--create` explicitly creates two draft, blinded, unassigned tasks: 150 paired questions/system (450 responses, including deferrals) and 200 randomly selected scored released answers for judge validation. Automatic verdicts and system identities are not placed in annotator payloads. Frozen source text, corpus evidence, generation seeds, model attestations and current persisted readiness are checked; a stale metric snapshot cannot make an ineligible run pass. Duplicate creation is refused. No human ratings are generated.

To assign work, repeat `--annotator EMAIL` for two or three actual active annotator accounts; each receives the full overlapping task so agreement can be assessed. `--activate` additionally requires `--create` and explicit annotators. Keep the sampling seed predeclared, complete independent ratings and adjudication, then export with the two returned task IDs. Ratings for correctness, helpfulness, premise handling and grade appropriateness use 1–5 scales and are reported with ordinal Krippendorff's α (checked against Krippendorff's 2011 worked example); judge validation is an independent binary correctness decision against the supplied reference and learner scope, reported with Cohen's κ.

## References for implementation choices

- [Conformal Risk Control](https://arxiv.org/abs/2208.02814)
- [MiniCheck upstream](https://github.com/Liyan06/MiniCheck)
- [AlignScore upstream](https://github.com/yuh-zha/AlignScore)
- [BGE model card](https://huggingface.co/BAAI/bge-small-en-v1.5)
- [SentenceTransformer API](https://www.sbert.net/docs/package_reference/sentence_transformer/model.html)
- [llama.cpp server properties](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
