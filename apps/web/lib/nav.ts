/** Names of the drawings in app/(app)/nav-icon.tsx. */
export type NavIconName =
  | "overview"
  | "runs"
  | "compare"
  | "playground"
  | "datasets"
  | "prompts"
  | "review"
  | "calibration"
  | "case-study";

export interface NavItem {
  href: string;
  label: string;
  icon: NavIconName;
  /** The page has no sidebar (it is public), so the link says that it leaves the app shell. */
  leavesShell?: boolean;
}

export interface NavGroup {
  /** Unique name of the group; shown as its heading unless `hideLabel` is set. */
  label: string;
  /** A group of one item needs no heading above it. */
  hideLabel?: boolean;
  items: readonly NavItem[];
}

/** Sidebar sections, in display order. Labels are sentence case (see DESIGN.md). */
export const NAV_GROUPS: readonly NavGroup[] = [
  {
    label: "Start",
    hideLabel: true,
    items: [{ href: "/", label: "Overview", icon: "overview" }],
  },
  {
    label: "Evaluate",
    items: [
      { href: "/runs", label: "Runs", icon: "runs" },
      { href: "/compare", label: "Compare", icon: "compare" },
      { href: "/playground", label: "Playground", icon: "playground" },
    ],
  },
  {
    label: "Assets",
    items: [
      { href: "/datasets", label: "Datasets", icon: "datasets" },
      { href: "/prompts", label: "Prompts", icon: "prompts" },
    ],
  },
  {
    label: "Human review",
    items: [
      { href: "/review", label: "Review", icon: "review" },
      { href: "/calibration", label: "Calibration", icon: "calibration" },
    ],
  },
  {
    label: "Share",
    hideLabel: true,
    items: [{ href: "/case-study", label: "Case study", icon: "case-study", leavesShell: true }],
  },
];

/** Flat list of every nav item (flatMap = map each group to its items, then join the arrays). */
export const NAV_ITEMS: readonly NavItem[] = NAV_GROUPS.flatMap((group) => group.items);

/** "/" matches only itself; other items also match their sub-pages (/runs/123). */
export function isActiveLink(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

/** The section a page belongs to: "/runs/123" is in "/runs". Used when the project changes under a detail page. */
export function sectionPath(pathname: string): string {
  return `/${pathname.split("/")[1] ?? ""}`;
}
