"use client";

import Link, { useLinkStatus } from "next/link";
import { usePathname } from "next/navigation";

import { NAV_GROUPS, isActiveLink } from "@/lib/nav.ts";

import { NavIcon } from "./nav-icon.tsx";

export function NavLinks() {
  const pathname = usePathname(); // client-only hook, hence "use client"
  return (
    <nav aria-label="Main" className="nav">
      {NAV_GROUPS.map((group) => {
        const headingId = `nav-${group.label.toLowerCase().replace(/\s+/g, "-")}`;
        return (
          // aria-labelledby names each list after its visible group heading for screen readers.
          <div key={group.label} className="nav-group">
            {!group.hideLabel && (
              <p id={headingId} className="nav-group-label">
                {group.label}
              </p>
            )}
            <ul aria-labelledby={group.hideLabel ? undefined : headingId}>
              {group.items.map((item) => (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    className="nav-link"
                    aria-current={isActiveLink(pathname, item.href) ? "page" : undefined}
                  >
                    <NavIcon name={item.icon} />
                    {item.label}
                    {item.leavesShell && <LeavesShellHint />}
                    <PendingHint />
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </nav>
  );
}

function LeavesShellHint() {
  return (
    <>
      <span className="visually-hidden"> (public page)</span>
      <svg className="icon nav-link-hint" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" focusable="false">
        <path d="M4 3h5v5M9 3 3 9" />
      </svg>
    </>
  );
}

/** These pages wait for the API before they show, so the clicked link says that it heard the click. */
function PendingHint() {
  const { pending } = useLinkStatus(); // only works inside a <Link>
  return <span className="nav-pending" data-pending={pending || undefined} aria-hidden="true" />;
}
