// Turns the API's unified diff into rows for the UI: line numbers, skipped lines and the words that changed.

export interface DiffPart {
  text: string;
  changed: boolean;
}

export type DiffRow =
  | { kind: "context" | "added" | "removed"; oldLine: number | null; newLine: number | null; parts: DiffPart[] }
  /** Lines the API left out because they are the same in both versions. */
  | { kind: "skipped"; count: number };

interface Line {
  kind: "context" | "added" | "removed";
  text: string;
}

const HUNK = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/;
/** Longest pair of lines compared word by word: the table grows with old words × new words. */
const MAX_WORDS = 600;

const plain = (text: string): DiffPart[] => [{ text, changed: false }];

/** Joins neighbours, and the space between two changed words, so one phrase is one mark. */
function merge(parts: DiffPart[]): DiffPart[] {
  const merged: DiffPart[] = [];
  for (const [index, { text, changed }] of parts.entries()) {
    const last = merged.at(-1);
    const between = text.trim() === "" && last?.changed && parts[index + 1]?.changed;
    if (last && (between || last.changed === changed)) last.text += text;
    else merged.push({ text, changed });
  }
  return merged;
}

/**
 * The words that differ between two versions of a line (longest common subsequence). Lines with little in common
 * come back unmarked: marking nearly everything says less than the row colour already does.
 */
export function diffWords(before: string, after: string): { before: DiffPart[]; after: DiffPart[] } {
  // Words, runs of spaces and single symbols, so "{{name}}" compares piece by piece.
  const split = (text: string) => text.match(/[\p{L}\p{N}_]+|\s+|[^\p{L}\p{N}_\s]/gu) ?? [];
  const [a, b] = [split(before), split(after)];
  const unmarked = { before: plain(before), after: plain(after) };
  if (a.length > MAX_WORDS || b.length > MAX_WORDS) return unmarked;

  // common[i][j] = length of the longest common subsequence of a[i..] and b[j..]
  const common = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      common[i]![j] = a[i] === b[j] ? common[i + 1]![j + 1]! + 1 : Math.max(common[i + 1]![j]!, common[i]![j + 1]!);
    }
  }
  const [left, right]: [DiffPart[], DiffPart[]] = [[], []];
  let shared = 0; // characters, without spaces
  let [i, j] = [0, 0];
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      shared += a[i]!.trim().length;
      left.push({ text: a[i++]!, changed: false });
      right.push({ text: b[j++]!, changed: false });
    } else if (j >= b.length || (i < a.length && common[i + 1]![j]! >= common[i]![j + 1]!)) {
      left.push({ text: a[i++]!, changed: true });
    } else {
      right.push({ text: b[j++]!, changed: true });
    }
  }
  const longest = Math.max(before.replace(/\s/g, "").length, after.replace(/\s/g, "").length);
  return shared < longest * 0.4 ? unmarked : { before: merge(left), after: merge(right) };
}

/** Removed and added lines that differ only in their line ending look the same: they become one context line. */
function dropInvisible(lines: Line[]): Line[] {
  const result: Line[] = [];
  for (let start = 0; start < lines.length; ) {
    if (lines[start]!.kind !== "removed") {
      result.push(lines[start++]!);
      continue;
    }
    let middle = start;
    while (lines[middle]?.kind === "removed") middle++;
    let end = middle;
    while (lines[end]?.kind === "added") end++;
    const [removed, added] = [lines.slice(start, middle), lines.slice(middle, end)];
    const same = removed.length === added.length && removed.every((line, index) => line.text === added[index]!.text);
    result.push(...(same ? removed.map((line): Line => ({ ...line, kind: "context" })) : [...removed, ...added]));
    start = end;
  }
  return result;
}

function toRows(lines: Line[], oldStart: number, newStart: number): DiffRow[] {
  let [oldLine, newLine] = [oldStart, newStart];
  const rows: DiffRow[] = lines.map(({ kind, text }) => ({
    kind,
    oldLine: kind === "added" ? null : oldLine++,
    newLine: kind === "removed" ? null : newLine++,
    parts: plain(text),
  }));
  // In a block of removed lines followed by added ones, the first pairs with the first, and so on.
  for (let start = 0; start < rows.length; ) {
    let middle = start;
    while (rows[middle]?.kind === "removed") middle++;
    let end = middle;
    while (rows[end]?.kind === "added") end++;
    for (let offset = 0; start + offset < middle && middle + offset < end; offset++) {
      const [before, after] = [rows[start + offset]!, rows[middle + offset]!];
      if (before.kind === "skipped" || after.kind === "skipped") continue;
      const words = diffWords(before.parts[0]!.text, after.parts[0]!.text);
      before.parts = words.before;
      after.parts = words.after;
    }
    start = Math.max(end, start + 1);
  }
  return rows;
}

/** Rows for a diff table; empty when the templates look identical. */
export function diffRows(diff: string): DiffRow[] {
  const rows: DiffRow[] = [];
  let hunk: { lines: Line[]; oldStart: number; newStart: number } | null = null;
  let nextOld = 1; // first old line not shown yet
  const flush = () => {
    if (!hunk) return;
    const lines = dropInvisible(hunk.lines);
    if (lines.some((line) => line.kind !== "context")) {
      if (hunk.oldStart > nextOld) rows.push({ kind: "skipped", count: hunk.oldStart - nextOld });
      rows.push(...toRows(lines, hunk.oldStart, hunk.newStart));
      nextOld = hunk.oldStart + lines.filter((line) => line.kind !== "added").length;
    }
    hunk = null;
  };
  for (const raw of diff.replace(/\n$/, "").split("\n")) {
    const header = HUNK.exec(raw);
    if (header) {
      flush();
      // "-0,0" means the old side is empty; "-3,0" means "after line 3".
      const start = (line: string, count: string | undefined) => Number(line) + (count === "0" ? 1 : 0);
      hunk = { lines: [], oldStart: start(header[1]!, header[2]), newStart: start(header[3]!, header[4]) };
    } else if (hunk) {
      const kind = raw.startsWith("+") ? "added" : raw.startsWith("-") ? "removed" : "context";
      hunk.lines.push({ kind, text: raw.slice(1).replace(/\r$/, "") });
    } // else: the "--- v1" and "+++ v2" header lines
  }
  flush();
  return rows;
}

/** How many lines were added and removed. */
export function diffCounts(rows: DiffRow[]): { added: number; removed: number } {
  const count = (kind: DiffRow["kind"]) => rows.filter((row) => row.kind === kind).length;
  return { added: count("added"), removed: count("removed") };
}
