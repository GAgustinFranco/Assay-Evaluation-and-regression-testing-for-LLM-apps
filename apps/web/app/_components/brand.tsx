// Folders starting with "_" are private in the App Router: never turned into routes.

/** Logo mark: a touchstone with one gold streak (see DESIGN.md). Decorative, so hidden from screen readers. */
export function BrandMark() {
  return (
    <svg className="brand-mark" width="22" height="22" viewBox="0 0 22 22" aria-hidden="true" focusable="false">
      <rect className="brand-mark-stone" x="0.5" y="0.5" width="21" height="21" rx="5" />
      <path className="brand-mark-streak" d="M6 15.5 16 6.5" />
    </svg>
  );
}

/** Mark + wordmark. The caller decides whether it is a link or plain text. */
export function BrandLockup() {
  return (
    <span className="brand-lockup">
      <BrandMark />
      <span className="brand-name" translate="no">Assay</span>
    </span>
  );
}
