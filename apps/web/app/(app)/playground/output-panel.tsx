"use client";
// Everything about one run in one place: the Run/Stop button, how it is going, the text and its measurements.
// Its boxes have fixed sizes, so nothing on the page moves while an answer arrives.
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type RefObject } from "react";

import { formatCount } from "@/lib/format.ts";
import { formatCost, formatMs, tokensPerSecond, type PlaygroundResult } from "@/lib/playground.ts";

import { StatusBadge } from "../runs/run-status.tsx";
import { COST_NOTE } from "./copy.tsx";
import { isRunning, type Ending, type StreamState } from "./use-stream.ts";

/** Closer to the end than this counts as "reading along", so new text keeps scrolling into view. */
const FOLLOW_PX = 70;

const STATUS: Record<Exclude<StreamState["phase"], "idle">, { status: string; label: string }> = {
  waiting: { status: "queued", label: "Waiting for the model" },
  streaming: { status: "running", label: "Writing" },
  completed: { status: "completed", label: "Finished" },
  stopped: { status: "cancelled", label: "Stopped" },
  failed: { status: "failed", label: "Failed" },
};

/** False in the server's HTML and until React takes over; nothing to subscribe to, it changes once. */
const useHydrated = () =>
  useSyncExternalStore(
    () => () => {},
    () => true,
    () => false,
  );

interface OutputPanelProps {
  state: StreamState;
  formId: string;
  panelRef: RefObject<HTMLElement | null>;
  onStop: () => void;
}

export function OutputPanel({ state, formId, panelRef, onStop }: OutputPanelProps) {
  const running = isRunning(state);
  const hydrated = useHydrated();
  return (
    <section ref={panelRef} className="card playground-panel" aria-labelledby="output-title">
      <div className="playground-head">
        <h2 id="output-title">Output</h2>
        {/* Announces each step, not each token. */}
        <span className="playground-status" role="status">
          {state.phase !== "idle" && <StatusBadge {...STATUS[state.phase]} />}
        </span>
        {running && <Elapsed />}
        {/* One button that changes, so Stop is where the pointer and the focus already are. */}
        <button
          type={running ? "button" : "submit"}
          form={formId}
          // Before React runs, the browser would submit the form itself: a reload with the prompt in the address.
          disabled={!hydrated}
          className={running ? "button button-outline" : "button"}
          onClick={(event) => {
            if (!running) return;
            // By the time the browser acts on this click the button is "Run" again, and it would start over.
            event.preventDefault();
            if (event.detail > 1) return; // second half of a double click on "Run"
            onStop();
          }}
        >
          <span className="button-labels">
            <span data-hidden={running || undefined}>Run</span>
            <span data-hidden={!running || undefined}>Stop</span>
          </span>
        </button>
      </div>
      <OutputText state={state} />
      <Measured result={state.result} />
      <div className="playground-foot">
        <p className="muted small">{COST_NOTE}</p>
        <CopyButton text={state.text} disabled={running || state.text === ""} />
      </div>
    </section>
  );
}

function OutputText({ state }: { state: StreamState }) {
  const boxRef = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const lastTop = useRef(0);

  useLayoutEffect(() => {
    const box = boxRef.current;
    if (!box || !following.current) return;
    const end = box.scrollHeight - box.clientHeight;
    // The scroll event comes a frame late: without this check, new text would pull a reader who just moved up back down.
    if (box.scrollTop < Math.min(lastTop.current, end) - 1) following.current = false;
    else box.scrollTop = end;
    lastTop.current = box.scrollTop;
  }, [state]);

  return (
    // Focusable, so the arrow keys can scroll it.
    <div
      ref={boxRef}
      className="playground-output"
      role="region"
      aria-label="Model output"
      aria-busy={isRunning(state)}
      tabIndex={0}
      onScroll={(event) => {
        const box = event.currentTarget;
        const left = box.scrollHeight - box.clientHeight - box.scrollTop;
        // Any move up means "let me read"; coming back near the end follows again.
        if (left <= 1) following.current = true;
        else if (box.scrollTop < lastTop.current) following.current = false;
        else if (left <= FOLLOW_PX) following.current = true;
        lastTop.current = box.scrollTop;
      }}
    >
      {state.phase === "idle" && (
        <p className="muted">
          The answer appears here as the model writes it.
          <span className="shortcut-hint">
            {" "}
            You can also run it with <kbd>Ctrl</kbd> + <kbd>Enter</kbd> from any field.
          </span>
        </p>
      )}
      {state.phase === "completed" && state.text.trim() === "" && (
        <p className="muted">The model answered with no text.</p>
      )}
      {state.text && (
        <p className="playground-text" dir="auto">
          {state.text}
          {state.phase === "streaming" && <span className="playground-caret" aria-hidden="true" />}
        </p>
      )}
      {state.ending && <EndingNote ending={state.ending} partial={state.text !== ""} />}
    </div>
  );
}

/** Sits right where the text ends, because that is the question it answers: why does it stop here? */
function EndingNote({ ending, partial }: { ending: Ending; partial: boolean }) {
  switch (ending.kind) {
    case "stopped":
      return (
        <p className="playground-ending">
          <strong>You stopped it here.</strong> Token counts and cost come with a finished answer, so there are none.
        </p>
      );
    case "limit":
      return (
        <p className="playground-ending">
          <strong>Cut at the limit of {formatCount(ending.maxTokens)} tokens.</strong> Raise “Max tokens” to get the
          rest.
        </p>
      );
    case "cut":
      return (
        <p className="playground-ending playground-ending-error" role="alert">
          <strong>The connection closed before the answer was finished.</strong> The text above is incomplete.
        </p>
      );
    case "session":
      return (
        <p className="playground-ending playground-ending-error" role="alert">
          <strong>Your session ended.</strong>{" "}
          <a href="/login" target="_blank" rel="noreferrer">
            Sign in in a new tab
          </a>
          , then run it again. What you typed stays here.
        </p>
      );
    case "error":
      return (
        <p className="playground-ending playground-ending-error" role="alert">
          <strong>
            {partial ? "The model failed here, so the answer is incomplete." : "The model did not answer."}
          </strong>{" "}
          <span dir="auto">{ending.detail}</span>
          {ending.retryable && (
            <>
              <br />
              This is often temporary: wait a moment, then run it again.
            </>
          )}
        </p>
      );
  }
}

/** The places are there from the start, so the numbers do not push anything when they arrive. */
export function Measured({ result }: { result: PlaygroundResult | null }) {
  const speed = result && tokensPerSecond(result);
  const rows: [string, string | null][] = [
    ["Input", result && `${formatCount(result.input_tokens)} tokens`],
    ["Output", result && `${formatCount(result.output_tokens)} tokens`],
    ["Estimated cost", result && formatCost(result.cost_usd)],
    ["First token", result && result.ttft_ms !== null ? formatMs(result.ttft_ms) : null],
    ["Total time", result && formatMs(result.total_ms)],
    ["Speed", speed ? `${formatCount(Math.round(speed))} tokens/s` : null],
  ];
  const model = result && `${result.model} (${result.provider})`;
  return (
    <dl className="playground-measured">
      <div className="playground-model">
        <dt>Model</dt>
        <dd className="truncate" title={model ?? undefined}>
          {model ?? <NoValue />}
        </dd>
      </div>
      {rows.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value ?? <NoValue />}</dd>
        </div>
      ))}
    </dl>
  );
}

function NoValue() {
  return (
    <span className="muted">
      <span aria-hidden="true">–</span>
      <span className="visually-hidden">Not measured</span>
    </span>
  );
}

/** Mounted once per run, so it always starts at 0. */
function Elapsed() {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 250);
    return () => clearInterval(timer);
  }, []);
  return (
    <span className="playground-elapsed muted small" aria-hidden="true">
      {seconds} s
    </span>
  );
}

function CopyButton({ text, disabled }: { text: string; disabled: boolean }) {
  const [answer, setAnswer] = useState<"Copied" | "Can’t copy" | null>(null);
  useEffect(() => {
    if (!answer) return;
    const timer = setTimeout(() => setAnswer(null), 2000);
    return () => clearTimeout(timer);
  }, [answer]);

  return (
    <button
      type="button"
      className="button button-outline"
      disabled={disabled}
      onClick={() => {
        // Missing on plain http, where browsers don't offer it.
        const copied = navigator.clipboard?.writeText(text) ?? Promise.reject(new Error("no clipboard"));
        copied.then(
          () => setAnswer("Copied"),
          () => setAnswer("Can’t copy"),
        );
      }}
    >
      <span className="button-labels" aria-live="polite">
        <span data-hidden={answer !== null || undefined}>Copy text</span>
        <span data-hidden={answer === null || undefined}>{answer ?? "Copied"}</span>
      </span>
    </button>
  );
}
