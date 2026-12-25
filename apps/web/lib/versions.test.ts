import assert from "node:assert/strict";
import { test } from "node:test";

import { datasetHref, parseCaseFilter, versionHistory } from "./datasets.ts";
import { isLongText, visibleVersions } from "./versions.ts";

const versions = [9, 8, 7, 6, 5, 4].map((version) => ({ version }));

test("lists the newest versions unless all are needed", () => {
  assert.equal(visibleVersions(versions, 9, false).length, 5);
  assert.equal(visibleVersions(versions, 9, true).length, 6);
  assert.equal(visibleVersions(versions, 4, false).length, 6); // the selected one is always on screen
  assert.equal(visibleVersions(versions, 99, false).length, 5); // a version that does not exist
});

test("version history is newest first, with the change in cases", () => {
  const history = versionHistory([
    { version: 1, case_count: 10 },
    { version: 2, case_count: 12 },
    { version: 3, case_count: 5 },
  ]);
  assert.deepEqual(
    history.map(({ version, change }) => [version, change]),
    [
      [3, -7],
      [2, 2],
      [1, null],
    ],
  );
});

test("the case filter ignores unknown splits and survives a round trip", () => {
  assert.deepEqual(parseCaseFilter({ split: "train", category: "" }), { category: null, split: null });
  const href = datasetHref("d1", { version: 2, category: "a&b", split: "holdout", page: 1 });
  assert.equal(href, "/datasets/d1?version=2&category=a%26b&split=holdout");
  assert.equal(datasetHref("d1"), "/datasets/d1");
});

test("long by characters or by lines", () => {
  assert.equal(isLongText("short"), false);
  assert.equal(isLongText("x".repeat(321)), true);
  assert.equal(isLongText("a\n".repeat(6)), true);
  assert.equal(isLongText("x".repeat(321), 10), false); // the compare and review pages show more lines
  assert.equal(isLongText("a\n".repeat(12), 10), true);
});
