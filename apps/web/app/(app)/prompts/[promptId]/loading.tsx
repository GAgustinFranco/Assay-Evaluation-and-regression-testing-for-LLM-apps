import Link from "next/link";

import { PageHeader } from "../../../_components/page-header.tsx";
import { TableSkeleton } from "../../table-skeleton.tsx";

export default function PromptLoading() {
  return (
    <div aria-busy="true">
      <nav aria-label="Breadcrumb" className="breadcrumb">
        <Link href="/prompts">Prompts</Link>
        <span aria-hidden="true">/</span>
        <span className="skeleton" style={{ width: "72px" }} />
      </nav>
      <PageHeader
        title="Loading prompt…"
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
          <h2>Template</h2>
        </div>
        <div className="code-block template-skeleton" />
      </section>
    </div>
  );
}
