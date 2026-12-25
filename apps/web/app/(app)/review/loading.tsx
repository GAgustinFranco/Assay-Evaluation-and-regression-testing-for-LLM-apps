// The form keeps its place while the runs load. What comes below it depends on the URL, so nothing is promised there.
import { PageHeader } from "../../_components/page-header.tsx";
import { PickerSkeleton } from "../run-select.tsx";
import { REVIEW_DESCRIPTION } from "./copy.ts";

export default function ReviewLoading() {
  return (
    <div aria-busy="true">
      <PageHeader title="Review" description={REVIEW_DESCRIPTION} />
      <span className="visually-hidden">Loading runs…</span>
      <PickerSkeleton fields={["Run"]} numberField="Outputs" />
    </div>
  );
}
