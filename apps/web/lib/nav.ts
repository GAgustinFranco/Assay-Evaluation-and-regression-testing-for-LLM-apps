export interface NavItem {
  href: string;
  label: string;
}

export const NAV_ITEMS: readonly NavItem[] = [
  { href: "/", label: "Overview" },
  { href: "/datasets", label: "Datasets" },
  { href: "/prompts", label: "Prompts" },
  { href: "/runs", label: "Runs" },
  { href: "/compare", label: "Compare" },
  { href: "/review", label: "Review" },
  { href: "/calibration", label: "Calibration" },
  { href: "/playground", label: "Playground" },
  { href: "/case-study", label: "Case study" },
];

/** "/" matches only itself; other items also match their sub-pages (/runs/123). */
export function isActiveLink(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}
