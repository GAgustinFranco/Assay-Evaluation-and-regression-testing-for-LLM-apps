# Learning Log

One entry per task (max 6 lines): key Python/AI concepts used, one design trade-off, and one likely
interview question with a short answer.

## T00 — Scaffold
- Concepts: `uv` manages Python version, venv and a lockfile (`uv.lock`) like npm + nvm combined;
  `pyproject.toml` is Python's `package.json`; dependency groups keep dev tools out of production.
- Async tests: `pytest-asyncio` (auto mode) runs `async def` tests; `httpx.ASGITransport` calls the app in-process.
- Trade-off: no root JS workspace yet (web is standalone) — less tooling now, add workspaces when the CLI exists.
- Q: Why ruff + mypy strict? A: ruff = fast lint/format in one tool; mypy strict catches type errors
  before runtime, which matters in a dynamically typed language.

## T01 — API base
- Concepts: app factory `create_app(settings)` lets tests build isolated apps; `pydantic-settings` parses
  env/.env into typed, validated fields; `@lru_cache` makes `get_settings()` a cheap singleton.
- Async SQLAlchemy: lazy `AsyncEngine` + `async_sessionmaker`; Alembic is sync, so `run_sync` bridges it.
- Trade-off: stdlib `logging` + a small JSON formatter instead of structlog — one less dep, fewer features.
- Q: Liveness vs readiness? A: liveness = process alive; readiness = can serve (DB reachable). `/health`
  returns 503 when the DB is down so load balancers stop routing traffic to it.

## T02 — Auth and tenancy
- Concepts: JWT access (15 min) + refresh (7 d) with a `type` claim and pinned algorithm; stdlib `scrypt`
  (salted, memory-hard) for passwords vs SHA-256 for high-entropy API keys (indexed lookup by hash).
- FastAPI dependency factories (`require_org_role(Role.OWNER)`) + `Annotated` aliases enforce tenancy per route.
- Trade-off: stateless refresh tokens (no DB table) — simple, but can't be revoked before expiry.
- Q: 404 or 403 for another tenant's resource? A: 404 — it hides whether the id exists; 403 is
  reserved for members whose role is too low.

## T03 — Datasets
- Concepts: immutable snapshots (`DatasetVersion` + copied cases) guarded by SQLAlchemy mapper events;
  `Annotated[list[CaseIn], AfterValidator(...)]` reusable validated types; stdlib `csv` + Pydantic per-row errors.
- Split: `sha256(dataset_id:key)` bucket < fraction → holdout; stable keys keep each case's split across versions.
- Trade-off: full copy per version (simple, trivially immutable) vs. deltas (less storage, harder reads).
- Q: Why a holdout set? A: tuning prompts on the same cases you report on overfits them; holdout gives an
  unbiased final score, so tuning flows read cases only through `cases_for(use="tuning")` (dev only).

## T04 — Prompts
- Concepts: `{{ name }}` templates parsed with a regex (`finditer` to extract, single-pass `re.sub` to render,
  so values are never re-expanded); stdlib `difflib.unified_diff` for `git diff`-style version diffs.
- Variables are extracted and stored per immutable version; rendering rejects missing *and* unexpected ones.
- Trade-off: tiny regex syntax instead of Jinja — no logic or loops, but no code execution from user data.
- Q: Why fail on unexpected variables? A: a typo (`contxt`) would otherwise silently render an empty or
  stale prompt and skew every eval score; failing fast surfaces it before any tokens are spent.

## T05 — Provider layer
- Concepts: `typing.Protocol` (structural typing: adapters match by shape, no base class); retries on
  408/429/5xx with exponential backoff + full jitter, honoring `Retry-After`; token-bucket rate limiter.
- Every call returns a frozen `Generation`/`Embeddings` with text, tokens, latency and estimated cost.
- Trade-off: plain httpx REST calls instead of vendor SDKs — more parsing code, but one retry/limit path
  and trivial offline tests with `httpx.MockTransport`.
- Q: Why jitter? A: without it, clients throttled together retry in lockstep and hit the 429 again.

## T06 — Runs
- Concepts: ARQ job queue on Redis (one job per case, `ctx` dict shared via `on_startup`, `Retry(defer=)`);
  run state machine queued → running → completed/failed/cancelled via conditional `UPDATE ... WHERE status IN`.
- Idempotency: key `run:case:repetition` is both the ARQ `_job_id` and a UNIQUE column, so replays never duplicate.
- Trade-off: cancel = status flag that pending jobs check (simple, no Redis bookkeeping) vs. aborting each job.
- Q: Why idempotency if the queue dedups job ids? A: queues are at-least-once (crashes, retries, expired
  ids); only the DB unique constraint guarantees one result even when two copies race.

## T07 — Deterministic checks (+ FK insert-order fix)
- Concepts: Pydantic discriminated union (`type` picks the model; bad regex/JSON Schema → 422 at config
  time); checks run in the same job right after generation; run snapshots the dataset's default checks.
- Fix: models have no `relationship()`, so one flush may INSERT children before parents (FK violation on
  Postgres); flush parents first, and tests run SQLite with `PRAGMA foreign_keys=ON` to catch it.
- Trade-off: check outcomes as a JSON column on the result (simple, one row) vs. a table (easier SQL stats).
- Q: Why deterministic checks before an LLM judge? A: free, exact, reproducible; the judge is for semantics.

## T08 — Rubric judge
- Concepts: immutable rubric versions (criteria + scored levels); judge reply parsed into Pydantic models,
  lenient about wrappers (fences/prose), strict about content, plus one repair retry showing the error.
- Pairwise judging asks in both orders (A,B) and (B,A); disagreement → tie flagged `consistent=false`.
- Trade-off: judge failures go to `judge_error` on a completed result (generation kept) vs. failing the case.
- Q: Why must the judge differ from the evaluated model? A: self-preference bias — models rate their own
  style higher; a distinct judge (and justification-before-level) makes scores more trustworthy.

## T09 — Repetitions and statistics
- Concepts: N repetitions per case (job key run:case:rep); percentile bootstrap CI of the mean; cases are the
  resampling unit (repetitions averaged first, they are correlated); paired comparison on shared cases.
- "Not significant" when the 95% CI of the difference contains 0; fixed seed → reproducible intervals.
- Trade-off: bootstrap (no normality assumption, works for 0/1 and bounded scores) vs. t-interval (cheaper).
- Q: Why pair the comparison? A: per-case differences cancel case difficulty, so smaller real changes show up.

## T10 — Langfuse integration
- Concepts: optional export via env (both keys or neither); decorator `TracedProvider` wraps providers only
  when enabled; a `ContextVar` groups a case's generation + judge calls into one trace (id = uuid5 of job key).
- Plain httpx to Langfuse's ingestion API (generations with usage/cost, spans for future RAG steps); errors swallowed.
- Trade-off: no SDK (zero new deps, full control, testable with MockTransport) vs. SDK batching/background flush.
- Q: Why must export failures never fail a run? A: observability is a copy; Postgres is the source of truth.

## T11 — Web base
- Concepts: BFF pattern — only the Next.js server calls the API; JWTs live in httpOnly SameSite=Lax cookies
  (JS can't read them); the Next 16 `proxy` refreshes a stale access token before the page renders.
- Typed client: `npm run gen:api` turns the FastAPI OpenAPI schema into TS types; `openapi-fetch` checks paths/bodies.
- Trade-off: server-side BFF (no tokens in the browser, no CORS) vs. SPA with tokens in localStorage (simpler, XSS-exposed).
- Q: Why httpOnly cookies over localStorage? A: an XSS script can read localStorage but never an httpOnly cookie.

## T12 — Web datasets and prompts
- Concepts: server actions bound with `action.bind(null, projectId, id)`; one `ActionForm` (useActionState) shows
  pending, errors, CSV row errors and success; `refresh()` re-renders after a mutation, `redirect()` after a create.
- Current project = cookie validated against the user's projects; GET forms (`?from=1&to=2`) drive the diff view.
- Trade-off: diff computed by the API (one source of truth, tested in Python) vs. in the browser (no round trip).
- Q: Why is CSV import all-or-nothing? A: a half-imported version would be a silent, unreproducible dataset change.

## T13 — Web runs and dashboard
- Concepts: live progress by polling — a client `AutoRefresh` calls `router.refresh()` every 2 s while the run is
  active (re-renders the server page with fresh data); results filtered via GET params (`?category=&status=`).
- Recharts bars show each metric's mean with `ErrorBar` offsets `[mean-ci_low, ci_high-mean]`; one chart per unit.
- Trade-off: polling (stateless, works through the BFF, stops when terminal) vs. SSE (instant, needs a stream proxy).
- Q: Why error bars instead of bare means? A: with few cases two runs can differ by noise; overlap shows uncertainty.

## T14 — Side-by-side comparator
- Concepts: blind A/B with a seeded shuffle (FNV-1a hash of run pair + case → mulberry32 → Fisher–Yates), so the
  order is random across cases but stable on reload; the server recomputes it, the browser only sends "A"/"B"/"tie".
- Preferences stored per (candidate, baseline, case) as baseline/candidate/tie via an idempotent PUT (upsert).
- Trade-off: reveal is client state (simple, honest-user blindness) vs. server-side reveal (truly hidden until asked).
- Q: Why store "baseline/candidate" instead of "A/B"? A: A/B is presentation; the data must mean the same after reload.

## T15 — Blind human review
- Concepts: stratified sampling (proportional quotas by largest remainder, ≥1 per category) with borderline results
  (judge "partial" 1/3–2/3, repair retry/judge error, checks vs judge disagreement) first; seeded, so the queue is stable.
- Blindness by architecture: the server component reads judge scores to order the queue, but only a score-free view
  reaches the browser. Labels stored per (result, labeller) via idempotent PUT; 1/2/3 + Enter via a keydown listener.
- Trade-off: borderline-first finds disagreements fast but biases the sample (calibration must weight or note it).
- Q: Why hide the judge score? A: anchoring — seeing it pulls human labels toward it and inflates agreement.

## T16 — Calibration
- Concepts: percent agreement vs Cohen's kappa ((p_o − p_e) / (1 − p_e), chance-corrected; undefined when p_e = 1),
  3×3 confusion matrix (judge scores mapped to classes with the 1/3–2/3 bands), Landis & Koch reading of kappa.
- Test-retest: a blind second label by the same person (`is_retest`, migration 0011) on a seeded re-label subsample;
  human self-agreement is the ceiling for judge-vs-human. History = one row per immutable rubric version.
- Trade-off: thresholding scores into 3 classes loses information vs a continuous metric, but matches human labels.
- Q: Why kappa, not just %? A: with skewed classes, two raters who always say "correct" agree a lot by chance alone.

## T17 — Regression gate
- Concepts: API-key `/ci/*` endpoints reuse the UI's run creation and paired comparison; runs store `git_ref`
  (migration 0012) so the baseline is "newest completed `main` run, same dataset version and prompt".
- Gate = drop > threshold AND 95% CI below 0; exit codes 0/1/2; composite Action posts one sticky PR comment (marker).
- Trade-off: requiring significance avoids flaky failures from LLM noise but can miss real small drops on tiny datasets.
- Q: Why not fail on any drop of the mean? A: with N cases, two identical prompts differ by chance; the CI says if it's real.

## T18 — RAG ingestion and retrieval
- Concepts: fixed (sliding window + overlap) vs recursive (paragraph → sentence → word) chunking with char offsets;
  pgvector `<=>` cosine distance; Postgres `tsvector` (generated column + GIN) with OR `to_tsquery`; RRF fusion.
- Two-stage retrieval: bi-encoder/BM25 candidates → cross-encoder rerank (TEI, swappable; fake in tests). recall@k, MRR.
- Trade-off: an unconstrained `vector` column lets collections use different models but rules out an HNSW index.
- Q: Why RRF instead of averaging scores? A: cosine and ts_rank live on different scales; ranks are comparable.

## T19 — RAG pipeline with LangGraph
- Concepts: `StateGraph` with a typed `TypedDict` state, a reducer (`Annotated[list, operator.add]`) to accumulate trace
  steps, and a conditional edge (verify → rewrite while not grounded, capped at 2 retries + `recursion_limit` guard).
- Citations use short markers ([S1]) mapped to chunk ids; groundedness is a fail-closed judge verdict (no citations → not grounded).
- Trade-off: LangGraph only orchestrates; nodes call our provider layer, so tests stay offline but we skip LangChain's integrations.
- Q: Why cap retries? A: unbounded self-correction burns quota and latency; after 2 tries, return "not grounded" honestly.

## T20 — RAG evaluation
- Concepts: faithfulness (claims supported by contexts), context relevance (relevant share of top-k), citation correctness
  (sentence→cited source support; unknown markers count wrong) as judge-scored 0..1 eval types stored per result.
- Run `target` "llm" vs "rag" on the same dataset; the paired comparator compares shared metrics (RAG ones need both runs RAG).
- Dependency inversion: the eval engine owns a `RagTarget` protocol; the worker (composition root) injects the LangGraph adapter.
- Trade-off: LLM-judged metrics need no labeled chunks but inherit judge bias; calibrate them against human labels (T16).
- Q: Why not reuse the pipeline's own groundedness verdict as faithfulness? A: the system must not grade itself; the eval judge is independent and claim-level.

## T21 — MCP server
- Concepts: MCP = JSON-RPC protocol where a client (Claude Desktop, IDE agent) discovers and calls server tools; stdio
  transport (stdout is the protocol channel, never print); `MCPServer` (`mcp` 2.x, ex-FastMCP) builds input schemas from type hints.
- The server is a thin API client authenticated with a project API key (same `/ci` endpoints as the CLI): one scope, no DB creds.
- Trade-off: going through HTTP adds a hop and needs the API running, but keeps auth/tenancy and logic in one place.
- Q: Why raise `ToolError` instead of any exception? A: it returns `isError` with a readable message the model can act on; crashes only say "Error executing tool".

## T22 — Streaming playground
- Concepts: SSE (`event:`/`data:` lines + blank line over one HTTP response); async generators (`async def` + `yield`) as
  `Provider.stream`, yielding text deltas then one final `Generation` so tokens/cost reuse the same accounting.
- Retries (429/5xx) only before the first token: after that a retry would duplicate text, so errors become an in-band `error` event.
- Trade-off: a Next.js Route Handler relays the stream (token stays in the httpOnly cookie) at the cost of one extra hop.
- Q: Why not `EventSource`? A: it only does GET and cannot send an Authorization header; `fetch` + `ReadableStream` can.

## T23 — Agent eval
- Concepts: LangGraph `interrupt()` + checkpointer: the run pauses before a sensitive tool, state is saved by `thread_id`,
  and `Command(resume=True|False)` continues it in a later request; a rejection becomes an observation the agent must handle.
- Metrics: exact tool-sequence match (accuracy + bootstrap CI over cases), multiset precision/recall, steps vs budget.
- Trade-off: in-memory checkpointer (simple, offline) loses paused sessions on restart; a Postgres saver would persist them.
- Q: How do you eval an agent that waits for humans? A: a fixed approval policy answers interrupts; count them to prove gating.

## T24 — Case study
- Concepts: a fictional knowledge base makes "RAG vs no RAG" a controlled experiment; paired bootstrap CIs per comparison;
  judge calibration (agreement, Cohen's kappa) per rubric version from blind human labels; findings generated from numbers.
- Resumable in-process runner: `execute_case` is idempotent, so a re-run only executes missing (case, repetition) pairs.
- Trade-off: a static JSON report (simple, public, deployable) instead of a live endpoint, at the cost of re-exporting.
- Q: How do you keep a case study honest? A: CIs + "significant only if the CI excludes 0", calibrated judge, stated limits.

## T25 — Release
- Concepts: free-tier deploy split by strength (Render web service for the API, Neon Postgres + pgvector, Vercel for
  Next.js); Infrastructure as Code with a Render Blueprint; ADRs as short, dated records of context/decision/consequences.
- `QUEUE_BACKEND=inline` runs jobs as asyncio tasks in the API (same `JobQueue` protocol), so one free service needs no Redis/worker.
- Trade-off: in-process jobs are lost if the host sleeps or restarts, unlike ARQ + Redis; acceptable for a demo only.
- Q: Why keep references to `asyncio.create_task` results? A: the loop holds tasks weakly; an unreferenced task can be garbage-collected mid-run.

## T26 — RAG router
- Concepts: route by the top cosine similarity between the question and the closest KB chunk; a threshold calibrated on
  held-out questions (KB 0.73-0.83 vs general 0.43-0.51 -> 0.62); "before/after" as paired comparisons with bootstrap CIs.
- Trade-off: a similarity threshold costs zero extra LLM calls and is deterministic and testable, but it depends on the
  embedding model and must be recalibrated; an LLM classifier is more semantic but adds a call and is nondeterministic.
- Q: How do you prove a fix didn't regress the old case? A: re-run both slices and require the CI on KB questions to stay ~0.

## T27 — Early stopping
- Concepts: sequential (round-by-round) sampling; a case-level bootstrap CI is mostly between-case spread, so repetitions
  only shrink the noise term sqrt(mean within-case variance / reps / cases); stop on "CI tight" or "noise negligible".
- Trade-off: checking after full rounds wastes a few calls vs per-case stopping, but every case keeps the same number
  of repetitions, so per-case means stay comparable and the paired comparisons stay valid.
- Q: Does repeated peeking at a CI bias it? A: yes (optional stopping); a minimum, a fixed tolerance and few looks limit it.

## T28 — HNSW indexes
- Concepts: HNSW is a layered proximity graph searched greedily (approximate kNN, tuned by m/ef_construction/ef_search);
  pgvector indexes need a fixed size, so a dimension-less column gets one partial expression index per dimension.
- Trade-off: ANN trades a little recall for sub-linear search; with filters (collection_id) iterative scans avoid
  returning fewer than k rows, and the router threshold may shift slightly vs the exact scan it was calibrated on.
- Q: Why must the query repeat `embedding::vector(768)` and `vector_dims(...) = 768`? A: the planner only uses an
  expression/partial index when the query matches its expression and implies its predicate.

## T29 — Online eval
- Concepts: online eval closes the loop production -> dataset; hash-based sampling (`sha256(seed:id)`, keep the lowest)
  is a reproducible random sample that stays stable as new traces arrive; dedupe by normalized-question key.
- Trade-off: using the production answer as `expected_answer` makes cases cheap but "silver" (it may be wrong), so
  sampled cases are tagged `production` and must be reviewed; filtering `grounded=false` targets likely failures.
- Q: Why not `ORDER BY random() LIMIT n`? A: not reproducible, and re-sampling later would pick a different set.

## T30 — Online eval UI
- Concepts: preview-then-commit with a `dry_run` flag (same code path, nothing saved); one form, two submit buttons,
  read via `new FormData(form, submitter)`; server actions return a typed state that `useActionState` renders.
- Trade-off: date inputs as whole UTC days ("to" inclusive -> exclusive `until` = next midnight) are simple and
  server-timezone-proof, but cannot pick hours; fine for sampling windows.
- Q: Why dedupe on the question as well as the key? A: curated cases often carry explicit keys (`kb-001`), so a key-only
  check would re-add a question the dataset already covers, with a worse ("silver") reference.

## T31 — Design foundation
- Concepts: CSS custom properties as design tokens (one `:root` block, overridden in `prefers-color-scheme: dark`);
  `next/font` self-hosts fonts at build time and exposes them as CSS variables; `:focus-visible` rings; `tabular-nums`.
- Trade-off: global element styles (inputs, selects) restyle every page at once without touching TSX, but any
  page-specific control must now override them instead of starting from browser defaults.
- Q: Why keep the accent apart from status colors? A: "selected" (gold) must never be read as "passed" (green);
  status is also always shown as text in a badge, never color alone.

## T32 — App shell and login
- Concepts: a server layout passes server-rendered nodes as props to a small client `ShellFrame` that owns only the
  mobile drawer state; `<details>/<summary>` gives a no-JS, keyboard-accessible account menu; skip link + `tabIndex={-1}` on `<main>`.
- Trade-off: the drawer hides with `visibility` (out of tab order, no inert polyfill) instead of a full focus trap:
  simpler, Escape and backdrop close it, but Tab can still leave the open drawer.
- Q: Why a `PageHeader` component instead of styling each `<h1>`? A: one h1 + description + actions slot per page
  keeps hierarchy and spacing identical everywhere, and later pages only pass props.

## T33 — Runs and dashboard UI
- Concepts: `loading.tsx`/`error.tsx` are Next.js route-segment Suspense and error boundaries; a div meter with
  `role="progressbar"` + `aria-value*` replaces `<progress>`; Recharts colors via `var(--chart-*)` follow dark mode.
- Trade-off: chart colors as CSS variables keep one source of truth, but SVG props can't read computed values, so
  anything Recharts measures (axis width) still needs hand-tuned numbers per chart.
- Q: Why show a table under every chart? A: means and CIs stay readable without hovering or seeing color, and
  screen readers get the numbers directly.

## T31b — Design foundation v2
- Concepts: WCAG contrast is a computed ratio (4.5:1 text, 3:1 input borders), so measure it; a forest-plot interval shows
  mean and uncertainty in one mark; a skeleton only prevents layout shift if its heights match the real page.
- Trade-off: replacing Recharts with a CSS interval gives less code and one drawing everywhere, but no built-in tooltips or axes.
- Q: CLS was 0.0001 but the run page still jumped 91px. Why? A: replacing a skeleton with new elements is not counted as
  a shift (the API tracks elements that persist), so compare positions before and after loading as well.

## T32b — App shell and login v2
- Concepts: a disclosure menu (button + `aria-expanded`) needs less than `role="menu"`; CSS transitions reverse from where they
  are, keyframes restart; `useOptimistic` shows the new project before the server confirms it.
- Trade-off: a custom project menu allows grouping and filtering, but focus, Escape and outside clicks are now our code.
- Q: Why not switch project while the user moves through the list? A: each switch reloads data, so arrow keys would
  trigger a chain of requests; moving only shows focus, Enter or a click confirms.

## T33b — Runs and dashboard UI v2
- Concepts: small multiples (one bar per repetition) show consistency that a mean hides; `useLinkStatus` marks a link as
  pending while the server renders; `:has()` lets that marker dim the table without client state.
- Trade-off: filters and pages live in the URL and render on the server, so links are shareable, but each click is a request.
- Q: Why no interval on the category means? A: with 6 to 10 cases it would be very wide and invite comparing noise; the
  page shows the case count and says small categories vary a lot.

## T34 — Datasets and prompts UI
- Concepts: a line diff is a longest-common-subsequence problem; `loading.tsx` also covers nested routes, and a route group
  limits it; `setCustomValidity` puts our own rules into the browser's form validation.
- Trade-off: checking the CSV in the browser gives instant row errors, but the rules now live in two places; the API stays the authority.
- Q: Why validate again on the server? A: browser checks are for the user's comfort; anyone can call the API directly, and only
  the server sees conflicts such as a duplicate name.

## T35 — Compare, review and calibration UI
- Concepts: props of a client component travel in the HTML, so hiding a value with CSS or state does not keep it secret;
  `useEffectEvent` gives a key listener the latest state; Cohen's kappa is agreement beyond chance.
- Trade-off: run names load only after a pick, so a blind review stays blind, but seeing them costs one more request.
- Q: How do you prove a review is blind? A: search the HTML and every response for the model and judge values, not just the
  screen; before this task the page carried 600 judge scores that nobody could see.

## T36 — Playground and case study UI
- Concepts: an `AbortController` ends the browser's request and, through our route, the model's; `useSyncExternalStore` tells
  when React has taken over the server's HTML; the CSS unit `ch` depends on the font, so it moves text when a web font arrives.
- Trade-off: text is painted at most every 50 ms, so fast models do not flood React, but each token shows slightly late.
- Q: How do you know a stream really finished? A: only the final `done` event says so; a connection that just closes is
  shown as cut, with the partial text kept.

## T37 — UI audit and hardening
- Concepts: worst-case data (long names, zero, one, 1,000 rows) finds breaks that demo data hides; an `error.tsx` does not catch
  its own segment's layout; Next's `retry` asks the server again, while `reset` only redraws the same error.
- Trade-off: a failed request now shows an error instead of an empty list: less friendly, but it never says "no runs" by mistake.
- Q: How do you test an error screen? A: make the API fail, bring it back, press "Try again" and check that the page
  recovers; ours looked right and had never worked.
