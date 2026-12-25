// Public case-study page: renders content/case-study.json, the report written by
// `uv run python -m app.case_study run` in apps/api. Outside the "(app)" group, so no sign-in.
import { readFile } from "node:fs/promises";
import path from "node:path";

import type { Metadata } from "next";
import Link from "next/link";

import { agreed, formatKappa } from "@/lib/calibration.ts";
import {
  findingGroups,
  judgeCheck,
  parseReport,
  runNotes,
  storyHolds,
  systemRows,
  type CaseStudyReport,
} from "@/lib/case-study.ts";
import { formatCount } from "@/lib/format.ts";

import { BrandLockup } from "../_components/brand.tsx";
import { EmptyState } from "../_components/empty-state.tsx";
import { AllNumbers, JudgeSection, RunsTable, runName } from "./evidence.tsx";
import { Findings } from "./findings.tsx";
import { ScoreTable } from "./score-table.tsx";

const TITLE = "Case study · Assay";
const DESCRIPTION =
  "Two models, two prompts, with and without retrieval, measured on 100 questions with confidence intervals.";

export const metadata: Metadata = {
  title: TITLE,
  description: DESCRIPTION,
  openGraph: { title: TITLE, description: DESCRIPTION, type: "article" },
};

const REPORT_PATH = path.join(process.cwd(), "content", "case-study.json");
const RUN_COMMAND = "uv run python -m app.case_study run --preset ollama --email you@example.com";
const SOURCE_URL = "https://github.com/GAgustinFranco/Assay-Evaluation-and-regression-testing-for-LLM-apps";

// UTC, so the date does not depend on where the page was built.
const DATE = new Intl.DateTimeFormat("en", { dateStyle: "long", timeZone: "UTC" });

const RAG_COLUMNS = [
  { title: "Faithfulness", note: "Claims its sources support" },
  { title: "Context relevance", note: "Retrieved passages that matter" },
  { title: "Citation correctness", note: "Citations that hold up" },
];

async function loadReport(): Promise<CaseStudyReport | null> {
  try {
    return parseReport(await readFile(REPORT_PATH, "utf8"));
  } catch {
    return null; // no report yet
  }
}

export default async function CaseStudyPage() {
  const report = await loadReport();
  return (
    <>
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <header className="case-top">
        <Link href="/" className="brand" aria-label="Assay, home">
          <BrandLockup />
        </Link>
        <nav aria-label="Project">
          <a href={SOURCE_URL}>Source code</a>
          <Link href="/">Open the app</Link>
        </nav>
      </header>
      <main id="main" className="case-study" tabIndex={-1}>
        {report ? <Report report={report} /> : <NoReport />}
      </main>
    </>
  );
}

function NoReport() {
  return (
    <>
      <h1>Case study</h1>
      <EmptyState title="No results yet">
        The study has not been run on this deployment. It uses free-tier or local models. Set up the API, register a
        user, then run this from <code>apps/api</code>:
      </EmptyState>
      <pre className="code-block">{RUN_COMMAND}</pre>
    </>
  );
}

function Report({ report }: { report: CaseStudyReport }) {
  const { setup, dataset } = report;
  const notes = runNotes(report);
  const ragRuns = report.runs.filter((run) => run.target === "rag");
  const answers = report.runs.reduce((sum, run) => sum + (run.counts?.results ?? 0), 0);
  return (
    <>
      <Hero report={report} />

      <dl className="spec case-facts">
        <div>
          <dt>Questions</dt>
          <dd>
            {dataset.kb_cases} company, {dataset.general_cases} general
          </dd>
        </div>
        <div>
          <dt>Answers measured</dt>
          <dd>{formatCount(answers)}</dd>
        </div>
        <div>
          <dt>Model A</dt>
          <dd translate="no">{setup.models.A}</dd>
        </div>
        <div>
          <dt>Model B</dt>
          <dd translate="no">{setup.models.B}</dd>
        </div>
        <div>
          <dt>Judge</dt>
          <dd translate="no">{setup.judge}</dd>
        </div>
        <div>
          <dt>Report date</dt>
          <dd>
            <time dateTime={report.generated_at}>{DATE.format(new Date(report.generated_at))}</time>
          </dd>
        </div>
      </dl>

      {report.comparisons.length > 0 && (
        <section className="section" aria-labelledby="findings-title">
          <h2 id="findings-title">What changed the answers</h2>
          <p className="case-text muted">
            Each row compares two versions on the same questions. The streak is the 95% interval of the difference in
            judge score. When it touches the dashed line at 0, the difference could be chance.
          </p>
          <Findings groups={findingGroups(report.comparisons)} />
        </section>
      )}

      {ragRuns.length > 0 && (
        <section className="section" aria-labelledby="retrieval-title">
          <h2 id="retrieval-title">How good was the retrieval itself?</h2>
          <p className="case-text">
            The judge also scored the steps in between, from 0 to 1, over all questions.{" "}
            {ragRuns.some(({ key }) => key.endsWith("-router")) &&
              "With the router, general questions skip retrieval. They have no sources, so their faithfulness counts as 0."}
          </p>
          <ScoreTable
            label="Retrieval quality"
            rowHeader="Run"
            columns={RAG_COLUMNS}
            rows={ragRuns.map(({ key, label, metrics }) => ({
              key,
              label: runName(label),
              scores: [metrics.faithfulness, metrics.context_relevance, metrics.citation_correctness],
            }))}
          />
        </section>
      )}

      <JudgeSection report={report} />

      {report.runs.length > 0 && (
        <section className="section" aria-labelledby="runs-title">
          <h2 id="runs-title">Every run</h2>
          <p className="case-text muted">
            Scores here mix company and general questions, so a run can look average while failing one kind completely.
            Latency depends on how busy the free tier was.
          </p>
          <RunsTable runs={report.runs} />
          {notes.length > 0 && (
            <ul className="case-list small">
              {notes.map((note) => (
                <li key={note}>{runName(note)}</li>
              ))}
            </ul>
          )}
          {report.comparisons.length > 0 && <AllNumbers report={report} />}
        </section>
      )}

      <section className="section" aria-labelledby="method-title">
        <h2 id="method-title">How it was measured</h2>
        <p className="case-text">
          Every question was answered {setup.repetitions === 1 ? "once" : `${setup.repetitions} times`} at temperature{" "}
          {setup.temperature}, in up to {formatCount(setup.max_tokens)} tokens. Scores are averaged per question first.
          The intervals come from resampling the questions (bootstrap), in pairs when two runs are compared.
        </p>
        <dl className="spec case-facts">
          <div>
            <dt>Dataset</dt>
            <dd>
              {dataset.name}, version {dataset.version}
            </dd>
          </div>
          <div>
            <dt>Knowledge base</dt>
            <dd>{formatCount(setup.knowledge_base.length)} documents</dd>
          </div>
          <div>
            <dt>Embeddings</dt>
            <dd translate="no">{setup.embedding}</dd>
          </div>
        </dl>
        <details className="case-details">
          <summary>The prompts</summary>
          {Object.entries(setup.prompts).map(([name, template]) => (
            <div key={name}>
              <h3>{name.charAt(0).toUpperCase() + name.slice(1)}</h3>
              <pre className="code-block">{template}</pre>
            </div>
          ))}
        </details>
      </section>

      {report.limitations.length > 0 && (
        <section className="section" aria-labelledby="limits-title">
          <h2 id="limits-title">What this does not show</h2>
          <ul className="case-list">
            {report.limitations.map((limitation) => (
              <li key={limitation}>{limitation}</li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

/** The conclusion, then the six numbers it rests on, then how much to trust them. */
function Hero({ report }: { report: CaseStudyReport }) {
  const { dataset } = report;
  const systems = systemRows(report);
  const holds = storyHolds(report);
  const check = judgeCheck(report)?.judge_vs_human;
  return (
    <>
      {report.offline_demo && (
        <p className="card notice" role="note">
          <strong>Offline demo data.</strong> A fake model wrote these answers to test the page. The numbers say nothing
          about real models.
        </p>
      )}
      <h1>
        {holds
          ? "Retrieval fixed the company questions but broke the general ones. A router solved that."
          : "Case study: prompts, models and retrieval in a support assistant"}
      </h1>
      <p className="case-lede">
        We asked a support assistant {formatCount(dataset.cases)} questions: {dataset.kb_cases} about a fictional e-bike
        company that only its documents describe, and {dataset.general_cases} of general knowledge.{" "}
        {holds &&
          "With retrieval it could answer about the company, but it refused everything its documents don’t cover. The router sends those questions straight to the model."}
      </p>
      {systems && (
        <figure className="case-figure">
          <ScoreTable
            large
            label="Judge score of each version, by kind of question"
            rowHeader="Version"
            columns={[
              { title: "Company questions", note: `${dataset.kb_cases} questions` },
              { title: "General questions", note: `${dataset.general_cases} questions` },
            ]}
            rows={systems.map(({ label, kb, general }) => ({ key: label, label, scores: [kb, general] }))}
          />
          <figcaption>
            Judge score from 0 to 1, for model A.{holds && " Model B shows the same pattern."} The streak is the 95%
            interval, the mark is the mean.{" "}
            {check && (
              <>
                <strong>
                  The judge is a model too, and it agreed with a person on only {agreed(check.matrix)} of {check.n}{" "}
                  answers
                </strong>{" "}
                (κ {formatKappa(check.kappa)}). Read the scores as comparisons, not as grades.
              </>
            )}
          </figcaption>
        </figure>
      )}
    </>
  );
}
