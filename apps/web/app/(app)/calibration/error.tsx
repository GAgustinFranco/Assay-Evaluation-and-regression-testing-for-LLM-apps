"use client";
// Next.js error boundary for this section. `reset` renders it again, which fetches the data again on the server.
import { SectionError } from "../section-error.tsx";

export default function CalibrationError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <SectionError what="Calibration" digest={error.digest} reset={reset} />;
}
