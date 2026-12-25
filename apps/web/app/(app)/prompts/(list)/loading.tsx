// In its own route group, so this loading screen covers the list only and not the detail pages under the same URL.
import { PageHeader } from "../../../_components/page-header.tsx";
import { TableSkeleton } from "../../table-skeleton.tsx";
import { PROMPTS_DESCRIPTION } from "./copy.ts";

export default function PromptsLoading() {
  return (
    <div aria-busy="true">
      <PageHeader
        title="Prompts"
        description={PROMPTS_DESCRIPTION}
        actions={
          <a href="#new-prompt" className="button">
            New prompt
          </a>
        }
      >
        <span className="muted">Loading prompts…</span>
      </PageHeader>
      <TableSkeleton rows={3} kind="list" />
    </div>
  );
}
