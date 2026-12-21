export interface NavItem {
  href: string;
  label: string;
}

export interface NavGroup {
  label: string;
  items: readonly NavItem[];
}

/** Sidebar sections, in display order. Labels are sentence case (see DESIGN.md). */
export const NAV_GROUPS: readonly NavGroup[] = [
  {
    label: "Evaluate",
    items: [
      { href: "/", label: "Overview" },
      { href: "/runs", label: "Runs" },
      { href: "/compare", label: "Compare" },
      { href: "/playground", label: "Playground" },
    ],
  },
  {
    label: "Assets",
    items: [
      { href: "/datasets", label: "Datasets" },
      { href: "/prompts", label: "Prompts" },
    ],
  },
  {
    label: "Human review",
    items: [
      { href: "/review", label: "Review" },
      { href: "/calibration", label: "Calibration" },
    ],
  },
  {
    label: "Share",
    items: [{ href: "/case-study", label: "Case study" }],
  },
];

/** Flat list of every nav item (flatMap = map each group to its items, then join the arrays). */
export const NAV_ITEMS: readonly NavItem[] = NAV_GROUPS.flatMap((group) => group.items);

/** "/" matches only itself; other items also match their sub-pages (/runs/123). */
export function isActiveLink(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}
