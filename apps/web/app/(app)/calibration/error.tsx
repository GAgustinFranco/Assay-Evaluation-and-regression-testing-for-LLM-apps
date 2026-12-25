"use client";
// Next.js error boundary for this section. `retry` asks the server for the data again; `reset` would only redraw the same error.
import { SectionError } from "../section-error.tsx";

export default function CalibrationError({ error, retry }: { error: Error & { digest?: string }; retry: () => void }) {
  return <SectionError what="Calibration" digest={error.digest} retry={retry} />;
}
