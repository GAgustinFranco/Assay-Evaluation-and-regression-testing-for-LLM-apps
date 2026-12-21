"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { NAV_GROUPS, isActiveLink } from "@/lib/nav.ts";

export function NavLinks() {
  const pathname = usePathname(); // client-only hook, hence "use client"
  return (
    <nav aria-label="Main" className="nav">
      {NAV_GROUPS.map((group) => {
        const headingId = `nav-${group.label.toLowerCase().replace(/\s+/g, "-")}`;
        return (
          // aria-labelledby names each list after its visible group heading for screen readers.
          <div key={group.label} className="nav-group">
            <p id={headingId} className="nav-group-label">
              {group.label}
            </p>
            <ul aria-labelledby={headingId}>
              {group.items.map((item) => {
                const active = isActiveLink(pathname, item.href);
                return (
                  <li key={item.href}>
                    <Link href={item.href} aria-current={active ? "page" : undefined}>
                      {item.label}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        );
      })}
    </nav>
  );
}
