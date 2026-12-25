import type { NavIconName } from "@/lib/nav.ts";

/** 16px line drawings, one per section. Each one shows what the page does, not a stock dashboard symbol. */
const PATHS: Record<NavIconName, string> = {
  overview: "M2.5 5v6M13.5 5v6M2.5 8h11M9 6.5v3", // an interval with its mean, like the measurements
  runs: "M5 3.25v9.5L12.5 8z",
  compare: "M2.5 3h4v10h-4zM9.5 3h4v10h-4z",
  playground: "M3 4.5 6.5 8 3 11.5M8.5 11.5H13",
  datasets: "M2.5 3h11v10h-11zM2.5 6.5h11M6.25 6.5V13",
  prompts: "M3 4h10M3 8h10M3 12h5.5",
  review: "M2.5 2.5h11v11h-11zM5.25 8.25 7.25 10.25 10.75 6",
  calibration: "M11.5 8a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0M8 1.75v2.75M8 11.5v2.75M1.75 8H4.5M11.5 8h2.75",
  "case-study": "M8 4.5C6.5 3.4 4.5 3 2 3v9c2.5 0 4.5.4 6 1.5 1.5-1.1 3.5-1.5 6-1.5V3c-2.5 0-4.5.4-6 1.5zM8 4.5v9",
};

export function NavIcon({ name }: { name: NavIconName }) {
  return (
    <svg className="icon" width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      <path d={PATHS[name]} />
    </svg>
  );
}
