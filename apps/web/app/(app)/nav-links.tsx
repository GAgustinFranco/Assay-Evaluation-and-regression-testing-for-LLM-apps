"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { NAV_ITEMS, isActiveLink } from "@/lib/nav.ts";

export function NavLinks() {
  const pathname = usePathname(); // client-only hook, hence "use client"
  return (
    <nav aria-label="Main">
      <ul>
        {NAV_ITEMS.map((item) => {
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
    </nav>
  );
}
