"use client";
// Live progress by polling: while a run is active, re-render the server page every few seconds.
// router.refresh() re-runs the server component (fresh API data) without losing client state.

import { useRouter } from "next/navigation";
import { useEffect } from "react";

export function AutoRefresh({ active, intervalMs = 2000 }: { active: boolean; intervalMs?: number }) {
  const router = useRouter();
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => router.refresh(), intervalMs);
    return () => clearInterval(timer); // stop when the run finishes or the page unmounts
  }, [active, intervalMs, router]);
  return active ? (
    <span className="live-indicator" aria-live="polite">
      <span className="live-dot" aria-hidden="true" />
      Updating live
    </span>
  ) : null;
}
