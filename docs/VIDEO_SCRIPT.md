# 60-second demo video script

Target: 60 s, screen recording of the deployed demo with voice-over. Times are cumulative.

| Time | Screen | Voice-over |
|---|---|---|
| 0-6 s | README title, then the dashboard | "When you change a prompt or a model, how do you know your LLM app didn't get worse? Assay makes that a test." |
| 6-14 s | Datasets: versions, dev/holdout split; Prompts: diff between two versions | "Datasets and prompts are versioned. The holdout split is never used to tune prompts." |
| 14-24 s | Runs: a run with 3 repetitions, checks and judge scores, bootstrap CIs | "Every run repeats each case several times and scores answers with deterministic checks and an LLM judge with a versioned rubric, reported with confidence intervals." |
| 24-32 s | Compare: two runs, paired difference, blind A/B view | "Comparisons are paired per case. A change only counts if its confidence interval excludes zero." |
| 32-40 s | Review queue (keys 1/2/3), then Calibration: kappa per rubric version | "Is the judge trustworthy? I label answers blind, and Assay measures judge-human agreement with Cohen's kappa, plus my own test-retest." |
| 40-46 s | A pull request with the assay-gate comment and a failed check | "In CI, a GitHub Action runs the dataset and blocks the pull request when quality drops." |
| 46-52 s | RAG trace steps (rewrite, retrieve, rerank, generate, verify); /case-study page | "It also evaluates a LangGraph RAG pipeline and an agent; the case study compares models, prompts and RAG." |
| 52-57 s | Datasets → "Production samples": Preview sample, Create version, the "Candidate · review" badges | "Online eval: a reproducible sample of production RAG answers becomes new cases, flagged for review." |
| 57-60 s | Architecture diagram, repo URL | "FastAPI, Postgres with pgvector, Next.js, free-tier models only. Code on GitHub." |

Recording notes: warm the API first (free host sleeps); use the "Case study (offline demo)" project, and say
the demo uses a fake model if real-model results are not published yet. Do not show real API keys.
Online eval step: the seed creates the empty "Production samples" dataset and its RAG runs store the traces it
samples. Click "Preview sample" once before recording (warms the page); in the take, Preview, then Create version.
Each Create version adds the next new questions, so repeated takes still show new cases (or change the seed).
