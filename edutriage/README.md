# EduTriage

An adaptive self-correcting agentic RAG framework for reliable educational question answering — the web application.

The app has two jobs:

1. **Demo system.** A student asks a question about a textbook and gets one of three verified responses: an answer with citations, a correction of a misconception in the question, or a polite deferral to the teacher with a pointer to the nearest textbook section.
2. **Research workbench.** It lets the team inspect every step of the pipeline, run experiments over the EduRel datasets, compare systems, and collect human annotations for the paper.

> **Current state (21 October 2026).** Phases 0–7 are implemented: the Django backend, React frontend, mock pipeline with real retrieval, experiment runner, metrics module and annotation tools work against PostgreSQL. Phase 8 is **partially scaffolded**: there is a llama-server client, contract-compatible EduTriage and B1–B9 control loops, a configurable triage-policy loader, a release-gate interface exercised against a stub server, and local labelled-checkpoint verification. The verifier safely falls back to lexical checks when compatible model weights are unavailable; semantic scope embeddings, bundled model weights and a measured GPU run remain unfinished. The default deployment remains `PIPELINE_MODE=mock`, and the rule-based judge is not a paper evaluator. Do not treat current experiment numbers as research results.

## Layout

```text
edutriage/
├── backend/          Django 5.2 + DRF API on PostgreSQL  (see backend/README.md)
├── frontend/         React + TypeScript app               (see frontend/README.md)
├── edutriage_core/   pure Python, no Django imports: contract, mock pipeline, retrieval, metrics
├── docs/             decision notes (ADRs) and contract notes
├── data/             git-ignored: datasets, indexes, uploads, backups, the Huey queue file
└── scripts/          start_dev.cmd, backup_db.ps1
```

## Setup

Three parts, in this order.

### 1. PostgreSQL

PostgreSQL 17 or 18, installed natively on Windows (no Docker). Create the database once:

```sql
CREATE DATABASE "EduTriage" ENCODING 'UTF8' TEMPLATE template0;
```

### 2. Backend

```powershell
cd edutriage\backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
copy .env.example .env      # then set DJANGO_SECRET_KEY and DB_PASSWORD
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py seed_demo
```

Full details, including the demo accounts and the endpoint list: [`backend/README.md`](backend/README.md).

### 3. Frontend

```bash
cd edutriage/frontend
npm install
npm run dev
```

Full details: [`frontend/README.md`](frontend/README.md).

### Running it

Double-click `scripts\start_dev.cmd`. It opens three windows — the Django API (port 8000), the Huey worker (one thread) and the Vite dev server (port 5173) — and opens the app in your browser.

**The worker is not optional.** Questions and experiments are executed by the Huey worker, not by the API process; without it a posted question stays `queued` forever and the health page reports the worker offline.

Log in with `student@edutriage.dev` / `demo1234` (or `teacher@`, `researcher@`, `annotator@`, `admin@`).

## Tests

```powershell
cd edutriage\backend
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check .
.venv\Scripts\ruff format --check .
.venv\Scripts\python manage.py spectacular --validate --fail-on-warn --file schema.yml

cd ..\frontend
npm run typecheck
npm test
npm run build
npx playwright test
```

## Documentation

| Document | What it is |
| --- | --- |
| [`../EduTriage_Implementation_Plan.md`](../EduTriage_Implementation_Plan.md) | The master plan. Section 9 holds the phase checklists; section 6 holds the pipeline contract |
| [`docs/adr/0001-frontend-backend-gap.md`](docs/adr/0001-frontend-backend-gap.md) | Why the backend was aligned to the frontend's types, why retrieval is pure Python, why the judge is rule-based (decisions D1–D5) |
| [`docs/contract/pipeline-contract-v1.3.md`](docs/contract/pipeline-contract-v1.3.md) | The one contract amendment so far: `PipelineInput.documents` |
| [`../EduTriage_Research_Proposal.docx`](../EduTriage_Research_Proposal.docx) | The research design: experiments, datasets, benchmark |

## Conventions

Branches are `main` plus `feat/…`, `fix/…`, `docs/…`. Commits have a short imperative subject and one logical change. Secrets never enter git: `backend/.env` and `data/` are git-ignored, and `.env.example` is the committed template. Significant decisions are recorded as short notes in `docs/`, as in `docs/adr/`.
