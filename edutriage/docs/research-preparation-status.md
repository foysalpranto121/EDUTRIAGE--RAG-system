# Research preparation status — 27 December 2026 (sixth update)

**Sixth update (27 December).** The S1/S2 release pool is now screened. An AI model read the candidates in draw order and removed those that need the hidden answer choices, have several right answers, or have a wrong or unsupported answer (runbook §2, "Screened S1/S2 pool"). The result is **task 9** (draft, 1,531 questions: S3 607, S4 724, S1/S2 audit 200), which replaces task 8 (closed). The S2 test set shrinks to 95 questions (planned: 500), so its results will be less exact. Reviewers now work online: https://edutriage-review.netlify.app serves tasks 9 and 5. No reviewer has been added yet, and the audit has not started.

**Fifth update (26 December).** S4 is redesigned: schema 4 holds out 12 whole topics (every passage of every source that names one) instead of a random 10% of lessons (runbook §2, "Schema 4"). New bundle `normalized-public-v4-20261226`, draft corpus **8**, and draft review **task 8** (1,531 questions: S3 607, S4 724, S1/S2 audit 200). S4 test candidates are 184 and S3 test candidates 197. In a seeded sample of 45 S4 test questions, read by Claude against the closest remaining passages, about 35 (78%) looked unanswerable; the same share under schema 3 was 9%. That is an AI reading, not a label. Task 7 and its 2 human reviews are untouched and still active.

**Still to do, in order.** (1) Add two reviewers on the review site's admin page, and send each one their link with `EduTriage_Reviewer_Guide.pdf`. (2) Import any task 7 reviews made on the reviewers' laptops, then close task 7. (3) When the reviewers finish, download their reviews, activate task 9, and run `import_online_reviews` with `--dry-run` first ([`../review-site/README.md`](../review-site/README.md)). (4) Adjudicate, freeze corpus 8, build its indexes, then build the release. The sections below describe task 7 and corpus 7; read them as task 9 and corpus 8.

**Fourth update (23 October).** The S4 slice was broken at the source: SciQ support paragraphs and other TQA books still held copies of the "held-out" lessons, so only 30 of the 744 S4 review candidates had none of their lesson's sentences left in the corpus. Schema 3 of the normalization holds those copies out too (runbook §2); in the new corpus 7, 535 of 833 S4 candidates share no sentence with the learner corpus, and the rest share only short generic sentences (2 above a quarter of their lesson). Review task 6 is closed and replaced by task 7, which is **active** with two real reviewers assigned to every question (task 5 likewise) and a researcher account to adjudicate. Reviewers see model-suggested labels (Claude Opus 5.5), disclosed in the release manifest.

**Suggestions complete (23 October).** Every task-7 question carries a suggestion (no human label yet). They predict two shortfalls the team should decide on before reviewing (runbook, "Suggestion outcome"): only 76 of 833 S4 candidates look unanswerable from the learner corpus (33 test against 300), and 49 of the 100 S2 audit questions need the hidden answer choices, which would fail the 10% audit (S1 projects to exactly 10.0%). The team chose a faster human review: task 7's queue now starts with the S2 audit, then S3 test and the S1 audit (802 open questions), with **S4 on hold** until it is decided (`review_queue`, runbook "Review queue"), and the workspace has U / V / Enter shortcuts.

Implementation and preparation are verified below. This is **not a paper-ready result or a completed research study**: no research experiment has run, no model has been trained, no gate certified and no human label collected. The demo configuration (`PIPELINE_MODE=mock`) is unchanged.

"Team" marks work only people can do; "Engineering" marks work in this repository. Commands run from `edutriage\backend` with the research settings (`scripts\start_research.cmd`); every evaluating step uses staged evaluation (runbook, "Staged evaluation"); full arguments are in the runbook.

| Area | Implemented / verified | Still required | Next update |
| --- | --- | --- | --- |
| Public sources | Attributed TQA text, OpenBookQA and SciQ downloads with source hashes/licenses | Observe source-specific license conditions | **Team:** check each source's license page against the `--license-note` given to `import_edurel`, and state the conditions (SciQ is non-commercial) in the paper. |
| EduRel candidates (schema 3) | 30,220 retained questions; whole syllabus as evidence (1,076 TQA lessons, 1,326 OpenBookQA facts, all SciQ supports); OpenBookQA official splits restored; open-form TQA questions; S1/S2/S3/S4 slice candidates; seeded 10% TQA lesson hold-out **plus every copy of its text** (692 passages; `s4_leak_check` 0 of 1,754) | Human review of every research item. Test candidates: S3 192 (was 222: lessons now partly held out are quarantined) and S4 293 (was 204) against 300 each | **Team:** review through tasks 7 and 5 (row below). Nothing else changes in the candidates before the release. |
| Review campaign | Stratified `--quota SLICE:SPLIT=N` selection; **task 7 active** (1,635 to review: S3 602, S4 833, S1/S2 audit 200) and **task 5 active** (100 far), two reviewer accounts assigned to every question, one researcher account to adjudicate; model-suggested labels with the closest learner-corpus passages on all 1,635 questions (an aid, disclosed in the release manifest; suggested approvals S1 93, S2 51, S3 561, S4 76); live Review progress page | Two real reviews per item, adjudication, export; an S4 decision (hold out more, or a smaller slice reported as a deviation) | **Team:** decide S4 (on hold, 833 questions; then `review_queue --task 7 --release S4`) and S2 if its audit fails, as the runbook's "Suggestion outcome" sets out. **Now:** set the three passwords (`manage.py changepassword EMAIL`) and send them privately; reviewers work through **My tasks**; the researcher adjudicates on each task's Review progress page (the release is refused above 10% audit error). **Then:** `build_edurel_release` → `import_edurel` (train, calibration, dev and test datasets). |
| Curriculum | Draft corpus **7**, textbooks 12–14, 21,996 chunks, 1,129 held-out lesson records excluded from retrieval; retrieval and scope indexes built for corpus 7 (23 October). Corpus 6 and task 6 are superseded | Freeze after review (`freeze_reviewed_corpus`, complete-syllabus scope) | **Engineering, after the review:** `freeze_reviewed_corpus --task 7 --name "EduRel reviewed corpus v1"`, then `build_semantic_index --corpus NEW_ID` (both indexes, about 8 minutes on the GPU); import the release against that corpus (`import_edurel --corpus NEW_ID`). |
| Generation | Qwen2.5-3B-Instruct Q4_K_M GGUF hash-verified; llama.cpp b11493 (Windows CUDA 13.4, release digests checked); `scripts\start_llama_server.cmd`; week-1 pilot (below); bounded schemas; cited-sentence grammar | Pilot with full-length retrieval prompts during the first real runs | **Engineering:** re-run `pilot_generator --rounds 3 --attest` with today's grammar, then 50 dev questions: count JSON failures, truncations and `non_sentences_dropped`; measure seconds per question to fix the compute budget (warm answers took 5–30 s today). |
| Verification/evaluation | All verifier and evaluator weights downloaded and hash-checked; internal NLI, MiniCheck claim support and the semantic scope check execute on the GPU in fp16 (fp16 matches fp32); correctness protocol of proposal §7.3; official AlignScore parity validated (max error 7.5 × 10⁻⁷ on 11 cases); evaluation NLI and the 7B judge checked end to end | Premise-check calibration decision (see "Observed" below) | **Team decision on dev data:** measure the premise check's false-positive rate on S1/S2 dev questions (`premise_precision`, `premise_detection`); decide whether to calibrate its 0.5 threshold on dev. **Engineering:** re-run `scripts\alignscore_reference\run_reference.cmd validate` after any change to the evaluator code. |
| Training and calibration (EduTriage) | Staged counterfactual collection (generate → judge → score), grouped five-fold triage training, Platt fit, joint-harm CRC certification; tests that staged and inline labels match | A trained triage policy, a fitted reliability calibrator and a certified gate | **Engineering, on the released TRAIN and calibration splits:** `collect_counterfactuals --stage generate`, `--stage judge`, `--stage score --apply-metadata` → `train_triage --activate` → staged `run_experiment --purpose platt_fit` + `evaluate_experiment` → `fit_reliability` → the same for `--purpose gate_calibration` → `calibrate_gate --alpha 0.1`. |
| B7 / B9 | Separate training paths; staged route and counterfactual collection | Real supervision, trained artifacts, B9 Platt and CRC | **Engineering:** `train_router --collect --evaluation-stage generate`, `judge`, `score`; `collect_counterfactuals --system B9` (staged) → `train_triage --variant generic`; B9 Platt (`fit_reliability --variant generic`) and CRC (`calibrate_gate`), never reusing the full method's artifacts. |
| Ablations (§7.2) | All ten registered and runnable; `dev` research purpose; inherit the full method's policy/calibrator/certified λ̂; dev evidence kept apart from test evidence | Run on the 600-question dev subset after training and calibration | **Engineering, after the gate is certified:** staged `run_experiment --purpose dev` for EduTriage and the ten ablations on the same dev items and seed → `evaluate_experiment` (judge, score) → `export_research_report`. |
| Test runs and report | Staged experiments; per-result readiness checks; paired bootstrap report export | TEST runs for EduTriage and B1–B9 on the same items and seeds | **Engineering, last:** once `research_preflight --strict` passes, one staged TEST run per system (more seeds if time allows) → `evaluate_experiment` → `export_research_report`. |
| Human study | Blinded task preparation (test evidence only); ordinal Krippendorff's α and Cohen's κ | Eligible real TEST runs and actual overlapping ratings | **Team, after TEST:** `prepare_human_study` (150 blinded responses each for B3, B9 and EduTriage; 200 judge-validation pairs), two or three raters, then the agreement report. |
| Integrity | All-shard GGUF hashing; source/protocol binding; strict attestation; ablation family identity; evaluator identity bound to device and code | Retain exact artifacts alongside every experiment | **Engineering, before TEST:** save `pip freeze` of the backend environment next to the release; `git tag` the exact commit; back up the database (`scripts\backup_db.ps1`) before and after each phase; delete (or keep labelled) the REHEARSAL dataset 5 and experiment `303c875e`. |
| Tutor app | Real-mode answers verified in the browser: cited answers in 5–30 s warm, off-syllabus questions sent to the teacher; mock mode for demos | — | Optional: run demos with `PIPELINE_MODE=mock` when the GPU is busy with research runs (the worker and the research runs share it). |

## Research-ready gate

The first TEST run waits until every box is ticked.

- [x] Generator, verifiers and independent evaluators installed, attested and running on this laptop (staged evaluation)
- [x] Official AlignScore parity validated (re-validate after evaluator code changes)
- [x] Correctness protocol of proposal §7.3 checked end to end with the real NLI and judge
- [ ] Review tasks 5 and 9 complete, audit error at most 10% per slice, release built and imported
- [ ] Corpus frozen; retrieval and scope indexes rebuilt for the frozen corpus
- [ ] Premise-check false-positive rate measured on dev and the threshold decision recorded
- [ ] Triage policies trained (full and generic) with every label class and grouped five-fold CV reported
- [ ] B7 router trained (all three route classes)
- [ ] Reliability calibrators fitted (full and generic) on the Platt groups
- [ ] Gates certified (EduTriage and B9) at α = 0.1 on the gate-calibration groups
- [ ] Ablations run on dev
- [ ] `research_preflight --strict` passes; package list saved, commit tagged, database backed up

## Compute budget (measured 22 October 2026)

Warm seconds per question, one at a time, on the six smoke questions (the dev benchmark gave EduTriage a 12.3 s median):

| EduTriage | B1 | B2 | B3 | B4 | B5 | B6 | B7 | B8 | B9 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 15–18 | 1.7 | 3.8 | 7.5 | 18.3 | 12.1 | 12.6 | 4.6 | 8.8 | 11.8 |

Planned sizes, at most (task 9, 27 December): TEST 1,576 questions (S1 1,000, S2 95, S3 197, S4 184, far 100), dev 554 (ablations), TRAIN 1,485 (collection), calibration 495. The table below was made for 2,026 TEST and about 600 dev questions, so it is an upper limit.

| Phase | Before today's changes | Now | What changed |
| --- | --- | --- | --- |
| TEST generation, 10 systems | about 54 h | about 37 h | B1–B8 answer four at a time (1.76×); EduTriage and B9 one at a time |
| Dev ablations, 11 systems | about 27 h | about 27 h | EduTriage family gains nothing from running two at a time |
| Calibration (EduTriage, B9) | about 4 h | about 4 h | — |
| TRAIN collection (EduTriage, B9, B7) | about 30 h | about 30 h | stays one at a time (repair latency is the label cost) |
| Score stage (all phases) | about 36 h | about 23 h | AlignScore reuses a released answer's scores for its gate candidate (3.9 → 2.5 s per item; parity re-validated) |
| **Total** | **about 150 h** | **about 120 h** | |

The rest needs decisions, largest first: (1) cache identical generator requests across systems: at temperature 0 every ablation repeats EduTriage's presupposition and draft calls, which would cut the ablations from about 27 h to about 12 h; latency then comes from the sequential sample; (2) a seeded half of the S1/S2 TEST pool (S1 500, S2 250) saves about 19 h; (3) ablations on 300 dev questions save about 16 h; (4) collecting 800 TRAIN items, if cross-validation is stable there, saves about 15 h. All four: about 55 h in total.

## Executed checks

Third update (22 October 2026, evening):

- Backend regression suite passed in full, including new tests for the scope index (indexed check equals the on-the-fly check), bounded generator schemas, staged evaluation (staged and inline results identical), staged collection (identical labels), stored judge verdicts, the correctness protocol and the bounded evidence pool. Frontend: TypeScript check, 42 unit tests and the production build passed. Ruff lint and format pass; no missing migrations (`research.0007_staged_evaluation` applied to the live database).
- `research_preflight` with the research settings lists only research outputs as missing: trained triage policies, reliability calibrators, the B7 router, certified gates and the frozen reviewed release.

Earlier:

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
| Semantic and scope indexes | `build_semantic_index`: one embedding per chunk text, scope filtered at query time; plus the scope index (noun phrases per chunk, lemma and embedding per reference string; corpus 6: 94,754 strings, 5 minutes). Strict runs require both. Without them each question re-embedded and re-parsed its whole scope (median 3,448 TQA / 6,986 SciQ chunks) |
| End-to-end check | `smoke_real_pipeline` runs one test question per source/slice through a real system |

## Full pipeline on the GPU (third update)

`data/evaluation/smoke-real-edutriage-neural-gpu-20261022.json`: one question per source and slice (TQA S1/S3/S4, SciQ S1, OpenBookQA S2, MMLU far) through the real EduTriage system: semantic retrieval on the CPU, neural verifiers on the GPU in fp16, Qwen2.5-3B on llama.cpp. Untrained rule triage and the default λ = 0.5 gate, so the outcomes are not research decisions.

| Measure | Value |
| --- | --- |
| Time per question, warm | 5.1–20.3 s (median 13.6 s); verification 0.6–2.2 s of it |
| First question | 57.5 s, of which 47 s is loading the models |
| GPU-0 device total | about 3.6 GB of 4 GB with the generator resident |
| Verifier fallbacks / on-demand embeddings | none / none |

Fixed while getting there (each would have distorted or stalled the research runs):

1. **Scope check took 100–370 s per verification.** It re-parsed every in-scope chunk with spaCy on every check. The precomputed scope index gives the same result (tested for equality) in about 1 s.
2. **The index never reached the verifier.** The runtime asked the raw verifier for its model digests, which only the facade exposed, so non-strict runs silently used the slow path (strict runs would have refused). Fixed, with a runtime-level test.
3. **NLTK 3.10 refused the pinned Punkt files** (new path sandbox), so MiniCheck claim support fell back to the lexical check outside strict mode. The pinned directory is now registered before loading, for both MiniCheck and the AlignScore adapter.
4. **A draft looped until the 512-token cap** (`{"text": "[chunk 37753]", "citations": []}` repeated), leaving unparseable JSON and a deferral. Schemas are now bounded (decision 5) and a cut-off answer is reported as such.
5. **Evaluation could not run on this laptop.** Experiments and both collections graded each answer inline, calling the 7B judge on port 8081 while the generator held the GPU, which the 4 GB card cannot do. Evaluation is now staged (generate, judge, score; runbook "Staged evaluation"), with stored judge verdicts and tests that staged and inline results match.
6. **Correctness grading under-credited correct answers.** The strict grader asked whether the gold text entails "The answer is ⟨prediction⟩", so "The inside of all cells contains a jelly-like substance called cytosol" was graded wrong against the gold "cytosol", and the judge was consulted only when the NLI said yes. It now follows the proposal's §7.3 wording ("normalized match, then mapping the answer to an option with NLI, then a judge only where those two disagree"): the gold answer appearing in the answer as whole normalized tokens; the NLI mapping the answer (with its question) to the option it entails, or testing the gold statement when an item has no options; and the offline judge on disagreement, now shown the question and told that extra explanation is not wrong (support is AlignScore's job). With the real evaluation NLI and 7B judge, six check cases (exact, verbose correct, verbose wrong, paraphrase, premise correction, one-letter gold "P") were all graded as expected; two disagreements went to the judge, and the score stage reproduced every verdict from storage with no server running.
7. **Evaluation in practice.** A staged rehearsal (10 seeded dev candidates, `REHEARSAL` dataset 5 and experiment `303c875e`, non-strict, clearly not research data) ran generate → judge → score end to end. It found two more blockers: the AlignScore adapter could not load the official checkpoint under transformers 4.57 (a saved `position_ids` buffer that current versions recompute; now dropped after checking it is exactly 0..n-1, as upstream's own load ignores it), and faithfulness scored every claim against every in-scope chunk (thousands of AlignScore-large passes per question). Claims are now scored against their citations plus BM25 top-5 candidates, and AlignScore can use the GPU in the score stage. The score stage then took 69 s for the 10 questions; metrics and readiness (`research_ready: false`, with the expected reasons) were written.
8. **Timing.** Repair actions record their measured time (they recorded a fixed 10 ms), and a failed stage's step reports the time since the previous step.
9. **Retrieval must stay on the CPU.** With `RETRIEVAL_DEVICE=cuda` the device reached 3.87 GB and Windows paged the process (working set 0.14 of 5 GB); `scripts\start_research.cmd` sets the working configuration.

**Observed, for the researchers to decide.** The premise check flagged three of the five questions that are not false-premise items (TQA S1, OpenBookQA S2, MMLU) as false premises at 0.99. The checkpoint labels are correct and fp16 matches fp32; the NLI model rates the generator's own guessed presuppositions (for example "The term 'genetic generation' refers to the parental generation") as contradicted by unrelated passages at 0.97, and the check takes the maximum over every statement-passage pair against a fixed 0.5. Measure its false-positive rate on the dev split before training triage, and decide whether to calibrate that threshold on dev or restrict the evidence pairs; this changes the method, so it is not changed here.

**Next human step:** "Still to do, in order" at the top of this file. The research runs (training, calibration, experiments) start after the release is imported.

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
4. **Answer options.** Hidden from every system, as the proposal says (decided 22 October); `GENERATION_SHOW_ANSWER_OPTIONS=true` is a recorded deviation.
5. **Bounded generator output.** Every schema now caps its arrays and strings (explanations at most 4 sentences, as the proposal's 2–4; citations at most 3; decomposition at most 2 sub-questions; text 300 characters) and `max_tokens` is 768. This changes the pipeline identity; nothing was trained before it.
6. **Correctness protocol.** See fix 6 above; it implements the proposal's stated protocol rather than changing it, but it changes every accuracy number, so review it before the first research run.
7. **Cited, clean generator output (found by asking real questions in the app).** The 3B generator wrote chunk ids into its sentences ("as stated in chunk 35630", "Chunk 35630 states …") and left the citation lists empty, so claim support (correctly) rejected every sentence and the repair loop deleted the explanation; targeted claim repair also had the model copy "[0]"/"[1]" back as sentences. Now: (a) for every prompt that shows passages, the grammar requires at least one explanation sentence and at least one citation per sentence, limited to the shown chunk ids; (b) generated text has copied labels and chunk references stripped, and marker-only "sentences" dropped (counted in the run provenance); (c) targeted claim repair returns rewrites of the flagged sentences only, by number, and the pipeline keeps every other sentence verbatim (proposal: "rewrite or delete only the unsupported sentences"). On "How do clouds form?" claim support went from 0.00 (explanation deleted) to 0.71 (two cited sentences, accepted without repair). These change the pipeline identity; nothing was trained before them.

See [research-ready-runbook.md](research-ready-runbook.md) for the commands.
