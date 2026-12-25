// Previous/next links for a long list. The page lives in the URL, so it works without client code.
import Link from "next/link";

import { formatCount } from "@/lib/format.ts";
import type { Page } from "@/lib/results.ts";

import { LinkPending } from "./pending.tsx";

interface PaginationProps {
  page: Page<unknown>;
  /** Plural name of what is listed, e.g. "cases". */
  unit: string;
  href: (page: number) => string;
}

export function Pagination({ page, unit, href }: PaginationProps) {
  if (page.pages === 1) return null;
  const step = (to: number, label: string) =>
    to < 1 || to > page.pages ? (
      // Kept in place, so the other button never moves under the pointer.
      <span className="button button-outline" aria-disabled="true">
        {label}
      </span>
    ) : (
      <Link href={href(to)} className="button button-outline">
        {label}
        <LinkPending />
      </Link>
    );
  return (
    <nav className="pagination" aria-label={`Pages of ${unit}`}>
      <span className="muted small">
        {formatCount(page.from)}–{formatCount(page.to)} of {formatCount(page.total)} {unit}
      </span>
      <span className="button-row">
        {step(page.page - 1, "Previous")}
        {step(page.page + 1, "Next")}
      </span>
    </nav>
  );
}
