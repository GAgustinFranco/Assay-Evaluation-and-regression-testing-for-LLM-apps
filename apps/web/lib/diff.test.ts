import assert from "node:assert/strict";
import { test } from "node:test";

import { parseUnifiedDiff } from "./diff.ts";

test("classifies headers, hunks, additions, removals and context", () => {
  const diff = "--- v1\n+++ v2\n@@ -1,2 +1,2 @@\n Hello {{name}}\n-Be brief.\n+Be concise.\n";
  assert.deepEqual(
    parseUnifiedDiff(diff).map((line) => line.kind),
    ["file", "file", "hunk", "context", "removed", "added"],
  );
});

test("a removed line starting with '--' after a hunk is not a header", () => {
  const diff = "--- v1\n+++ v2\n@@ -1 +1 @@\n--- separator\n+=== separator\n";
  const kinds = parseUnifiedDiff(diff).map((line) => line.kind);
  assert.deepEqual(kinds, ["file", "file", "hunk", "removed", "added"]);
});

test("identical versions give an empty diff", () => {
  assert.deepEqual(parseUnifiedDiff(""), []);
});
