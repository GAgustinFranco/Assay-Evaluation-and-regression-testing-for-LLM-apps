// In its own route group, so this loading screen covers the list only and not the detail pages under the same URL.
import { PageHeader } from "../../../_components/page-header.tsx";
import { TableSkeleton } from "../../table-skeleton.tsx";
import { DATASETS_DESCRIPTION } from "./copy.ts";

export default function DatasetsLoading() {
  return (
    <div aria-busy="true">
      <PageHeader
        title="Datasets"
        description={DATASETS_DESCRIPTION}
        actions={
          <a href="#new-dataset" className="button">
            New dataset
          </a>
        }
      >
        <span className="muted">Loading datasets…</span>
      </PageHeader>
      <TableSkeleton rows={3} kind="list" />
    </div>
  );
}
