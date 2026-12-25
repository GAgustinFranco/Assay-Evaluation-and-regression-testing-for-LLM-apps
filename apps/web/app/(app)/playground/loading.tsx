import type { ReactNode } from "react";

import { PageHeader } from "../../_components/page-header.tsx";
import { COST_NOTE, PLAYGROUND_DESCRIPTION, VariableHint } from "./copy.tsx";
import { Measured } from "./output-panel.tsx";

/** Labels of the form as it opens; the number is how tall the control is, in lines of its textarea (0 = one row). */
const FIELDS: [string, number][] = [
  ["Prompt", 0],
  ["Template", 6],
  ["topic", 2],
  ["System prompt (optional)", 2],
];

const SETTINGS = ["Provider", "Model", "Temperature", "Max tokens"];

function SkeletonField({ label, lines = 0, children }: { label: string; lines?: number; children?: ReactNode }) {
  return (
    <div className="field playground-skeleton-field">
      <span>{label === "topic" ? <span className="mono">{label}</span> : label}</span>
      <span className="skeleton" data-lines={lines || undefined} />
      {children}
    </div>
  );
}

export default function PlaygroundLoading() {
  return (
    <div aria-busy="true">
      <PageHeader title="Playground" description={PLAYGROUND_DESCRIPTION} />
      <span className="visually-hidden">Loading the playground…</span>
      <div className="playground" aria-hidden="true">
        <div className="card form playground-form">
          {FIELDS.map(([label, lines]) => (
            <SkeletonField key={label} label={label} lines={lines}>
              {label === "Template" && <VariableHint />}
            </SkeletonField>
          ))}
          <div className="playground-settings">
            {SETTINGS.map((label) => (
              <SkeletonField key={label} label={label} />
            ))}
          </div>
        </div>
        <div className="card playground-panel">
          <div className="playground-head">
            <h2>Output</h2>
          </div>
          <div className="playground-output" />
          <Measured result={null} />
          <div className="playground-foot">
            <p className="muted small">{COST_NOTE}</p>
            <span className="skeleton skeleton-button" />
          </div>
        </div>
      </div>
    </div>
  );
}
