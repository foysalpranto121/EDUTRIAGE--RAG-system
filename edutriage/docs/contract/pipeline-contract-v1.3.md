# Pipeline contract — amendment v1.3

- **Contract version:** `1.3` (`edutriage_core.contract.schemas.CONTRACT_VERSION`)
- **Date:** 20 October 2026
- **Status:** accepted for the backend and frontend tracks; the ML track re-confirms when the real pipeline lands (Phase 8)
- **Context:** [`../adr/0001-frontend-backend-gap.md`](../adr/0001-frontend-backend-gap.md) (decision D2 and the T3 amendment)

The plan (§6) freezes the pipeline contract before Phase 3 and requires agreement from all three tracks for any later change. This is the first amendment.

## What changed

`PipelineInput` gained one field:

```python
@dataclass
class PipelineInput:
    run_id: str
    question: str
    scope: PipelineScope
    system: PipelineSystem
    corpus_version_id: int | None = None
    options: list[str] | None = None
    documents: list[Document] = field(default_factory=list)   # new in v1.3
```

`Document` is exported from `edutriage_core.retrieval.documents` and re-exported for the pipeline:

```python
@dataclass(frozen=True)
class Document:
    chunk_id: int
    text: str
    lesson_id: int = 0
    chapter_number: int = 0
    textbook_id: int = 0
```

## Why

The pipeline must not import Django (plan principle 5: the research core runs from Django, from batch scripts and from notebooks). Two things follow:

1. **The pipeline receives its corpus.** It cannot read `Chunk` rows itself, so the caller loads them and passes them in. Without this, every pipeline would need a Django-aware wrapper, which is what the old `bm25.py` did — and what broke the API boot.
2. **The caller owns the filtering.** The learner scope (`chapter.number <= scope.max_chapter`) and the held-out lessons are applied **before** the documents are handed over, so a pipeline cannot accidentally retrieve a held-out lesson. That matters for the out-of-syllabus slice S4, whose whole point is that the lesson is absent from the index.

## Who fills it in

`pipeline_adapter/context.py` builds the document list for a run:

| Situation | Documents |
| --- | --- |
| The run has a corpus version | That corpus's chunks, excluding held-out lessons, filtered to the learner scope |
| No corpus version, but the conversation's textbook is in a `ready` corpus version | The newest such corpus version, same filtering |
| Neither | The textbook's own chunks, filtered to the learner scope |

Both the tutor job (`pipeline_adapter/jobs.py`) and the experiment runner (`pipeline_adapter/experiment_runner.py`) call the same builder, so an interactive question and an experiment item retrieve from exactly the same text.

## Example

```json
{
  "run_id": "0f2c1a6e-7c3f-4b1a-9b0e-2f6c1d9a4a11",
  "question": "Why do plants need sunlight?",
  "scope": { "textbook_id": 1, "max_chapter": 3 },
  "system": { "key": "mock", "params": { "fast": false } },
  "corpus_version_id": 1,
  "options": null,
  "documents": [
    {
      "chunk_id": 42,
      "text": "Plants use sunlight to make sugar from water and carbon dioxide. This process is called photosynthesis.",
      "lesson_id": 7,
      "chapter_number": 2,
      "textbook_id": 1
    }
  ]
}
```

## Compatibility

- **Existing pipelines:** a pipeline that ignores `documents` keeps working. The default is an empty list, so `PipelineInput(...)` calls that do not pass it are unchanged.
- **New pipelines:** a pipeline that answers from retrieved text must use `documents` and must not reach for a database. The contract test (`tests/test_contract_tutor.py`) and the retrieval tests pin this behaviour.
- **Serialisation:** `Document.to_dict()` / `Document.from_dict()` are the wire format, so an input can be written to JSON and read back without Django.

## Next amendments

Phase 8 (real pipeline) is expected to amend the contract again — the generator client needs the llama-server base URL and model name, and the verifiers need per-stage budgets. Those changes should be recorded here in the same way.
