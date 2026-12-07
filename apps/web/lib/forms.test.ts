import assert from "node:assert/strict";
import { test } from "node:test";

import { parseHoldoutPercent, parseVersionParam, textField } from "./forms.ts";

test("textField trims strings and ignores files or missing fields", () => {
  const form = new FormData();
  form.set("name", "  QA set ");
  form.set("file", new File(["x"], "a.csv"));
  assert.equal(textField(form, "name"), "QA set");
  assert.equal(textField(form, "file"), "");
  assert.equal(textField(form, "missing"), "");
});

test("holdout percent maps to a fraction within 0–50%", () => {
  assert.equal(parseHoldoutPercent(""), 0.2);
  assert.equal(parseHoldoutPercent("25"), 0.25);
  assert.equal(parseHoldoutPercent("0"), 0);
  assert.equal(parseHoldoutPercent("51"), null);
  assert.equal(parseHoldoutPercent("abc"), null);
});

test("version query param must be a positive integer", () => {
  assert.equal(parseVersionParam("3"), 3);
  assert.equal(parseVersionParam(["2", "5"]), 2);
  assert.equal(parseVersionParam("0"), null);
  assert.equal(parseVersionParam("1.5"), null);
  assert.equal(parseVersionParam(undefined), null);
});
