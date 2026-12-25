// The form keeps its place while the runs load. What comes below it depends on the URL, so nothing is promised there.
import { PageHeader } from "../../_components/page-header.tsx";
import { PickerSkeleton } from "../run-select.tsx";
import { COMPARE_DESCRIPTION } from "./copy.ts";

export default function CompareLoading() {
  return (
    <div aria-busy="true">
      <PageHeader title="Compare" description={COMPARE_DESCRIPTION} />
      <span className="visually-hidden">Loading runs…</span>
      <PickerSkeleton fields={["Baseline", "Candidate"]} />
    </div>
  );
}
