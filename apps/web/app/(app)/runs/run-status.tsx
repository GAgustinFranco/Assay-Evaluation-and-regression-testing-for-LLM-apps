// Status badge and progress bar shared by the runs list and the run page.
import { runProgress, type Run } from "@/lib/runs.ts";

export function StatusBadge({ status }: { status: string }) {
  return <span className={`badge badge-${status}`}>{status}</span>;
}

export function RunProgress({ run }: { run: Run }) {
  const progress = runProgress(run);
  return (
    <div className="progress">
      <progress value={progress.stored} max={Math.max(progress.expected, 1)} aria-label="Run progress" />
      <span className="small muted">
        {progress.stored}/{progress.expected} ({progress.percent}%)
        {progress.failed > 0 && <span className="text-error"> · {progress.failed} failed</span>}
      </span>
    </div>
  );
}
