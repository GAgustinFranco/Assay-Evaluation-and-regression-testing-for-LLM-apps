// Skeleton for the run page. Same blocks at the same heights as the real page: breadcrumb, header, run settings,
// then the metrics table (four rows, the most a plain model run produces).
import Link from "next/link";

import { PageHeader } from "../../../_components/page-header.tsx";
import { metricsCaption } from "../copy.ts";
import { MeasurementsSkeleton } from "../measurements.tsx";

export default function RunLoading() {
  return (
    <div aria-busy="true">
      <nav aria-label="Breadcrumb" className="breadcrumb">
        <Link href="/runs">Runs</Link>
        <span aria-hidden="true">/</span>
        <span className="skeleton" style={{ width: "72px" }} />
      </nav>
      <PageHeader
        title="Loading run…"
        actions={
          <>
            <span className="skeleton skeleton-button" />
            <span className="skeleton skeleton-button" />
          </>
        }
      >
        <span className="skeleton skeleton-badge" />
      </PageHeader>
      <div className="spec spec-skeleton" aria-hidden="true">
        {Array.from({ length: 8 }, (_, index) => (
          <div key={index}>
            <span className="skeleton skeleton-line" style={{ width: "60%" }} />
            <span className="skeleton skeleton-line" style={{ width: "80%" }} />
          </div>
        ))}
      </div>
      <section className="section" aria-hidden="true">
        <div className="section-head">
          <h2>Metrics</h2>
          <p className="muted small">{metricsCaption(0.95)}</p>
        </div>
        <MeasurementsSkeleton />
      </section>
    </div>
  );
}
