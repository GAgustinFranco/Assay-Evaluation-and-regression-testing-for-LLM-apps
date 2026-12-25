// Skeleton for the run page: header, headline numbers, then the charts card.
import { PageHeader } from "../../../_components/page-header.tsx";

export default function RunLoading() {
  return (
    <div aria-busy="true">
      <PageHeader title="Run" description="Loading run…" />
      <div className="stat-grid" aria-hidden="true">
        {Array.from({ length: 4 }, (_, index) => (
          <div key={index} className="stat">
            <span className="skeleton" style={{ width: "50%" }} />
            <span className="skeleton skeleton-lg" style={{ width: "70%" }} />
            <span className="skeleton" style={{ width: "80%" }} />
          </div>
        ))}
      </div>
      <div className="card" aria-hidden="true">
        <span className="skeleton" style={{ width: "20%" }} />
        <div className="chart-grid">
          {Array.from({ length: 3 }, (_, index) => (
            <span key={index} className="skeleton skeleton-chart" />
          ))}
        </div>
      </div>
    </div>
  );
}
