"use client";
// Next.js error boundary for this section. `retry` asks the server for the data again; `reset` would only redraw the same error.
import { SectionError } from "../section-error.tsx";

export default function PlaygroundError({ error, retry }: { error: Error & { digest?: string }; retry: () => void }) {
  return <SectionError what="The playground" digest={error.digest} retry={retry} />;
}
