import type { ReactNode } from "react";

interface PageHeaderProps {
  title: ReactNode;
  /** One line that says what the page is for. */
  description?: ReactNode;
  /** Buttons or links for the page's main actions, right-aligned (wrap below the title on mobile). */
  actions?: ReactNode;
  /** Extra metadata under the description, e.g. status badges on a detail page. */
  children?: ReactNode;
}

/** The header every app page starts with: one h1, an optional description, actions on the right. */
export function PageHeader({ title, description, actions, children }: PageHeaderProps) {
  return (
    <header className="page-header">
      <div className="page-header-text">
        <h1>{title}</h1>
        {description && <p className="page-header-description">{description}</p>}
        {children && <div className="page-header-meta">{children}</div>}
      </div>
      {actions && <div className="page-header-actions">{actions}</div>}
    </header>
  );
}
