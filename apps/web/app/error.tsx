"use client";
// An error.tsx does not catch its own segment's layout. This one catches the signed-in layout, which asks the API for
// the user and their projects, so an API that is down shows a message instead of the browser's blank error page.
import { SectionError } from "./(app)/section-error.tsx";

export default function RootError({ error, retry }: { error: Error & { digest?: string }; retry: () => void }) {
  return (
    <main className="page-message">
      <SectionError what="Assay" digest={error.digest} retry={retry} />
    </main>
  );
}
