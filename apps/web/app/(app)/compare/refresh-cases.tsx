"use client";
// Asks for the unrated list again. A link can't: its URL is the one already open, so the router would do nothing.
import { useRouter } from "next/navigation";
import { useTransition } from "react";

export function RefreshCases({ label, focusId }: { label: string; focusId: string }) {
  const router = useRouter();
  const [pending, start] = useTransition();
  function onClick() {
    if (pending) return;
    start(() => router.refresh());
    document.getElementById(focusId)?.focus(); // back to the top, where the new cases will appear
  }
  return (
    <button type="button" className="button button-outline" data-pending={pending || undefined} onClick={onClick}>
      {label}
    </button>
  );
}
