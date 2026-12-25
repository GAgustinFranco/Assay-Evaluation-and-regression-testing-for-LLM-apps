"use client";
// Marks a link or form whose page is still loading, for navigations that keep the current page on screen
// (filters, pages of cases). Without it a slow answer looks like a click that did nothing. CSS does the dimming.
import { useLinkStatus } from "next/link";
import { useFormStatus } from "react-dom";

/** Place inside a <Link>. */
export function LinkPending() {
  return <span hidden data-pending={useLinkStatus().pending} />;
}

/** Place inside a <Form>. */
export function FormPending() {
  return <span hidden data-pending={useFormStatus().pending} />;
}
