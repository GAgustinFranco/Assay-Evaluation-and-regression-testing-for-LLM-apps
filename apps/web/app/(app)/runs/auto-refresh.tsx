"use client";
// Live progress by polling: while a run is active, re-render the server page a few seconds after the last render.
// router.refresh() re-runs the server component (fresh API data) without losing client state.

import { useRouter } from "next/navigation";
import { useEffect, useTransition } from "react";

export function AutoRefresh({ active, intervalMs = 2000 }: { active: boolean; intervalMs?: number }) {
  const router = useRouter();
  // `pending` stays true until the refreshed page is on screen. Waiting for it keeps slow refreshes from
  // overlapping: each new one replaces the one before, so the page would never get to show any of them.
  const [pending, startTransition] = useTransition();
  useEffect(() => {
    if (!active || pending) return;
    const timer = setTimeout(() => startTransition(() => router.refresh()), intervalMs);
    return () => clearTimeout(timer); // stop when the run finishes or the page unmounts
  }, [active, pending, intervalMs, router]);
  return active ? (
    <span className="live-indicator" aria-live="polite">
      <span className="live-dot" aria-hidden="true" />
      Updating live
    </span>
  ) : null;
}
