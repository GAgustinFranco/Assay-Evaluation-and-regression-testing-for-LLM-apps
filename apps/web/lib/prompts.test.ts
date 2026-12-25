import assert from "node:assert/strict";
import { test } from "node:test";

import { checkTemplate, comparedVersions, normalizeNewlines, templateParts } from "./prompts.ts";

test("lists each variable once, in order", () => {
  assert.deepEqual(checkTemplate("{{ context }}\n{{question}} {{context}}"), {
    variables: ["context", "question"],
    problem: null,
  });
});

test("explains invalid and unclosed placeholders", () => {
  assert.match(checkTemplate("{{ my var }}").problem ?? "", /\{\{ my var \}\} is not a valid/);
  assert.match(checkTemplate("{{ question").problem ?? "", /never closed/);
  assert.match(checkTemplate("{{ a\n}}").problem ?? "", /never closed/);
});

test("cuts a template at its placeholders without losing text", () => {
  const parts = templateParts("Q: {{question}}\n");
  assert.deepEqual(parts, [
    { text: "Q: ", variable: false },
    { text: "{{question}}", variable: true },
    { text: "\n", variable: false },
  ]);
});

test("line breaks are stored as \\n", () => {
  assert.equal(normalizeNewlines("a\r\nb\rc\n"), "a\nb\nc\n");
});

test("compares the selected version with the one before it", () => {
  assert.deepEqual(comparedVersions(5, 7), { from: 4, to: 5 });
  assert.deepEqual(comparedVersions(1, 7), { from: 1, to: 2 });
  assert.deepEqual(comparedVersions(9, 7), { from: 6, to: 7 });
});
