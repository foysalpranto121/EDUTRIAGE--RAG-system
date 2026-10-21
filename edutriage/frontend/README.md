# EduTriage frontend

React + TypeScript web app for EduTriage: the student tutor, teacher review queue, curriculum management, research workbench (experiments, pipeline inspector, compare, playground) and annotation tools.

The **Hologram** theme pairs deep-space (dark) and pearl (light) glass surfaces with an iridescent cyan → violet → magenta spectrum on primary actions, borders, and display type, over a soft aurora and HUD grid. Light, dark, and system appearance remain available in the theme menu; shared colors, `holo-*` effect classes, and type styles live in `src/styles/globals.css`.

The dev server talks to the **Django backend** (`../backend`). An **in-browser mock API** (MSW) is still available. It covers every screen, including those whose backend endpoints don't exist yet, and the Vercel demo uses it. Switching between the two is one environment variable.

## Quick start

Requirements: Node 20 or newer (tested with Node 24). The quickest way to start the backend and the app together is `edutriage\scripts\start_dev.cmd` (after the one-time backend setup in `../backend/README.md`). To start only the app, with the backend already running:

```bash
cd edutriage/frontend
npm install
npm run dev
```

Open <http://localhost:5174> and log in with a demo account (password `demo1234` for all). With the mock API, the login page also shows one-click buttons for these accounts.

| Account | Role | Lands on |
| --- | --- | --- |
| <student@edutriage.dev> | Student | Ask |
| <teacher@edutriage.dev> | Teacher | Review queue |
| <researcher@edutriage.dev> | Researcher | Experiments |
| <annotator@edutriage.dev> | Annotator | My tasks |
| <admin@edutriage.dev> | Admin | System health (sees everything) |

Things to try as a student: open a "Try asking" suggestion. They cover a direct answer, a repaired answer, a misconception ("Why do heavier objects fall faster?"), an answer beyond the student's level, and an out-of-syllabus question. Click a citation number to see the textbook passage. A question containing the word "fail" simulates an LLM-server failure. Against the real backend the citations open real textbook text, because the mock pipeline answers extractively from the retrieved chunks.

## Scripts

| Command | What it does |
| --- | --- |
| `npm run dev` | Dev server on port 5174 by default (`VITE_DEV_PORT` can override it) |
| `npm run build` | Type-check and build to `dist/` |
| `npm run preview` | Serve the production build (lighter on RAM than the dev server) |
| `npm run typecheck` | Type-check only |
| `npm test` | Unit and component tests (Vitest + React Testing Library + MSW) |
| `npm run test:watch` | The same, in watch mode |
| `npm run test:e2e` | End-to-end tests (Playwright) — starts Vite itself |

## Mock API vs. Django backend

| Variable | Default | Meaning |
| --- | --- | --- |
| `VITE_USE_MOCKS` | `false` in `.env.development` (dev server); `true` in `.env.production` (Vercel demo) | `true` = in-browser mock API; `false` = real backend |
| `VITE_API_URL` | `/api/v1` | Base path of the REST API |

With `VITE_USE_MOCKS=false`, the dev server proxies `/api` to `http://localhost:8001` by default (see `vite.config.ts`). Set `VITE_BACKEND_PORT` to choose another local backend port; Django needs no CORS setup during development.

- The mock keeps its data in `localStorage`. Use **Reset demo data** in the user menu to start fresh.
- **Every metric shown in mock mode is synthetic.** The UI marks this with a "Mock API" badge and a notice on the research pages. Don't put these numbers in the paper.
- The mock follows the pipeline contract in the implementation plan (§6), so the Django backend must return the same shapes. **`src/api/types.ts` is the contract of record** — the backend was aligned to it, not the other way round (see `../docs/adr/0001-frontend-backend-gap.md`, decision D1). The backend's OpenAPI schema documents the same shapes; the types are not generated from it.

## Project structure

```text
src/
├── api/            types.ts (contract + data model), client.ts (fetch, JWT refresh), queries.ts (React Query hooks)
├── app/            router, auth, theme, layout (sidebar + top bar), navigation per role, route guards
├── components/
│   ├── ui/         design system: button, input, card, badge, dialog/sheet, menus, select, tabs, table, misc
│   └── domain/     answer card, pipeline progress, evidence drawer, trace timeline, charts, metric cards, status badges
├── features/       pages: auth, tutor, curriculum, teacher, research, annotation, admin, misc
├── mocks/          MSW mock API: seed textbooks, scripted pipeline, experiments, annotation tasks, handlers
├── lib/            utils (formatting, cn), hooks (debounce, keyboard shortcuts)
└── styles/         globals.css: Tailwind v4 + design tokens for light and dark themes
```

## Design system

- **Look:** neutral Vercel/Geist style. White or near-black surfaces, 1px borders, small radii, restrained colour, Geist and Geist Mono fonts.
- **Tokens:** every colour is a CSS variable in `src/styles/globals.css`, defined for light and dark (`.dark`) and exposed to Tailwind through `@theme inline`. Components use tokens only, never literal colours.
- **Semantic colours:**
  - green: answered and verified;
  - blue: misconception corrected;
  - amber: deferred, or a warning;
  - red: harmful or failed;
  - purple: EduTriage ("ours").
- **Components:** small shadcn-style wrappers over Radix primitives (accessible dialogs, menus, selects, tabs, tooltips), plus lucide icons and sonner toasts.
- **Accessibility:** visible focus rings, labelled controls, keyboard shortcuts in the annotation workspace, `prefers-reduced-motion` respected, and a skip-to-content link.

## Main routes

| Route | Role |
| --- | --- |
| `/ask`, `/ask/:conversationId`, `/history` | Student, teacher, researcher |
| `/reviews`, `/insights` | Teacher |
| `/textbooks`, `/textbooks/:id` | Teacher, researcher |
| `/corpus-versions` | Researcher |
| `/research/experiments` (`/new`, `/:id`), `/research/inspector/:runId`, `/research/compare`, `/research/playground`, `/research/datasets` (`/:id`), `/research/systems`, `/research/annotation` (`/:taskId`) | Researcher |
| `/annotate`, `/annotate/:taskId` | Annotator, researcher, teacher |
| `/admin/system` | Researcher, admin |

Admins can open every route.
