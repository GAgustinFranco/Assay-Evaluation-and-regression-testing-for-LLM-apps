import type { ReactNode } from "react";

interface EmptyStateProps {
  title: ReactNode;
  /** What to do next, in one or two sentences. */
  children?: ReactNode;
  /** Optional call to action (a link or button). */
  action?: ReactNode;
}

/** A quiet placeholder for lists and panels with nothing to show yet; always says what to do next. */
export function EmptyState({ title, children, action }: EmptyStateProps) {
  return (
    <div className="empty-state">
      <p className="empty-state-title">{title}</p>
      {children && <p className="empty-state-text">{children}</p>}
      {action && <div className="empty-state-action">{action}</div>}
    </div>
  );
}
