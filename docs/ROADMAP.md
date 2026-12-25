# Assay Roadmap

One task per session and branch (`feat/<id>-<slug>`). `[core]` = required, `[opt]` = only if time remains.
Each session: "Execute <ID> per docs/ROADMAP.md". Workflow rules live in `CLAUDE.md`.

Global constraints: zero paid API spend (Ollama / Gemini free / Groq free / fake provider);
judge model configurable and independent of the evaluated model; LangGraph only for RAG/agent
flows; no LangChain model wrappers, LangSmith, Qdrant/Pinecone, MinIO/S3; keep it simple.

## Foundation

- [x] **T00 [core] Scaffold** — Monorepo, compose, CI, CLAUDE.md, roadmap, learning log, finish-task.sh.
  - Done when: `apps/api` (uv, ruff, mypy, pytest, one passing test), `apps/web` (Next.js), `packages/cli`
    placeholder and `docs/` exist; `docker compose up -d` starts postgres (pgvector) and redis; CI runs
    lint + type-check + test for api and web; `.gitignore`, `.env.example`, README stub present.

- [x] **T01 [core] API base** — FastAPI app factory, pydantic-settings config, async SQLAlchemy, Alembic
  migrations, health check, OpenAPI docs, structured logging.
  - Done when: `create_app()` builds the app from typed settings; Alembic runs an initial migration
    against compose Postgres (pgvector extension enabled); `/health` reports DB status; logs are JSON;
    `/docs` serves the OpenAPI schema; tests cover config loading and health.

- [x] **T02 [core] Auth and tenancy** — JWT (access + refresh), users, organizations, projects, basic roles,
  hashed API keys for CLI/CI use.
  - Done when: register/login/refresh endpoints work; passwords and API keys are stored hashed; every
    resource is scoped to an organization/project; role checks (owner/member/viewer) are enforced;
    API-key auth works for CI endpoints; tests cover token expiry, role denial and cross-tenant isolation.

- [x] **T03 [core] Datasets** — CRUD, CSV import with validation, immutable versioning, categories,
  dev/holdout split (holdout is never used to tune prompts).
  - Done when: cases have question, expected answer and category; CSV import reports row-level errors;
    every change creates a new immutable version; a deterministic dev/holdout split is stored per version;
    holdout cases are excluded from prompt-tuning flows; tests cover CSV validation and immutability.

- [x] **T04 [core] Prompts** — CRUD with immutable versions, template variables, diff endpoint.
  - Done when: prompt versions are immutable; variables are extracted and validated at render time;
    a diff endpoint returns a unified diff between two versions; tests cover rendering and missing variables.

- [x] **T05 [core] Provider layer** — Common protocol, adapters for Ollama/Gemini/Groq + fake provider,
  retries, exponential backoff, rate limiting, token/latency/cost tracking, embeddings support.
  - Done when: one `Provider` protocol (generate + embed) with four adapters selected via env vars;
    429/5xx are retried with exponential backoff + jitter and `Retry-After` is honored; a client-side rate
    limiter exists; every call returns text, tokens, latency and estimated cost; the fake provider is
    deterministic; tests use mocked HTTP (no network).

- [x] **T06 [core] Runs** — Run/Result models, ARQ worker, states, retries, cancellation, idempotency.
  Add api/worker services to compose.
  - Done when: creating a run enqueues ARQ jobs per case; states go queued → running →
    completed/failed/cancelled; cancellation stops pending work; re-enqueued jobs don't duplicate results
    (idempotency key); response, latency, tokens and cost are stored; compose starts api + worker.

## Evaluation engine

- [x] **T07 [core] Deterministic checks** — JSON validity against schema, contains/not-contains, length, regex;
  results stored per case.
  - Done when: checks are configured per dataset/run, executed after generation and stored per result
    with pass/fail and details; unit tests cover each check type including edge cases.

- [x] **T08 [core] Rubric judge** — Versioned rubrics with criteria (correctness, completeness, no
  hallucination) and level descriptions (correct/partial/incorrect); structured output validated with
  Pydantic; justification stored; rubric version stored; judge model distinct from evaluated model;
  position-bias mitigation for pairwise comparisons.
  - Done when: rubrics are immutable versions; judge output is parsed into a Pydantic model (with a repair
    retry on invalid JSON); score, justification, rubric version and judge model are stored; pairwise
    judging runs both orders and reconciles; tests use the fake provider.

- [x] **T09 [core] Repetitions and statistics** — N repeats per case, mean/std, bootstrap confidence intervals,
  comparison between runs with a "difference not significant" warning. The owner writes the bootstrap
  function; Claude scaffolds the interface and tests and explains it.
  - Done when: runs support N repetitions; metrics endpoint returns mean, std and 95% bootstrap CI; run
    comparison returns the difference with CI and flags "not significant" when the CI crosses 0; the
    bootstrap tests (seeded) pass with the owner's implementation.

- [x] **T10 [core] Langfuse integration** — Optional via env vars; export provider-layer calls and per-step RAG
  traces; never required to run the app.
  - Done when: with Langfuse env vars set, provider calls appear as generations with tokens/cost; without
    them nothing breaks and no Langfuse calls happen; own traces always persist in Postgres; tests cover
    the disabled path.

## Web

- [x] **T11 [core] Web base** — Next.js, login, layout, typed API client generated from OpenAPI.
  - Done when: login/logout with token refresh works; authenticated layout with navigation; the API client
    is generated from the API's OpenAPI schema by an npm script; web service added to compose.

- [x] **T12 [core] Web datasets and prompts** — Lists, forms, CSV import, version list and diff view.
  - Done when: users can create/edit datasets and prompts, import a CSV with visible row errors, browse
    versions and see a diff between two prompt versions.

- [x] **T13 [core] Web runs and dashboard** — Create run, live progress, results table, quality/latency/cost
  charts with confidence intervals.
  - Done when: a run can be launched from the UI; progress updates live (polling or SSE); results table
    filters by category/status; Recharts charts show means with CI error bars.

- [x] **T14 [core] Side-by-side comparator** — Two runs/prompts/models, randomized order, filters by category
  and failed cases.
  - Done when: two outputs are shown blind as A/B in randomized order (revealed on demand); filters by
    category and failed cases work; per-case preference can be recorded.

- [x] **T15 [core] Blind human review** — Hides the judge score, scale correct/partial/incorrect, keyboard
  shortcuts (1,2,3,Enter), stratified sample with borderline cases first.
  - Done when: the review queue hides judge scores; 1/2/3 + Enter labels and advances; the sample is
    stratified by category with borderline (partial / low-confidence) cases first; labels are stored.

- [x] **T16 [core] Calibration** — Judge-vs-human agreement (percent and Cohen's kappa), confusion matrix, human
  test-retest on a subsample (single annotator), history per rubric version.
  - Done when: agreement % and Cohen's kappa are computed and tested against known values; a confusion
    matrix is shown; a re-label subsample measures test-retest agreement; history is kept per rubric version.

## CI gate

- [x] **T17 [core] Regression gate** — CLI in `packages/cli` plus a reusable GitHub Action that runs a dataset,
  comments on the PR with the diff vs main, and fails if the drop exceeds a configurable threshold.
  Authenticates with API keys.
  - Done when: the CLI triggers a run with an API key, waits, compares against the main baseline and exits
    non-zero past the threshold; the Action posts a markdown PR comment; language choice is justified in an ADR.

## RAG

- [x] **T18 [core] RAG ingestion and retrieval** — Document upload, chunking strategies, embeddings in pgvector,
  hybrid search (vector + full-text), cross-encoder reranking, retrieval metrics (recall@k).
  - Done when: documents are chunked (at least 2 strategies), embedded via Ollama and stored in pgvector;
    hybrid search fuses vector and full-text results (e.g. RRF); a local cross-encoder reranks; recall@k is
    computed on a labeled set.

- [x] **T19 [core] RAG pipeline with LangGraph** — Rewrite query, retrieve, rerank, generate with citations,
  verify groundedness, conditional retry loop (max 2), every node calling our provider layer, traced to
  Langfuse. Add a short ADR "Why LangGraph only here".
  - Done when: the graph runs end to end with the fake provider in tests; the retry loop stops after 2;
    answers include citations to chunk ids; per-node traces are stored; ADR written.

- [x] **T20 [core] RAG evaluation** — Faithfulness, context relevance, citation correctness as eval types;
  ability to evaluate "no RAG vs RAG" on the same dataset.
  - Done when: the three RAG metrics are selectable eval types with stored results; a run can target
    "no RAG" or "RAG" on the same dataset and the two are comparable in the comparator.

## Integrations

- [x] **T21 [core] MCP server** — Tools such as run_eval, get_results, compare_runs, list_datasets; documented
  usage with an MCP client.
  - Done when: an MCP server built with the official Python SDK exposes the tools over stdio; docs show how
    to connect it from an MCP client; tools are tested against the fake provider.

- [x] **T22 [opt] Streaming playground** — SSE endpoint and simple UI to try a prompt/model with live tokens and cost.
  - Done when: tokens stream via SSE into the UI and final tokens/cost are shown.

- [x] **T23 [opt] Agent eval** — Small tool-using agent (LangGraph) with human approval for sensitive actions;
  metrics for correct tool choice and number of steps.
  - Done when: sensitive tool calls pause for approval; tool-choice accuracy and step counts are reported.

## Results and release

- [x] **T24 [core] Case study** — Seed data, real runs comparing 2 models x 2 prompts, no-RAG vs RAG, ~100 cases,
  judge calibration table (agreement per rubric version), a /case-study page with honest findings and limitations.
  - Done when: seed script loads ~100 cases; results from real free-tier/local runs are stored; the
    /case-study page shows comparisons with CIs, calibration table, findings and limitations.
  - Status: real run done 2026-12-14 on the Google AI Studio free tier (preset `gemini`, 1,900 results,
    0 failed, 60 blind human labels + 20 retest). RAG +0.63/+0.71 on knowledge-base questions, but it
    refuses general questions; judge-human kappa 0.01 (v1) / 0.14 (v2), so the judge is not validated.

- [x] **T25 [core] Release** — Free deployment with preloaded demo data, English README (problem, architecture
  diagram, one-command setup, results, decisions, limitations, "what I'd do next", how Claude Code was used),
  3-4 short ADRs (pgvector vs dedicated vector DB, own evals + Langfuse vs LangSmith, LangGraph scope,
  single-annotator calibration), 60-second video script, resume bullets in English.
  - Done when: the demo is reachable on a free host (free-tier terms verified at that time); README and
    ADRs are complete; video script and resume bullets are in `docs/`.
  - Status: README, ADRs 0003-0005, video script, resume bullets and free deploy config (`render.yaml`,
    `docs/DEPLOY.md`, in-process queue) done. Live since 2026-12-10: web on Vercel, API on Render
    (`assay-api-vehl.onrender.com`), Postgres on Neon, demo project seeded with the fake provider.

## Post-release improvements

- [x] **T26 [opt] RAG router** — A `route` node sends questions whose top similarity to the knowledge base is
  below a calibrated threshold to the bare model, fixing the refusals on general questions found in T24.
  - Done when: router runs for both models are in the case study, with before/after comparisons and CIs.
  - Status: threshold 0.62 calibrated on 20 held-out questions (100% separation); real runs 2026-12-16/18
    (600 results, 2 failed on 503s). General questions 0.33 -> 1.00 for both models, knowledge-base
    questions unchanged (A -0.002 [-0.005, 0], B 0.00), routing 100% correct.

- [x] **T27 [opt] Early stopping** (`feat/t27-early-stopping`) — Cost-aware sampling: stop repetitions once the
  CI is tight enough.
  - Done when: a pure, tested stopping rule stops after a full round of repetitions (never before a minimum)
    when the metric's 95% CI half-width is within a tolerance, or when the noise repetitions can still remove
    (within-case standard error) is negligible; the case-study runner (`--early-stop`) executes rounds, cuts
    the run to the rounds done, records `planned_repetitions` (migration, API, report) and stays resumable
    with `--max-jobs`; offline tests cover stopping, not stopping and resuming.
  - Status: done offline with the fake provider; not yet measured on a real free-tier run. Queue-based API runs
    still enqueue every repetition at once.

- [x] **T28 [opt] HNSW indexes** (`feat/t28-hnsw-indexes`) — Approximate nearest-neighbour indexes per
  embedding model instead of an exact scan.
  - Done when: each embedding dimension in use gets a partial pgvector HNSW expression index
    (`embedding::vector(n)` where `vector_dims(embedding) = n`; `halfvec` above 2000 dims, exact scan above
    4000), created by migration 0018 for existing data and at ingestion for new sizes (idempotent, advisory
    lock); `vector_search` and the router's `top_similarity` query through it (same expression, ordered by
    distance alone, `ef_search >= limit`, iterative scans for the collection filter); SQLite keeps the exact
    numpy path; offline tests cover DDL, query shape and creation, plus an opt-in Postgres test
    (`ASSAY_TEST_PG_URL`) that checks EXPLAIN uses the index and matches the exact top-k.
  - Status: verified on local pgvector 0.8.7: migration 0018 up/down/up built the 768 (`vector`) and 3072
    (`halfvec`) indexes; the opt-in Postgres test passes (index used, top-5 equals the exact scan).

- [x] **T29 [opt] Online eval** (`feat/t29-online-eval`) — Sample production traces into datasets.
  - Done when: `POST /projects/{id}/datasets/{id}/sample-traces` picks a reproducible random sample of stored RAG
    traces (`rag_queries`) of one project collection, filtered by time window, groundedness and router route;
    ranking is `sha256(seed:trace_id)` (same seed = same sample; new traces never reorder old ones); each trace
    becomes a case (question, production answer as a candidate `expected_answer`, category `production`) keyed by
    the normalized question, skipping questions already in the dataset, repeats and blank answers; the cases are
    merged into a new immutable version (no version when nothing is new), with a `dry_run` preview; offline tests
    cover reproducibility, merge, skips, filters, validation and tenancy; no migration; web types regenerated.
  - Status: web UI added in T30; sampled answers need human review before serving as gold references.

- [x] **T30 [opt] Online eval UI** (`feat/t30-online-eval-ui`) — Web UI for T29 trace sampling, shown in the demo video.
  - Done when: the dataset page has a "Sample production traces" panel (collection, size, seed, time window,
    grounded and route filters) that previews the sample (`dry_run`: eligible count, cases, skip counts) and then
    creates the merged version; sampled `production` cases are visibly marked as candidate references to review;
    the offline demo project has stored RAG traces so the panel shows data; `docs/VIDEO_SCRIPT.md` includes the
    step within 60 s; lint, typecheck and web tests pass. Last planned task: the project is complete after it.
  - Status: done. The panel's two buttons share one form (`intent` = preview/create); dates are whole UTC days
    ("to" inclusive). Fix found on the demo: sampling also skips questions of curated cases with explicit keys
    (`kb-001`), not only matching keys. The seed adds an empty "Production samples" dataset (so sampling never
    touches the case-study dataset); verified end to end on an isolated local DB with the fake preset (80 traces,
    preview then v2 with 10 cases marked "Candidate · review"). Known quirk: RAG-run traces store the rendered
    prompt ("Answer the following question. Question: ...") as the question; ask-API traces store the raw question.

## UI polish

Goal: make `apps/web` look and feel like a professional product, one area per session. Skills: `frontend-design`
(visual direction), `ui-ux-pro-max` (reference lookups; run its scripts with `uv run --no-project python ...`),
Emil Kowalski skills (`emil-design-eng`, `break-ui`, `fix-layout-shift`), `web-design-guidelines` (audit).
Rules for every task: keep plain CSS (no Tailwind/UI kit unless a task says so), no new deps without need, reuse the
T31 tokens, keep `lib/` logic and tests intact, verify in the browser (light + dark, desktop + mobile width).

- [x] **T31 [opt] Design foundation** (`feat/ui-polish`) — Visual direction and design tokens for the whole app.
  - Done when: a short design plan (palette, type, spacing, radius, motion, principles) is written in
    `apps/web/DESIGN.md` and reviewed against generic "AI app" defaults; `globals.css` is reorganized around the
    tokens (color incl. dark mode, type scale with a deliberate font via `next/font`, spacing, radius, shadow,
    motion with `prefers-reduced-motion`); base primitives restyled: button variants, inputs/selects, labels,
    cards, tables (tabular numbers), badges, code blocks, focus-visible rings; every page still renders.
- [x] **T31b [opt] Design foundation v2** (`feat/t31b-design-v2`) — Redo of T31 with the design skills actually applied,
  covering what sits on the foundation: shell, login, overview, runs.
  - Done when: `DESIGN.md` records the refined direction with measured contrast; runs list, run detail, overview and
    login use it; worst-case data and loading states checked at mobile and desktop width, light and dark;
    `web-design-guidelines` findings in scope fixed; the other pages still render.
- [x] **T32 [opt] App shell and login** (`feat/t32-ui-shell`) — Sidebar, top bar, navigation, project switcher,
  login page.
  - Done when: the shell has clear hierarchy (brand, grouped nav with active state, user menu), skip link,
    page header pattern (title + description + actions) reused by every page, responsive collapse on mobile;
    login page matches the design.
- [x] **T32b [opt] App shell and login v2** (`feat/t32b-shell-v2`) — Redo of T32 with the design skills actually applied.
  - Done when: shell and login work in light and dark at mobile, tablet and desktop width, with the keyboard and with
    worst-case data; every signed-in page uses `PageHeader`; checked in the browser against the real API.
- [x] **T33 [opt] Runs and dashboard UI** (`feat/t33-ui-runs`) — Runs list, run detail, charts.
  - Done when: runs list and detail use the page header and table patterns; status badges, progress and
    metrics (quality, CIs, latency, cost) read at a glance; Recharts styled with the tokens (axes, tooltips,
    dark mode); empty, loading and error states designed.
- [x] **T33b [opt] Runs and dashboard UI v2** (`feat/t33b-runs-v2`) — Redo of T33 with the design skills actually applied.
  - Done when: status, progress, quality, CIs, latency and cost read at a glance; results are grouped by case and
    paginated; empty, loading and error states designed; checked in the browser in light and dark, at mobile, tablet
    and desktop width, with real and worst-case data.
- [ ] **T34 [opt] Datasets and prompts UI** (`feat/t34-ui-datasets-prompts`) — Lists, detail pages, version diff,
  CSV import and trace-sampling forms.
  - Done when: lists, forms and version diff follow the patterns; forms have inline errors and pending states;
    long content (questions, prompts) truncates or wraps cleanly; empty states guide the next action.
- [ ] **T35 [opt] Compare, review and calibration UI** (`feat/t35-ui-compare-review`) — Comparator, blind
  review and calibration pages.
  - Done when: side-by-side pairs are easy to scan, review keyboard shortcuts are visible, the confusion matrix
    and agreement numbers are legible; all three follow the patterns.
- [ ] **T36 [opt] Playground and case study UI** (`feat/t36-ui-playground-case-study`) — Streaming playground and
  public case-study page.
  - Done when: playground streaming output, token/cost info and controls are polished; the case-study page
    reads as a portfolio showcase (hero, findings, charts) and works on mobile.
- [ ] **T37 [opt] UI audit and hardening** (`feat/t37-ui-audit`) — Final review pass over all pages.
  - Done when: `web-design-guidelines` audit findings are fixed or justified; `break-ui` worst-case data checked on
    key tables; no layout shift on load; accessibility basics (labels, focus, contrast, headings) verified;
    screenshots of every page in light and dark mode reviewed; lint, typecheck and web tests pass.
