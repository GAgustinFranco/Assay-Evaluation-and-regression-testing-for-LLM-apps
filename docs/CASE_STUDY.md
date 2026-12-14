# Case study: how to run it

The case study (`apps/api/app/case_study`) seeds a project, runs the matrix below in-process (no Redis or
worker needed) and writes `apps/web/content/case-study.json`, which the public `/case-study` page renders.
Free tiers or local models only.

## Matrix

| Run | Model | Prompt | Target | Rubric |
|---|---|---|---|---|
| `llm-a-baseline`, `llm-a-concise` | A | baseline / concise | no RAG | v2 |
| `llm-b-baseline`, `llm-b-concise` | B | baseline / concise | no RAG | v2 |
| `rag-a-baseline`, `rag-b-baseline` | A / B | baseline | RAG (+ faithfulness, context relevance, citations) | v2 |
| `calibration-a-v1` | A | baseline | no RAG | v1 (1 repetition) |

Dataset: 100 cases, 70 about Larkspur Cycles (a fictional company described only by the 9-document knowledge
base) and 30 general-knowledge questions. Default: 3 repetitions, temperature 0.7.

## Run

1. `docker compose up -d`, then in `apps/api`: `uv run alembic upgrade head`.
2. Register a user in the web app (or `POST /auth/register`).
3. Configure `.env`. RAG needs real embeddings: `EMBEDDING_PROVIDER=ollama` (`ollama pull nomic-embed-text`) or
   `gemini`. For `--preset groq` set `GROQ_API_KEY`; for `--preset ollama` pull `llama3.2:3b`, `qwen2.5:3b` and
   the judge `qwen2.5:7b`. Model names change: check them, or override with `--model-a`, `--model-b`, `--judge`
   (`provider:model`).
4. From `apps/api`:

   ```bash
   uv run python -m app.case_study run --preset ollama --email you@example.com
   ```

   `--limit 10 --repetitions 1` gives a quick smoke run (separate dataset). The command is resumable: stop it
   or hit a daily quota, run it again later and only missing results are executed. 429s are retried by the
   provider layer and then with a longer backoff (15 s, 30 s, 60 s...); results that still fail are stored as
   failed and reported. `--preset fake` gives an offline demo, clearly flagged on the page.

   The published report used `--preset gemini`, which needs `GEMINI_API_KEY` and `EMBEDDING_PROVIDER=gemini`.
   It also needs `GEMINI_THINKING_LEVEL=minimal`: thinking models count their reasoning inside `max_tokens`
   and can otherwise return empty answers. Run it with `--concurrency 4`. Free daily quotas are small
   (Flash Lite: 500 requests/day, and a RAG job uses about 3-5 of them), so split long runs with
   `--only <slot>` and `--max-jobs N`. Run the same command the next day to continue. Write intermediate
   reports elsewhere with `--out`.

## Calibrate the judge, then re-export

Label a sample of results in **Review** (project "Case study"): some from `calibration-a-v1` (rubric v1) and
some from a v2 run, plus a retest pass from **Calibration**. Then rebuild the report only:

```bash
uv run python -m app.case_study report --preset ollama --email you@example.com
```

Use the same preset/model options as the run. The page is prerendered at build time: restart `next dev` or
rebuild after updating the report. Commit `apps/web/content/case-study.json` to publish real results.
