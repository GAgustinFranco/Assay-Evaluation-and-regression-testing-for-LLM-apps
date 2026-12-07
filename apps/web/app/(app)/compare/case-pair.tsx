"use client";
// One case of the blind comparator: outputs labelled A/B, a pick form, and a reveal toggle.

import { useActionState, useState } from "react";

import type { Pick } from "@/lib/compare.ts";
import { INITIAL_FORM_STATE, type FormState } from "@/lib/forms.ts";

export interface OutputView {
  repetition: number;
  output: string | null;
  error: string | null;
  failedChecks: string[];
  judgeScore: number | null;
}

export interface SideView {
  label: "A" | "B";
  /** Shown only after "Reveal", e.g. "baseline · run 1a2b3c4d · gemini-2.0-flash". */
  identity: string;
  outputs: OutputView[];
}

interface CasePairProps {
  caseKey: string;
  category: string;
  input: string;
  sides: [SideView, SideView];
  currentPick: Pick | null;
  action: (previous: FormState, formData: FormData) => Promise<FormState>;
}

const PICKS: { value: Pick; label: string }[] = [
  { value: "A", label: "A is better" },
  { value: "tie", label: "Tie" },
  { value: "B", label: "B is better" },
];

export function CasePair({ caseKey, category, input, sides, currentPick, action }: CasePairProps) {
  const [state, formAction, pending] = useActionState(action, INITIAL_FORM_STATE);
  const [revealed, setRevealed] = useState(false);

  return (
    <article className="card">
      <header className="pair-header">
        <h3>
          <span className="mono">{caseKey}</span> <span className="muted small">{category}</span>
        </h3>
        <button type="button" className="link-button small" onClick={() => setRevealed((value) => !value)}>
          {revealed ? "Hide runs" : "Reveal runs"}
        </button>
      </header>
      <details>
        <summary className="small muted">Prompt sent</summary>
        <pre className="code-block">{input}</pre>
      </details>
      <div className="columns">
        {sides.map((side) => (
          <section key={side.label} className="pair-side">
            <h4>
              {side.label}
              {revealed && <span className="muted small"> — {side.identity}</span>}
            </h4>
            {side.outputs.map((output) => (
              <div key={output.repetition}>
                {side.outputs.length > 1 && <p className="muted small">Repetition {output.repetition + 1}</p>}
                {output.output !== null && <pre className="code-block">{output.output}</pre>}
                {output.error && <p className="form-error small">{output.error}</p>}
                {output.failedChecks.map((name) => (
                  <p key={name} className="text-error small">
                    ✗ {name}
                  </p>
                ))}
                {revealed && output.judgeScore !== null && (
                  <p className="muted small">Judge score {output.judgeScore.toFixed(2)}</p>
                )}
              </div>
            ))}
          </section>
        ))}
      </div>
      {/* React passes the clicked button's name/value in the FormData, so one form serves 3 picks. */}
      <form action={formAction} className="inline-form pick-form">
        {PICKS.map((pick) => (
          <button
            key={pick.value}
            type="submit"
            name="pick"
            value={pick.value}
            className={currentPick === pick.value ? "button" : "button button-outline"}
            aria-pressed={currentPick === pick.value}
            disabled={pending}
          >
            {pick.label}
          </button>
        ))}
        {state.error && (
          <span role="alert" className="form-error small">
            {state.error}
          </span>
        )}
        {!state.error && currentPick === null && <span className="muted small">Not rated yet</span>}
      </form>
    </article>
  );
}
