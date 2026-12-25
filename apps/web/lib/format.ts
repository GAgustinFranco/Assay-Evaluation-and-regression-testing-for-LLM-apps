// Display formatting for the runs pages: durations, big counts, measured values and chart scales.
import { formatMetricValue } from "./charts.ts";

const COUNT = new Intl.NumberFormat("en");
const MONEY = new Intl.NumberFormat("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** 1234567 → "1,234,567". */
export function formatCount(value: number): string {
  return COUNT.format(value);
}

/** Text for an API identifier: "checks_failed" → "Checks failed". */
export function humanize(name: string): string {
  const text = name.replaceAll("_", " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Time between two ISO dates as its two largest units ("4m 5s", "2h 41m"); null when either is missing. */
export function formatDuration(start: string | null, end: string | null): string | null {
  if (!start || !end) return null;
  const total = Math.max(0, Math.round((Date.parse(end) - Date.parse(start)) / 1000));
  const parts: [number, string][] = [
    [Math.floor(total / 86400), "d"],
    [Math.floor((total % 86400) / 3600), "h"],
    [Math.floor((total % 3600) / 60), "m"],
    [total % 60, "s"],
  ];
  const first = parts.findIndex(([value]) => value > 0);
  if (first === -1) return "0s";
  return parts
    .slice(first, first + 2)
    .map(([value, unit]) => `${value}${unit}`)
    .join(" ");
}

/** formatMetricValue, plus the extremes: grouped thousands, seconds from 10 s up, and costs too small to print. */
export function formatMeasure(name: string, value: number): string {
  if (name === "latency_ms") {
    if (value < 10_000) return `${COUNT.format(Math.round(value))} ms`;
    return `${COUNT.format(Number((value / 1000).toFixed(1)))} s`;
  }
  if (name === "cost_usd") {
    if (value > 0 && value < 0.00001) return "<$0.00001";
    if (value >= 1000) return `$${MONEY.format(value)}`;
  }
  return formatMetricValue(name, value);
}

/** The next 1, 2, 2.5 or 5 × 10ⁿ at or above `value`: a readable end for an axis that starts at 0. */
export function niceMax(value: number): number {
  if (!(value > 0)) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  const step = [1, 2, 2.5, 5, 10].find((candidate) => candidate * power >= value) ?? 10;
  return step * power;
}

// Intl.DateTimeFormat is the built-in date formatter: shorter and steadier than toLocaleString().
const CREATED = new Intl.DateTimeFormat("en", {
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
const CREATED_EARLIER_YEAR = new Intl.DateTimeFormat("en", { year: "numeric", month: "short", day: "numeric" });

/** The time matters for recent things, the year for old ones; showing both would not fit a table column. */
export function formatCreated(value: string): string {
  const date = new Date(value);
  return (date.getFullYear() === new Date().getFullYear() ? CREATED : CREATED_EARLIER_YEAR).format(date);
}

type RunName = { id: string; model: string; status: string; created_at: string };

/** A run in a list to choose from. */
export function runLabel(run: RunName): string {
  const status = run.status === "completed" ? "" : `, ${run.status}`;
  return `${run.model}, ${formatCreated(run.created_at)}, ${run.id.slice(0, 8)}${status}`;
}

/** A run in a list for a blind task: which model answered is left out. */
export function blindRunLabel(run: RunName): string {
  return `Run ${run.id.slice(0, 8)}, ${formatCreated(run.created_at)}`;
}

/** A signed change in a metric: "+0.12", "−340 ms". */
export function formatDifference(name: string, value: number): string {
  const text = formatMeasure(name, Math.abs(value));
  if (value === 0) return text;
  // Too small to print: closer to 0 than a limit, so "<+$0.00001" or ">−$0.00001".
  if (text.startsWith("<")) return value > 0 ? `<+${text.slice(1)}` : `>−${text.slice(1)}`;
  return `${value > 0 ? "+" : "−"}${text}`;
}
