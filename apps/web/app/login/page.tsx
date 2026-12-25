import type { Metadata } from "next";
import Link from "next/link";

import caseStudy from "@/content/case-study.json";
import { safeNextPath } from "@/lib/auth/tokens.ts";

import { Streak } from "../(app)/runs/measurements.tsx";
import { BrandLockup } from "../_components/brand.tsx";
import { LoginForm } from "./login-form.tsx";

export const metadata: Metadata = { title: "Sign in · Assay" };

// The panel shows real measurements from the case study, not decoration: same model, same 100 questions.
const SHOWN_RUNS = [
  { key: "llm-a-baseline", label: "Model alone" },
  { key: "rag-a-baseline", label: "With retrieval" },
  { key: "rag-a-router", label: "With retrieval and router" },
];

const MEASURED = SHOWN_RUNS.flatMap(({ key, label }) => {
  const score = caseStudy.runs.find((run) => run.key === key)?.metrics.judge_score;
  return score ? [{ label, mean: score.mean, low: score.ci_low, high: score.ci_high }] : [];
});

export default async function LoginPage({ searchParams }: PageProps<"/login">) {
  const { next } = await searchParams;
  return (
    <div className="login-page">
      <main className="login-main">
        <div className="login-panel">
          <span className="login-brand">
            <BrandLockup />
          </span>
          <h1>Sign in</h1>
          <p className="muted">Sign in to evaluate your LLM apps.</p>
          <LoginForm next={safeNextPath(next)} />
        </div>
      </main>
      {/* Touchstone panel: what the product does and what it measures. On narrow screens, only the measurements. */}
      <aside className="login-aside">
        <BrandLockup />
        <div className="login-aside-body">
          <p className="login-tagline">Automated tests for AI systems.</p>
          <p className="login-aside-text">
            Datasets, versioned prompts and repeated runs, scored by checks and judges with confidence
            intervals, and a regression gate on every pull request.
          </p>
        </div>
        {!caseStudy.offline_demo && MEASURED.length > 0 && (
          <figure className="login-sample">
            <dl>
              {MEASURED.map((row) => (
                <div key={row.label}>
                  <dt>{row.label}</dt>
                  <dd>
                    {row.mean.toFixed(2)}
                    <span className="login-sample-interval">
                      {" "}
                      {row.low.toFixed(2)} – {row.high.toFixed(2)}
                    </span>
                  </dd>
                  <dd>
                    <Streak low={row.low} high={row.high} mean={row.mean} max={1} />
                  </dd>
                </div>
              ))}
            </dl>
            <figcaption>
              Judge score from 0 to 1 over {caseStudy.dataset.cases} questions. The streak is the 95% interval, the
              mark is the mean. <Link href="/case-study">Read the case study</Link>
            </figcaption>
          </figure>
        )}
      </aside>
    </div>
  );
}
