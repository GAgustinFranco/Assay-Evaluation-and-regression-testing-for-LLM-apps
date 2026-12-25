// Status badge and progress shared by the overview, the runs list and the run page.
import { formatCount } from "@/lib/format.ts";
import { isTerminal, progressSegments, runProgress, type Run } from "@/lib/runs.ts";

/** Sentence-case label for a run or result status ("checks_failed" → "Checks failed"). */
function statusLabel(status: string): string {
  const text = status.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** One shape per outcome, so a column of statuses can be scanned without relying on colour. */
const STATUS_ICONS: Record<string, string> = {
  completed: "M2.5 6.5 5 9l4.5-5.5",
  pass: "M2.5 6.5 5 9l4.5-5.5",
  failed: "m3 3 6 6M9 3 3 9",
  fail: "m3 3 6 6M9 3 3 9",
  running: "M10.5 6A4.5 4.5 0 1 1 6 1.5", // three quarters of a ring; CSS spins it
  queued: "M6 1.5a4.5 4.5 0 1 0 0 9 4.5 4.5 0 0 0 0-9M6 3.8V6l1.5 1",
  cancelled: "M3 6h6",
};

export function StatusBadge({ status }: { status: string }) {
  const icon = STATUS_ICONS[status];
  return (
    <span className={`badge badge-status badge-${status}`}>
      {icon && (
        <svg className="badge-icon" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" focusable="false">
          <path d={icon} />
        </svg>
      )}
      {statusLabel(status)}
    </span>
  );
}

/**
 * Stored results out of the expected ones. The bar only shows while it says something: when a run is
 * still going, stopped early or had failures. A clean, finished run is just its count.
 */
export function RunProgress({ run }: { run: Run }) {
  const progress = runProgress(run);
  const segments = progressSegments(progress);
  const clean = isTerminal(run.status) && progress.failed === 0 && progress.stored >= progress.expected;
  return (
    <div className="progress">
      <span className="progress-label">
        {formatCount(progress.stored)}
        <span className="muted"> of {formatCount(progress.expected)}</span>
      </span>
      {!clean && (
        // A div-based meter instead of <progress>: native bars can't show the failed share and look
        // different in every browser. role="progressbar" + aria-value* keep it accessible.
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
      )}
      {progress.failed > 0 && <span className="text-error progress-label">{formatCount(progress.failed)} failed</span>}
    </div>
  );
}
