// Next.js shows loading.tsx instantly (via a React Suspense boundary) while the server page fetches.
// The skeleton mirrors the real layout so nothing jumps when the data arrives.
import { PageHeader } from "../../_components/page-header.tsx";

export default function RunsLoading() {
  return (
    <div aria-busy="true">
      <PageHeader title="Runs" description="Loading runs…" />
      <div className="skeleton-table" aria-hidden="true">
        {Array.from({ length: 6 }, (_, index) => (
          <div key={index} className="skeleton-row">
            <span className="skeleton" style={{ width: "12%" }} />
            <span className="skeleton" style={{ width: "10%" }} />
            <span className="skeleton" style={{ width: "22%" }} />
            <span className="skeleton" style={{ width: "26%" }} />
            <span className="skeleton" style={{ width: "14%" }} />
          </div>
        ))}
      </div>
    </div>
  );
}
