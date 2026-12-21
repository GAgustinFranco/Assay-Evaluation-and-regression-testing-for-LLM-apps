"use client";

import { useEffect, useRef } from "react";

import { logout } from "../login/actions.ts";

/**
 * Account menu built on <details>/<summary>: it opens and closes without JavaScript and is keyboard
 * accessible by default. The effect only adds "close on outside click" and "close on Escape".
 */
export function UserMenu({ email }: { email: string }) {
  const ref = useRef<HTMLDetailsElement>(null);

  useEffect(() => {
    const details = ref.current;
    if (!details) return;
    const onPointerDown = (event: PointerEvent) => {
      if (details.open && !details.contains(event.target as Node)) details.open = false;
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (details.open && event.key === "Escape") {
        details.open = false;
        details.querySelector("summary")?.focus();
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, []);

  return (
    <details ref={ref} className="user-menu">
      <summary aria-label={`Account menu for ${email}`}>
        <span className="avatar" aria-hidden="true">
          {email.charAt(0).toUpperCase()}
        </span>
        <span className="user-menu-email">{email}</span>
        <svg className="chevron" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" focusable="false">
          <path d="M3 4.5 6 7.5 9 4.5" />
        </svg>
      </summary>
      <div className="menu-panel">
        <p className="menu-caption">Signed in as</p>
        <p className="menu-email" translate="no">
          {email}
        </p>
        <form action={logout} className="menu-section">
          <button type="submit" className="menu-item">
            Sign out
          </button>
        </form>
      </div>
    </details>
  );
}
