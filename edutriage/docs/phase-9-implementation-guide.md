# Phase 9: experiments, hardening and the paper's evidence

- **Date:** 22 October 2026
- **Scope:** implementation plan §9, Phase 9 (research weeks 7–12), for the real research system. Demo polish (seed data, demo video, screenshots) is **out of scope** by decision on 22 October 2026: the app exists to produce paper evidence.
- **Done when:** every number in the paper can be traced to an experiment in the app and exported as CSV.

Phase 9 has two halves. The **engineering** half is built and tested (section 1). The **research** half is a fixed run order that only people and the GPU can execute (section 2). It needs no new code, and each stage names the command that does it. The full arguments live in [research-ready-runbook.md](research-ready-runbook.md); this guide gives the order, the owner and the exit check, and does not repeat them.

## 1. Built in this phase

| Plan item | What was built | Use it | Tests |
| --- | --- | --- | --- |
| Backup before every major run | `run_experiment --research` takes a `pg_dump` **before it writes anything** and refuses to start if the dump fails. Dumps go to `data\backups\pre-run\` (never pruned); the file name is recorded in the experiment's notes. `--no-backup` skips it deliberately. | Automatic. Needs `PG_BIN` in `backend\.env` (already set). | `tests/test_research_archive.py` |
| Nightly backups | `scripts\nightly_archive.cmd` runs `backup_db.ps1` (newest 7 nightly dumps kept), then `archive_experiments`; log in `data\backups\nightly.log`. `scripts\register_nightly_archive.ps1` registers it with Task Scheduler (daily 02:30, `-At` to change, `-Remove` to undo). | Run the register script **once** (stage 0). | Verified end to end on 22 Oct: 16.9 MB dump, 4 experiments archived |
| CSV exports of finished experiments | `manage.py archive_experiments` writes `data\exports\experiments\<uuid>\snapshot-<id>\` with `results.csv`, `metrics.json` and `experiment.json` (system, params, datasets with content hashes, corpus, generator, seed, run config). It never rewrites; re-scoring adds a new `snapshot-<id>` folder. The per-experiment CSV (also the experiment page's download) gained traceability columns: `experiment_id, system_key, seed, dataset_id, slice, run_id, premise_detected, reliability, failure_type, judge_source, judge_label` (appended, so the old columns keep their positions). | Nightly, or by hand. | `tests/test_research_archive.py` |
| Every paper number traceable as CSV | `export_research_report --csv-dir DIR` writes the report as flat tables: `summary`, `run_metrics` (each metric and per-slice metric with its CI, per experiment), `comparisons` (paired bootstrap), `mcnemar` (with Holm p-values) and `human_agreement` (α, κ, judge validation). Every row names its experiment UUIDs. The folder must be new; it is never overwritten. | Stage 10. | `tests/test_research_archive.py` |
| Performance hot spots | The experiment list (polled every 3 s while an experiment runs) ran a metrics query and a corpus query per experiment: now a constant number of queries. The health page's queue (polled every 5 s) ran a question query per waiting run: now constant. The run page (polled about once a second while a question runs) and the queue no longer load each run's ~10 KB runtime provenance. The compare page reads only the columns its curves use and counts failure types once per system. New index `tutor_pipelinerun (status, finished_at)` for the health page's latest-runs query (migration `tutor 0004`). | `manage.py migrate` | `tests/test_query_performance.py` |
| Laptop measurements on the health page (left over from Phase 8) | System health shows **Measured performance**: the newest `pilot_generator` file (generated tokens/s, draft latency p50/p95 and peak device VRAM next to the proposal's estimates, attestation, build) and the last 20 real runs (end-to-end latency p50/p95, throughput, peak VRAM). Only default-named pilot files count (`pilot-generator-YYYYMMDD.json`), so a diagnostic copy never stands in. Throughput no longer counts mock runs, whose token counts are scripted. | Open System health. | `tests/test_health_performance.py`, `system-health.test.tsx` |
| Human evaluation in the annotation tool | Already built: `prepare_human_study` creates blinded `response_rating` (1–5 scales) and `judge_validation` tasks; the report computes ordinal Krippendorff's α and Cohen's κ. Nothing new was needed. | Stage 9. | `tests/test_human_study_preparation.py` |

### Decisions taken (review them)

1. **Stored trace payloads are not trimmed.** The `gate` step's payload holds the uncensored candidate and the reliability features. The experiment runner evaluates that candidate, `fit_reliability` reads those features, and `prepare_human_study` reads `chunk_ids`. Trimming them would break calibration and the human study. Payloads are small (largest about 1.6 KB, measured on 22 Oct). The heavy column is the ~10 KB runtime provenance per run, and that is now kept out of every polled endpoint instead.
2. **No new result-filter indexes.** An experiment has at most about 2,400 results. The results filters (outcome, correct, harmful, slice) all start from `experiment_id`, which the existing `(experiment, outcome, is_correct, is_harmful)` and unique `(experiment, dataset_item)` indexes cover. Add more only if a measured query is slow.
3. **A research run without a backup is refused, not warned about.** A crashed overnight run must never cost recorded results. `--no-backup` exists for when the dump itself is the problem.

## 2. The research run order

Each stage lists who does it and its exit check. Commands run from `edutriage\backend` in the research settings (`scripts\start_research.cmd`). Every evaluating step is staged (runbook, "Staged evaluation").

### Stage 0: once, before anything else (engineering, 5 minutes)

```powershell
powershell -ExecutionPolicy Bypass -File ..\scripts\register_nightly_archive.ps1
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py research_preflight
```

Exit: the task "EduTriage nightly archive" exists (`Get-ScheduledTask "EduTriage nightly archive"`), the migration applied, and the preflight lists only the gaps stages 1–6 close.

### Stage 1: review campaign, release, frozen corpus (team, then engineering)

Runbook §2, "Human review campaign" and "Reviewed research release". Tasks 7 (1,635 questions) and 5 (100) are active with two reviewers each and a researcher adjudicating; reviewers see model-suggested labels and the closest learner-corpus passages (disclosed in the release). Watch the audit meter on the Review progress page. Then run `freeze_reviewed_corpus --task 7` → `build_edurel_release --task 7` → `import_edurel` → `build_semantic_index` for the frozen corpus.

Task 7 replaces task 6: the schema-2 corpus still contained copies of the held-out S4 lessons (only 30 of 744 S4 candidates were clean), so schema 3 of the normalization holds the copies out too and corpus 7 / task 7 were rebuilt on it (runbook §2).

Exit: research-ready gate boxes 1–2 in [research-preparation-status.md](research-preparation-status.md) are ticked, and the train, calibration (`platt_fit` / `gate_calibration`), dev and test dataset IDs are written down.

### Stage 2: premise-check threshold (team decision on dev data)

Measure the premise check's false-positive rate on S1/S2 dev questions (`premise_precision`, `premise_detection`) and record whether its 0.5 threshold is calibrated on dev. Record the decision before any calibration run: changing it later invalidates the gate certificate.

### Stage 3: collect and train (engineering, overnight)

Runbook §3: staged `collect_counterfactuals` (full method and `--system B9`) → `train_triage` (both variants, five-fold grouped CV) → `train_router --collect` for B7.

Exit: gate boxes "Triage policies trained" and "B7 router trained".

### Stage 4: Platt, then CRC (engineering)

Runbook §4, for EduTriage and separately for B9. Each `run_experiment --research` here backs up first.

Exit: `fit_reliability` and `calibrate_gate --alpha 0.1` succeeded for both; the gate boxes are ticked.

### Stage 5: ablations on dev (engineering)

Runbook "Ablations on the development split": `edutriage` and the ten `abl_*` systems on the same DEV items and seed, then `evaluate_experiment` (judge, score), then:

```powershell
.\.venv\Scripts\python.exe manage.py export_research_report --experiment EDUTRIAGE_DEV --experiment ABL_... `
  --output ..\data\reports\ablation-v1.json --csv-dir ..\data\reports\ablation-v1 --paper-ready
```

### Stage 6: freeze the environment (engineering, before any TEST run)

```powershell
.\.venv\Scripts\python.exe manage.py research_preflight --strict
.\.venv\Scripts\python.exe -m pip freeze > ..\data\reports\pip-freeze-v1.txt
git tag research-v1
cmd /c ..\scripts\nightly_archive.cmd
```

Exit: preflight passes, the package list and tag exist, and the log shows a fresh backup.

### Stage 7: TEST runs (engineering, overnight)

One staged TEST run per system on the same TEST datasets and seed: `edutriage`, `B1`–`B9`. More seeds if time allows; the report resamples seeds hierarchically.

```powershell
.\.venv\Scripts\python.exe manage.py run_experiment --system B5 --dataset TEST_ID --corpus CORPUS_ID --research --purpose test --seed 42 --staged-evaluation --parallel 4
.\.venv\Scripts\python.exe manage.py evaluate_experiment --experiment UUID --stage judge   # judge server only
.\.venv\Scripts\python.exe manage.py evaluate_experiment --experiment UUID --stage score   # no server
```

B1–B8 can use `--parallel 4` with `LLAMA_PARALLEL=4`; EduTriage and B9 run with `--parallel 1`. Parallel runs leave latency and VRAM out of their metrics, so measure those per system on a separate sequential sample (for example 100 TEST questions, `--parallel 1`). The health page's "Recent real runs" panel is a live check, not the paper's number.

### Stage 8: scale and second-family studies (engineering, optional for time)

These are separate experiments with a different generator, not system keys (runbook, end of "Ablations"). Serve the study model (`GENERATOR_MODEL_PATH`, `LLM_MODEL`), run `pilot_generator --rounds 3 --attest` so the health page shows that model's speed and VRAM, and train and calibrate again if the gate is part of the comparison.

### Stage 9: blinded human study (team)

Runbook "Prepare the real blinded human study": `prepare_human_study --create` with two or three `--annotator` accounts, rate in the annotation tool, then adjudicate judge-validation disagreements.

Exit: 150 rated responses per system for B3, B9 and EduTriage, and 200 resolved judge-validation pairs.

### Stage 10: export the paper's evidence (engineering)

```powershell
.\.venv\Scripts\python.exe manage.py export_research_report --experiment B1_TEST ... --experiment EDUTRIAGE_TEST `
  --annotation-task RATING_TASK --annotation-task JUDGE_TASK `
  --output ..\data\reports\paper-v1.json --csv-dir ..\data\reports\paper-v1 --paper-ready
.\.venv\Scripts\python.exe manage.py archive_experiments
```

Exit: the paper-ready export succeeds, and every number in the paper's tables is copied from a row of `data\reports\paper-v1\*.csv` or `ablation-v1\*.csv`.

## 3. Tracing a number in the paper

1. A table cell comes from a row in `paper-v1\run_metrics.csv` (or `comparisons.csv`, `mcnemar.csv`, `human_agreement.csv`), and that row names the experiment UUID(s).
2. `data\exports\experiments\<uuid>\snapshot-<id>\` holds that experiment's per-item `results.csv`, the exact `metrics.json` and `experiment.json` (what ran: datasets with content hashes, corpus, generator, seed, run config).
3. The experiment page in the app (`/research/experiments/<uuid>`) shows the same run, with every item's trace in the inspector.
4. The experiment's notes name its pre-run backup in `data\backups\pre-run\`, so the database as it was before the run can be restored (backend README, "Backups").

## 4. Checklist

- [x] Pre-run backup for every research run; nightly backup and archive scripts
- [x] Per-experiment CSV with traceability columns; immutable experiment archive
- [x] Report CSV tables naming the experiments behind each number
- [x] Performance hot spots fixed (list and queue N+1, provenance kept off polled endpoints, compare page, run index)
- [x] Laptop measurements on the health page (Phase 8 leftover)
- [x] Stage 0 (22 Oct 2026): migration `tutor 0004` applied; "EduTriage nightly archive" registered (daily 02:30) and test-run through Task Scheduler (result 0, 16.9 MB dump); preflight with the research settings reports only the gaps stages 1–4 produce: frozen datasets, trained triage (full, generic), reliability calibrators (full, generic), B7 router, certified gates (EduTriage, B9)
- [x] Stage 1 set-up (23 Oct 2026): S4 copy leak fixed (schema 3, corpus 7, indexes built); review task 7 created and, with task 5, activated for two real reviewers plus a researcher adjudicator; model-suggested labels prepared for reviewers
- [ ] Stage 1 review — people: set the three passwords, review tasks 7 and 5, adjudicate
- [ ] Stages 2–10 (team and GPU), each after the one before
