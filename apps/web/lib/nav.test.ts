import assert from "node:assert/strict";
import { test } from "node:test";

import { isActiveLink } from "./nav.ts";

test("overview is active only on the root path", () => {
  assert.equal(isActiveLink("/", "/"), true);
  assert.equal(isActiveLink("/runs", "/"), false);
});

test("sections are active on their sub-pages but not on look-alike paths", () => {
  assert.equal(isActiveLink("/runs", "/runs"), true);
  assert.equal(isActiveLink("/runs/42", "/runs"), true);
  assert.equal(isActiveLink("/runsheet", "/runs"), false);
});
