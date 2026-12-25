import Link from "next/link";

import { PageHeader } from "../../../_components/page-header.tsx";

export default function DatasetNotFound() {
  return (
    <>
      <PageHeader
        title="Dataset not found"
        description="It was archived, or it belongs to another project. Check the project selected in the menu."
      />
      <Link href="/datasets" className="button button-outline">
        See all datasets
      </Link>
    </>
  );
}
