import Link from "next/link";

import { PageHeader } from "../../../_components/page-header.tsx";

export default function PromptNotFound() {
  return (
    <>
      <PageHeader
        title="Prompt not found"
        description="It was archived, or it belongs to another project. Check the project selected in the menu."
      />
      <Link href="/prompts" className="button button-outline">
        See all prompts
      </Link>
    </>
  );
}
