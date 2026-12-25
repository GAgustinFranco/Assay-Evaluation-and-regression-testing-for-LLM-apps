import assert from "node:assert/strict";
import { test } from "node:test";

import { fieldProblem, parseHoldoutPercent, parseVersionParam, saveFailure, textField } from "./forms.ts";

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

test("field problems say what to enter", () => {
  assert.equal(fieldProblem("name", { valueMissing: true }), "Enter a name.");
  assert.equal(
    fieldProblem("holdout", { rangeOverflow: true }, { min: "0", max: "50" }),
    "Holdout must be between 0 and 50.",
  );
  assert.equal(fieldProblem("size", { stepMismatch: true }), "Size must be a whole number.");
  assert.equal(fieldProblem("start date", { badInput: true }, { type: "date" }), "Start date must be a real date.");
});

test("version query param must be a positive integer", () => {
  assert.equal(parseVersionParam("3"), 3);
  assert.equal(parseVersionParam(["2", "5"]), 2);
  assert.equal(parseVersionParam("0"), null);
  assert.equal(parseVersionParam("1.5"), null);
  assert.equal(parseVersionParam(undefined), null);
});

test("a taken name is an error of the name field; other failures are not", () => {
  assert.deepEqual(saveFailure(409, "Dataset name already exists", "dataset").fieldErrors, {
    name: "This project already has a dataset with that name.",
  });
  assert.equal(saveFailure(409, "Concurrent dataset update; retry", "dataset").error, "Concurrent dataset update; retry");
});
