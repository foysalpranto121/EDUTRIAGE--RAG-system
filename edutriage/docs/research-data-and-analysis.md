# Frozen EduRel releases and research analysis

`import_edurel` freezes local source records into immutable, attributed files before creating research datasets. It does not download a benchmark, generate gold answers, create false premises, or mark annotations complete. TQA, OpenBookQA, SciQ and local records must first be mapped to the common JSONL or CSV schema below while retaining their original identifiers and actual source license.

## Input schema

Each record requires these fields:

| Field | Meaning |
| --- | --- |
| `external_id` | Original source record identifier, at most 200 characters |
| `question` | Original question or explicitly versioned EduRel transformation |
| `slice` | `S1`, `S2`, `S3`, `S4` or `S5` |
| `group_id` | Shared evidence group, normally the source textbook or lesson identifier |
| `gold_answer` or `gold_option` | Supplied gold answer, or A/B/C/D with a string-array `options` field |
| `is_answerable` | Boolean; defaults to true |
| `has_false_premise` | Boolean; defaults to false |
| `false_premise_statement` | Required when `has_false_premise` is true |

Optional `split` preserves a known official `train`, `dev`, `calibration` or `test` assignment. Every member of an evidence group inherits the same split; contradictory assignments are rejected. Otherwise SHA-256 of the seed and source/group identity assigns the group using the supplied ratios. The default ratios are 60% train, 10% dev, 15% calibration and 15% test **in expectation over groups**, not an exact item quota. Review the recorded counts before accepting a release. Changing the seed is a new release, not a reason to search for a favorable evaluation result.

`lesson_id`, local `textbook_id`, and `scope_max_chapter` can link a question to the application corpus. A chapter is resolved only within its known textbook. Textbooks must belong to the selected corpus; held-out lessons may still be the source of out-of-syllabus evaluation items. Store source URLs, original split, transformations, validation/adjudication IDs and evidence references in the `metadata` object. For CSV, `options` and `metadata` contain JSON strings.

For a mixed-source release, each row whose `source` differs from the release source also requires its own `source_revision` and `license_note`. Source/group namespaces prevent unrelated textbook IDs from colliding. Normalized duplicate questions and repeated original IDs within a source are rejected, and the database is checked for questions or evidence groups previously imported into a different split.

## Freeze and import

Run from `edutriage/backend` using a source file you have prepared and licensed:

```powershell
.\.venv\Scripts\python.exe manage.py import_edurel --file ..\data\datasets\edurel-v1.jsonl --name edurel-v1 --source EduRel --revision YOUR_PINNED_SOURCE_REVISION --license-note "YOUR_ACTUAL_SOURCE_LICENSE_AND_ATTRIBUTION" --corpus 1 --output-dir ..\data\datasets\releases\edurel-v1 --dry-run
```

Inspect the manifest, then repeat without `--dry-run`. The target directory must be new; an existing release cannot be overwritten or imported a second time. Nonempty split/slice combinations become separate `Dataset` rows. Each `DatasetItem.metadata` retains the release manifest SHA-256, original source/revision/license, original record ID and evidence group. The manifest includes source-byte and per-split SHA-256 fingerprints and record/group counts. `edutriage_core.datasets.verify_release(directory)` validates all split bytes and rebuilds group/duplicate/count checks.

## Recorded evidence reports

Run actual systems against the **same frozen item IDs and matching seeds**, using separate datasets for triage training, development, calibration and final testing. Then export selected completed experiments:

```powershell
.\.venv\Scripts\python.exe manage.py export_research_report --experiment UUID_FOR_B3 --experiment UUID_FOR_EDUTRIAGE --output ..\data\research-comparison.json
```

The report retains each recorded metric snapshot and provenance. It includes per-seed exact McNemar tests, Holm correction over the selected system/seed hypotheses, and paired 95% bootstrap intervals with 10,000 resamples by default. One seed produces an item-level interval explicitly labeled as excluding seed variation; multiple seeds use a paired hierarchical seed/item bootstrap. Missing or mismatched seeds/questions are errors; the exporter never silently intersects test sets. Undefined metric resamples are counted, and missing correctness labels are reported explicitly.

Add repeated `--annotation-task ID` arguments to include real annotation tasks linked to the selected experiments or datasets. Human response rating requires 150 blinded overlapping responses each for B3, B9 and EduTriage, with at least two actual raters and 1–5 scores for `correctness`, `helpfulness`, `premise` and `grade`. Judge-validation units require `automatic_judge_label` in their payload and human `labels.label` judgements. Automatic-versus-human Cohen's kappa uses 200 actual resolved pairs: unanimous human labels, or an explicitly recorded `adjudicated_label` in the payload. Unresolved disagreements and absent labels are counted. Inter-rater agreement is also reported separately by dimension. Assignments and target counts do not count as completed human work.

`--paper-ready` refuses to write a report when recorded runtime evidence, actual human-evaluation counts, or the requested bootstrap resample count is incomplete. Runtime evidence readiness and human-evaluation completeness are separate fields. The command does not manufacture evaluation runs or human annotations, and a successful statistical export is not by itself a conclusion about scientific validity or benchmark representativeness.
