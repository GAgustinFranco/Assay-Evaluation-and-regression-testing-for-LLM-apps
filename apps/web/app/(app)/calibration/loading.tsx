// Same blocks at the same heights as the page with one rubric version selected.
import { PageHeader } from "../../_components/page-header.tsx";
import { CALIBRATION_DESCRIPTION } from "./copy.ts";

export default function CalibrationLoading() {
  return (
    <div aria-busy="true">
      <PageHeader title="Calibration" description={CALIBRATION_DESCRIPTION} />
      <span className="visually-hidden">Loading calibration…</span>
      <div className="section" aria-hidden="true">
        <span className="skeleton skeleton-verdict" />
        <div className="matrices">
          <span className="skeleton skeleton-matrix" />
          <span className="skeleton skeleton-matrix" />
        </div>
      </div>
    </div>
  );
}
