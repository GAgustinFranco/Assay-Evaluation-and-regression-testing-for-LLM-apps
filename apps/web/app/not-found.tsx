import Link from "next/link";

import { PageHeader } from "./_components/page-header.tsx";

export default function NotFound() {
  return (
    <main className="page-message">
      <PageHeader title="Page not found" description="The address may have a typo, or the page is gone." />
      <Link href="/" className="button button-outline">
        Go to the overview
      </Link>
    </main>
  );
}
