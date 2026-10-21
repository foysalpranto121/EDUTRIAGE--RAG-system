# Research execution: implemented workflow and remaining evidence

The research workflow is implemented, but the current local installation is **not yet paper evidence**. Demo records and stub tests are deliberately excluded. The real generator/verifier/evaluator checkpoints, licensed benchmark release, trained research artifacts, laptop measurements and human study must still be supplied and executed.

## What is implemented

| Proposal component | Available implementation | What still needs a real run |
| --- | --- | --- |
| Retrieval | Local BGE-style embeddings, BM25, RRF, cross-encoder reranking; B2 dense-only | Install pinned checkpoints and benchmark retrieval |
| Scope | Learner-book/chapter and held-out-lesson filtering before ranking; spaCy noun phrases, lemma/cosine rule at 0.8 | Install local spaCy/embedding models; validate scope labels |
| Verification | Three-way NLI premise/answer checks and binary claim support, explicit label mapping, fail-closed strict mode | Install meaningful-label NLI and MiniCheck checkpoints |
| Triage | All-six-repair counterfactual collection from the same draft; measured repair cost; eight-action LightGBM, grouped five-fold CV, <1 MB booster | Collect real TRAIN supervision and activate the trained artifact |
| Reliability/gate | Fitted scalar Platt calibration; separate group-disjoint CRC subset; joint harmful-release loss with `(harmful + 1)/(n + 1)` correction | Run both calibration phases with independent candidate labels |
| Independent evaluation | Normalized exact match, separate NLI, offline LLM adjudication on disagreements, local AlignScore-head adapter; claim/citation scores and approximate FK grade | Install evaluator weights, validate against human judgements |
| Measurements | Actual calls/tokens/seed/server model, pipeline latency and optional device-wide VRAM polling | Measure the real laptop workload; no mock cost can satisfy readiness |
| Analysis | Frozen attributed releases; exact paired McNemar, 10,000 paired bootstrap resamples, Holm correction; human agreement/count checks | Run matching item IDs/seeds and complete the blinded ratings |
| Provenance | Saved per-run model/corpus/config identities and evaluation snapshots; no retrospective upgrade from current settings | Retain immutable input/model artifacts alongside reports |

The remaining baseline-specific gaps are explicit: B7 still uses a heuristic rather than a separately trained Adaptive-RAG router, and B9 is not paper-ready without separately attested generic-triage supervision. Readiness refuses to hide these differences. The custom AlignScore adapter uses the released encoder/three-way head and max-over-200-word chunks; it must be validated against the official implementation before claiming exact numerical reproduction. FK syllables use a documented vowel-group approximation. VRAM is GPU-0 **total device usage**, including display/other processes, not isolated process allocation.

## 1. Check this installation

Run commands from `edutriage/backend`:

```powershell
.\.venv\Scripts\python.exe manage.py research_preflight
```

The check inventories installed packages and local file hashes without downloading or loading large models. It always says `research_ready: false` because inventory is not proof of execution. Add `--strict` for a failing exit status when prerequisites are missing. CPU training dependencies have been installed locally; the heavyweight neural packages/checkpoints have not been installed by this implementation.

Optional dependencies are in `requirements-research.txt`. Install an appropriate CPU/CUDA PyTorch build for the machine, then the remaining requirements. Record the resolved versions and each model's upstream revision/license; the ranges in the requirements file are not a reproducibility lock. Never enable `trust_remote_code` for unreviewed weights. Runtime model adapters load local files only.

Keep the existing demo `.env` unchanged until real prerequisites are available. Set these in a dedicated research shell/config:

```text
PIPELINE_MODE=real
RETRIEVAL_BACKEND=semantic
VERIFIER_BACKEND=neural
RESEARCH_MEASURE_GPU=true
EVALUATION_FAITHFULNESS_BACKEND=alignscore
LLM_SERVER_URL=http://localhost:8080
LLM_MODEL=qwen2.5-3b-instruct
EVALUATION_JUDGE_URL=http://localhost:8081
EVALUATION_JUDGE_MODEL=YOUR_SEPARATE_OFFLINE_JUDGE_ALIAS
```

The generator server must report the configured alias and an absolute GGUF `model_path` through `/props`. Start both local servers with absolute model paths; strict execution hashes that reported file and compares it to the configured artifact. Do not replace weight files while a server is running. Point `GENERATOR_MODEL_PATH` at the actual Qwen2.5-3B-Instruct Q4_K_M GGUF being served. Configure the other paths as needed; defaults are:

```text
data/models/embedding/                 local BAAI/bge-small-en-v1.5 files
data/models/reranker/                  local cross-encoder/ms-marco-MiniLM-L-6-v2 files
data/models/nli/                       internal meaningful-label three-way DeBERTa checkpoint
data/models/claim_support/             MiniCheck classifier/tokenizer
data/models/scope_nlp/                 local spaCy English pipeline with noun chunks
data/models/generator.gguf
data/models/reliability.json
data/evaluation/nli/                   different evaluator weights, not copied internal NLI
data/evaluation/AlignScore-large.ckpt
data/evaluation/roberta-large/          local tokenizer/base encoder files
data/evaluation/judge.gguf              separate offline judge artifact
```

For MiniCheck checkpoints with generic `LABEL_0/LABEL_1` names, set `CLAIM_SUPPORT_LABEL_INDEX` from the checkpoint's documented supported class; do not guess. `EVALUATION_JUDGE_MODEL_PATH` must identify the separate judge artifact. Offline judging costs are recorded separately from learner-pipeline costs. Large evaluators can exceed laptop RAM; validate capacity first and do not infer hardware feasibility from unit tests.

## 2. Freeze the corpus and data

Create the corpus version with its exact textbooks and held-out lessons, then:

```powershell
.\.venv\Scripts\python.exe manage.py freeze_corpus --corpus CORPUS_ID
```

This snapshots text/hold-outs, not precomputed semantic vectors. It refuses changed text under the same existing snapshot: create a new corpus version instead. Strict runs compare the full corpus hash as well as the learner-scoped retrieval hash.

Prepare the common source format described in [research-data-and-analysis.md](research-data-and-analysis.md). Supply real original IDs, source revisions, licenses, gold labels, explicit textbook/chapter scopes and source groups. Freeze source groups across train/dev/calibration/test before tuning. The proposal targets approximately 1,500 training, 600 development, 500 calibration and 2,400 test questions; the importer reports actual counts and never invents these questions or guarantees quotas from random ratios.

Within the calibration split, predeclare `metadata.calibration_role` as `platt_fit` or `gate_calibration`. Assign roles at the source-group level and preserve representative slices in both subsets. The importer makes separate Dataset rows for each role/slice and rejects a group appearing in both roles. Reserve enough CRC questions for the target alpha; even zero harmful releases need `1/(n+1) <= alpha`. Do not choose group assignments after seeing model results.

Use `import_edurel --dry-run` to inspect the manifest, then import into a new release directory. Use the returned dataset IDs below. Never evaluate on training/development data and label it TEST evidence.

## 3. Collect and train

```powershell
.\.venv\Scripts\python.exe manage.py collect_counterfactuals --dataset TRAIN_ID --output ..\data\datasets\counterfactuals-v1.jsonl --seed 42 --apply-metadata
.\.venv\Scripts\python.exe manage.py train_triage --dataset TRAIN_ID --seed 42 --folds 5 --model-version research-v1 --activate
```

Collection generates a draft and tries every repair independently from that original draft. Independent gold correctness and AlignScore faithfulness supply labels; internal verifier scores are only features. Repair latency in milliseconds is the declared cheapest-success cost. The command refuses missing models/independent evaluators and will not manufacture mock supervision. It writes a new evidence file and only attaches metadata when `--apply-metadata` is supplied. Retain that file with the release. Full-method readiness requires all eight label classes and grouped five-fold validation; small/partial fixtures remain development artifacts.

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

## 5. Run untouched tests and report

```powershell
.\.venv\Scripts\python.exe manage.py run_experiment --system edutriage --dataset TEST_ID --corpus CORPUS_ID --research --purpose test --seed 42
.\.venv\Scripts\python.exe manage.py export_research_report --experiment B3_TEST_UUID --experiment EDUTRIAGE_TEST_UUID --output ..\data\research-report-v1.json
```

Use matching test item IDs/seeds for every compared system. Multiple seeds quantify seed variation; the report labels single-seed intervals as item-only. `accuracy` in paired comparisons means unconditional correct release, including deferrals as false; selective accuracy is separate. Each experiment also records `correct_release_rate` explicitly alongside the legacy scored-answer accuracy. Research risk curves use uncensored candidate harmfulness, exclude intrinsic no-candidate deferrals, and retain the all-question coverage denominator.

Use repeated `--metric` for additional citation, claim-support, token, readability or VRAM bootstrap comparisons. Undefined metrics remain null. Full-study export with `--paper-ready` requires recorded eligible runtime evidence, 10,000 resamples, real blinded 150-response ratings for each of B3/B9/EduTriage and 200 resolved automatic-versus-human judge-validation pairs; attach actual annotation tasks with `--annotation-task`. Targets/assignments do not count as completed human work. No paper-quality numbers or human labels were fabricated in this implementation.

## References for implementation choices

- [Conformal Risk Control](https://arxiv.org/abs/2208.02814)
- [MiniCheck upstream](https://github.com/Liyan06/MiniCheck)
- [AlignScore upstream](https://github.com/yuh-zha/AlignScore)
- [BGE model card](https://huggingface.co/BAAI/bge-small-en-v1.5)
- [SentenceTransformer API](https://www.sbert.net/docs/package_reference/sentence_transformer/model.html)
- [llama.cpp server properties](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
