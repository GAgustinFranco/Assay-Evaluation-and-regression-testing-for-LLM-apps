import Link from "next/link";

import { PageHeader } from "../../../_components/page-header.tsx";

export default function RunNotFound() {
  return (
    <>
      <PageHeader
        title="Run not found"
        description="It does not exist, or it belongs to another project. Check the project selected in the menu."
      />
      <Link href="/runs" className="button button-outline">
        See all runs
      </Link>
    </>
  );
}
