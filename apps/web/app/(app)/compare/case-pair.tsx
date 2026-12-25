"use client";
// One case of the blind comparator. Its props hold two unnamed answers and nothing else: which run wrote them,
// their judge scores and their failed checks come from the server only after a pick is stored.
import Link from "next/link";
import { startTransition, useActionState, useId, useOptimistic, useState, useTransition, type FormEvent } from "react";

import { parsePick, repetitionsLabel, type Answer, type Pick } from "@/lib/compare.ts";
import { INITIAL_FORM_STATE } from "@/lib/forms.ts";
import { humanize } from "@/lib/format.ts";

import { guarded, type FormAction } from "../guarded.ts";
import { LongText } from "../long-text.tsx";
import type { Reveal, RevealedSide } from "./actions.ts";

/** Answers are read in full to be judged, so they are cut much later than text in a table. */
const ANSWER_LINES = 14;

interface CasePairProps {
  caseKey: string;
  category: string;
  question: string;
  expected: string;
  /** In screen order: A, then B. */
  sides: [Answer[], Answer[]];
  repetitions: number;
  currentPick: Pick | null;
  pick: FormAction;
  reveal: () => Promise<Reveal>;
}

const PICKS: { value: Pick; label: string }[] = [
  { value: "A", label: "A is better" },
  { value: "tie", label: "Tie" },
  { value: "B", label: "B is better" },
];

/** The button that reveals the runs goes away when they appear, so the focus moves on to them. */
function focusOnMount(node: HTMLElement | null) {
  node?.focus({ preventScroll: true });
}

export function CasePair(props: CasePairProps) {
  const { caseKey, category, question, expected, sides, repetitions } = props;
  const [saved, setSaved] = useState(props.currentPick);
  const [shown, showNow] = useOptimistic(saved); // the button fills at once and goes back if saving fails
  const [state, submit, saving] = useActionState(async (previous: typeof INITIAL_FORM_STATE, formData: FormData) => {
    const result = await guarded(props.pick)(previous, formData);
    if (!result.error) startTransition(() => setSaved(parsePick(String(formData.get("pick")))));
    return result;
  }, INITIAL_FORM_STATE);
  const [revealed, setRevealed] = useState<Reveal | null>(null);
  const [revealing, startReveal] = useTransition();
  const titleId = useId();

  const error = state.error ?? revealed?.error;

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const button = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    const pick = parsePick(button?.value ?? "");
    // The buttons are not disabled while saving: a disabled button loses the keyboard focus.
    if (!pick || saving || revealing || revealed?.sides) return;
    const formData = new FormData();
    formData.set("pick", pick);
    startTransition(() => {
      showNow(pick);
      submit(formData);
    });
  }

  function onReveal() {
    if (revealing) return;
    startReveal(async () => {
      const result = await props.reveal().catch(() => ({ error: "The server did not answer. Try again." }));
      startTransition(() => setRevealed(result));
    });
  }

  return (
    <article className="pair" aria-labelledby={titleId}>
      <header className="pair-header">
        <h3 id={titleId} className="mono truncate" title={caseKey} translate="no">
          {caseKey}
        </h3>
        {category && (
          <span className="muted small truncate" title={category}>
            {category}
          </span>
        )}
      </header>
      <div className="case-question">
        <div>
          <p className="output-label small">Prompt</p>
          <LongText text={question} label={`the prompt of ${caseKey}`} lines={ANSWER_LINES} />
        </div>
        {expected && (
          <div>
            <p className="output-label small">Expected answer</p>
            <LongText text={expected} label={`the expected answer of ${caseKey}`} lines={ANSWER_LINES} />
          </div>
        )}
      </div>
      <div className="pair-sides">
        {sides.map((answers, index) => {
          const label = index === 0 ? "A" : "B";
          return (
            <section key={label} className="answer" data-picked={shown === label || undefined}>
              <h4>
                <span className="visually-hidden">Answer </span>
                {label}
              </h4>
              {answers.map((answer) => (
                <div key={answer.repetitions[0]} className="answer-text">
                  {repetitions > 1 && (
                    <p className="output-label small">{repetitionsLabel(answer.repetitions, repetitions)}</p>
                  )}
                  {answer.text === null ? (
                    <p className="muted">No answer. The generation failed.</p>
                  ) : answer.text.trim() === "" ? (
                    <p className="muted">Empty answer.</p>
                  ) : (
                    <LongText text={answer.text} label={`answer ${label}`} lines={ANSWER_LINES} />
                  )}
                </div>
              ))}
            </section>
          );
        })}
      </div>
      <form onSubmit={onSubmit} className="pick-form" aria-busy={saving || revealing}>
        <div className="pick-buttons" role="group" aria-label={`Your pick for ${caseKey}`}>
          {PICKS.map((pick) => (
            <button
              key={pick.value}
              type="submit"
              value={pick.value}
              className="button button-outline"
              aria-pressed={shown === pick.value}
              aria-disabled={(revealed?.sides && shown !== pick.value) || undefined}
            >
              {pick.label}
            </button>
          ))}
        </div>
        {/* One slot of fixed height for whatever comes after the pick. */}
        <div className="pick-after small">
          {revealed?.sides ? (
            <span className="muted">Your pick is locked now that you have seen the runs.</span>
          ) : saved ? (
            <button type="button" className="link-button" onClick={onReveal}>
              {revealing ? "Loading runs…" : "Show runs"}
              <span className="visually-hidden"> of {caseKey}</span>
            </button>
          ) : (
            !error && <span className="muted">You can see the runs after you pick.</span>
          )}
          {error && (
            <span role="alert" className="form-error">
              {error}
            </span>
          )}
        </div>
        <p role="status" className="visually-hidden">
          {state.message}
        </p>
      </form>
      {revealed?.sides && (
        <div
          ref={focusOnMount}
          tabIndex={-1}
          role="group"
          aria-label={`Runs of ${caseKey}`}
          className="pair-sides pair-reveal"
        >
          {revealed.sides.map((side) => (
            <RevealedRun key={side.label} side={side} />
          ))}
        </div>
      )}
    </article>
  );
}

function RevealedRun({ side }: { side: RevealedSide }) {
  const judged = side.judgeScores.some((score) => score !== null);
  return (
    <dl className="reveal">
      <div>
        <dt>
          {side.label} is the {side.role}
        </dt>
        <dd>
          <Link href={`/runs/${side.runId}`} translate="no">
            {side.model}
          </Link>
        </dd>
      </div>
      <div>
        <dt>{side.judgeScores.length > 1 ? "Judge scores" : "Judge score"}</dt>
        <dd>{judged ? side.judgeScores.map((score) => score?.toFixed(2) ?? "none").join(", ") : "Not judged"}</dd>
      </div>
      <div>
        <dt>Failed checks</dt>
        <dd>{side.failedChecks.length > 0 ? side.failedChecks.map(humanize).join(", ") : "None"}</dd>
      </div>
      {side.errors.map((error) => (
        <div key={error}>
          <dt>Error</dt>
          <dd className="mono">{error}</dd>
        </div>
      ))}
    </dl>
  );
}
