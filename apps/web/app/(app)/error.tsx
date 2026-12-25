"use client";
// Error boundary for the overview. The other sections have their own, which names what failed.
import { SectionError } from "./section-error.tsx";

export default function OverviewError({ error, retry }: { error: Error & { digest?: string }; retry: () => void }) {
  return <SectionError what="The overview" digest={error.digest} retry={retry} />;
}
