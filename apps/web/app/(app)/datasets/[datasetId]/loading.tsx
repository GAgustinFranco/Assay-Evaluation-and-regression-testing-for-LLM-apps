import Link from "next/link";

import { PageHeader } from "../../../_components/page-header.tsx";
import { TableSkeleton } from "../../table-skeleton.tsx";

export default function DatasetLoading() {
  return (
    <div aria-busy="true">
      <nav aria-label="Breadcrumb" className="breadcrumb">
        <Link href="/datasets">Datasets</Link>
        <span aria-hidden="true">/</span>
        <span className="skeleton" style={{ width: "72px" }} />
      </nav>
      <PageHeader
        title="Loading dataset…"
        description={<span className="skeleton skeleton-line" style={{ width: "min(320px, 100%)" }} />}
        actions={<span className="skeleton skeleton-button" />}
      >
        <span className="skeleton skeleton-line" style={{ width: "220px" }} />
      </PageHeader>
      <section className="section">
        <div className="section-head">
          <h2>Versions</h2>
        </div>
        <TableSkeleton rows={1} kind="version" />
      </section>
      <section className="section">
        <div className="section-head">
          <h2>Cases</h2>
          <span className="skeleton skeleton-line" style={{ width: "220px" }} />
        </div>
        <div className="filter-bar filter-bar-skeleton" />
        <TableSkeleton rows={8} kind="case" />
      </section>
    </div>
  );
}
