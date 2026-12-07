// Classifies the lines of a unified diff (as returned by the API) so the UI can colour them.

export type DiffLineKind = "file" | "hunk" | "added" | "removed" | "context";

export interface DiffLine {
  kind: DiffLineKind;
  text: string;
}

export function parseUnifiedDiff(diff: string): DiffLine[] {
  if (diff === "") return [];
  // A trailing newline would otherwise produce an empty last "context" line.
  const lines = diff.replace(/\n$/, "").split("\n");
  let seenHunk = false;
  return lines.map((text): DiffLine => {
    if (text.startsWith("@@")) {
      seenHunk = true;
      return { kind: "hunk", text };
    }
    // "--- v1" / "+++ v2" headers only come before the first hunk; after it, a removed template
    // line that itself starts with "--" must still count as removed.
    if (!seenHunk && (text.startsWith("+++") || text.startsWith("---"))) {
      return { kind: "file", text };
    }
    if (text.startsWith("+")) return { kind: "added", text };
    if (text.startsWith("-")) return { kind: "removed", text };
    return { kind: "context", text };
  });
}
