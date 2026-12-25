// Status badge and progress bar shared by the runs list and the run page.
import { progressSegments, runProgress, type Run } from "@/lib/runs.ts";

/** Sentence-case label for a run or result status ("checks_failed" → "Checks failed"). */
function statusLabel(status: string): string {
  const text = status.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function StatusBadge({ status }: { status: string }) {
  // The dot is decoration (aria-hidden): the label alone carries the meaning, never the colour.
  return (
    <span className={`badge badge-status badge-${status}`}>
      <span className="badge-dot" aria-hidden="true" />
      {statusLabel(status)}
    </span>
  );
}

export function RunProgress({ run, compact = false }: { run: Run; compact?: boolean }) {
  const progress = runProgress(run);
  const segments = progressSegments(progress);
  return (
    <div className={compact ? "progress progress-compact" : "progress"}>
      {/* A div-based meter instead of <progress>: native bars can't show the failed share and look
          different in every browser. role="progressbar" + aria-value* keep it accessible. */}
      <div
        className="progress-track"
        role="progressbar"
        aria-label="Run progress"
        aria-valuemin={0}
        aria-valuemax={progress.expected}
        aria-valuenow={progress.stored}
        aria-valuetext={`${progress.stored} of ${progress.expected} results, ${progress.failed} failed`}
      >
        <span className="progress-fill" style={{ width: `${segments.ok}%` }} />
        {segments.failed > 0 && <span className="progress-fill-failed" style={{ width: `${segments.failed}%` }} />}
      </div>
      <span className="progress-label">
        <span>
          {progress.stored}/{progress.expected}
        </span>
        <span className="muted">{progress.percent}%</span>
        {progress.failed > 0 && <span className="text-error">{progress.failed} failed</span>}
      </span>
    </div>
  );
}
