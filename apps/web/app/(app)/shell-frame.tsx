"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";

interface ShellFrameProps {
  /** Sidebar contents (brand, project, nav, account), rendered on the server and passed in as a prop. */
  sidebar: ReactNode;
  /** What the narrow-screen top bar shows next to the menu button. Wide screens have no top bar. */
  topbar: ReactNode;
  children: ReactNode;
}

/**
 * Client part of the app shell: owns the "mobile nav open" state. On wide screens the sidebar is
 * always visible and the top bar is hidden by CSS; on narrow screens the sidebar becomes a drawer.
 */
export function ShellFrame({ sidebar, topbar, children }: ShellFrameProps) {
  const [open, setOpen] = useState(false);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const pathname = usePathname();

  // Close the drawer after navigating. Adjusting state during render when an input changes is the
  // React-recommended alternative to an effect for this.
  const [lastPathname, setLastPathname] = useState(pathname);
  if (pathname !== lastPathname) {
    setLastPathname(pathname);
    setOpen(false);
  }

  const close = () => {
    setOpen(false);
    // Next frame: the toggle can't take focus until React has removed `inert` from the content.
    requestAnimationFrame(() => toggleRef.current?.focus());
  };

  useEffect(() => {
    if (!open) return;
    // Move focus into the drawer, and let Escape close it and return focus to the toggle.
    document.querySelector<HTMLElement>("#app-sidebar a")?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") close();
    };
    // Widening past the drawer breakpoint must not leave the page inert behind a drawer that is gone.
    const wide = window.matchMedia("(min-width: 1024px)");
    const onWide = () => wide.matches && setOpen(false);
    window.addEventListener("keydown", onKeyDown);
    wide.addEventListener("change", onWide);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      wide.removeEventListener("change", onWide);
    };
  }, [open]);

  return (
    <div className="shell" data-nav-open={open ? "" : undefined}>
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      {/* Following any link closes the drawer, including the link to the page already open. */}
      <aside
        className="sidebar"
        id="app-sidebar"
        onClick={(event) => {
          if ((event.target as Element).closest("a")) setOpen(false);
        }}
      >
        {sidebar}
        <button type="button" className="nav-toggle nav-close" onClick={close}>
          <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true" focusable="false">
            <path d="m4.5 4.5 9 9M13.5 4.5l-9 9" />
          </svg>
          <span className="visually-hidden">Close navigation</span>
        </button>
      </aside>
      <div className="nav-backdrop" aria-hidden="true" onClick={close} />
      {/* inert: while the drawer is open, Tab and screen readers stay inside it. */}
      <div className="content" inert={open}>
        <header className="topbar">
          <button
            ref={toggleRef}
            type="button"
            className="nav-toggle"
            aria-expanded={open}
            aria-controls="app-sidebar"
            onClick={() => setOpen((value) => !value)}
          >
            <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true" focusable="false">
              <path d="M3 5h12M3 9h12M3 13h12" />
            </svg>
            <span className="visually-hidden">Navigation</span>
          </button>
          {topbar}
        </header>
        {/* tabIndex={-1} lets the skip link move focus here without adding a tab stop. */}
        <main id="main" tabIndex={-1}>
          {children}
        </main>
      </div>
    </div>
  );
}
