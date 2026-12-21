"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";

interface ShellFrameProps {
  /** Sidebar contents (brand + nav), rendered on the server and passed in as a prop. */
  sidebar: ReactNode;
  /** Right side of the top bar (project switcher, user menu). */
  topbar: ReactNode;
  children: ReactNode;
}

/**
 * Client part of the app shell: owns the "mobile nav open" state. On wide screens the sidebar is
 * always visible and the toggle is hidden by CSS; on narrow screens the sidebar becomes a drawer.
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

  useEffect(() => {
    if (!open) return;
    // Move focus into the drawer, and let Escape close it and return focus to the toggle.
    document.querySelector<HTMLElement>("#app-sidebar a")?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        toggleRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open]);

  return (
    <div className="shell" data-nav-open={open ? "" : undefined}>
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      <aside className="sidebar" id="app-sidebar">
        {sidebar}
      </aside>
      <div className="nav-backdrop" aria-hidden="true" onClick={() => setOpen(false)} />
      <div className="content">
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
