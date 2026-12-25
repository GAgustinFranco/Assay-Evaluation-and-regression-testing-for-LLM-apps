import assert from "node:assert/strict";
import { test } from "node:test";

import { diffCounts, diffRows, diffWords, type DiffRow } from "./diff.ts";

const HEAD = "--- v1\n+++ v2\n";
const changed = (parts: { text: string; changed: boolean }[]) => parts.filter((part) => part.changed).map((part) => part.text);
const numbers = (rows: DiffRow[]) =>
  rows.map((row) => (row.kind === "skipped" ? ["skipped", row.count] : [row.kind, row.oldLine, row.newLine]));

test("numbers each side and counts the lines left out", () => {
  const rows = diffRows(`${HEAD}@@ -4,2 +4,3 @@\n Hello {{name}}\n-Be brief.\n+Be concise.\n+Thanks.\n@@ -20 +21 @@\n-a\n+b\n`);
  assert.deepEqual(numbers(rows), [
    ["skipped", 3],
    ["context", 4, 4],
    ["removed", 5, null],
    ["added", null, 5],
    ["added", null, 6],
    ["skipped", 14],
    ["removed", 20, null],
    ["added", null, 21],
  ]);
  assert.deepEqual(diffCounts(rows), { added: 3, removed: 2 });
});

test("a removed line starting with '--' after a hunk is not a header", () => {
  const rows = diffRows(`${HEAD}@@ -1 +1 @@\n--- separator\n+=== separator\n`);
  assert.deepEqual(numbers(rows), [
    ["removed", 1, null],
    ["added", null, 1],
  ]);
});

test("lines added to the start keep the right numbers", () => {
  assert.deepEqual(numbers(diffRows(`${HEAD}@@ -0,0 +1,2 @@\n+a\n+b\n`)), [
    ["added", null, 1],
    ["added", null, 2],
  ]);
});

test("identical versions, and line endings alone, give no rows", () => {
  assert.deepEqual(diffRows(""), []);
  assert.deepEqual(diffRows(`${HEAD}@@ -1,2 +1,2 @@\n-a\n-b\n+a\r\n+b\r\n`), []);
});

test("marks only the words that changed", () => {
  const words = diffWords("Answer {{question}} in one sentence.", "Answer {{question}} in two short sentences.");
  assert.deepEqual(changed(words.before), ["one sentence"]);
  assert.deepEqual(changed(words.after), ["two short sentences"]);
  assert.equal(words.after.map((part) => part.text).join(""), "Answer {{question}} in two short sentences.");
});

test("a rewritten line is not marked word by word", () => {
  assert.deepEqual(changed(diffWords("Be brief.", "Cite the source of every claim.").after), []);
});
