// Next.js shows loading.tsx instantly (via a React Suspense boundary) while the server page fetches.
// The skeleton keeps the real page's header text and row sizes, so nothing jumps when the data arrives.
import { PageHeader } from "../../../_components/page-header.tsx";
import { RUNS_DESCRIPTION } from "../copy.ts";
import { RunsTableSkeleton } from "../runs-table.tsx";

export default function RunsLoading() {
  return (
    <div aria-busy="true">
      <PageHeader
        title="Runs"
        description={RUNS_DESCRIPTION}
        actions={
          <a href="#new-run" className="button">
            New run
          </a>
        }
      >
        <span className="muted">Loading runs…</span>
      </PageHeader>
      <RunsTableSkeleton rows={8} />
    </div>
  );
}
