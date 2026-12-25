import assert from "node:assert/strict";
import { test } from "node:test";

import { NAV_GROUPS, NAV_ITEMS, isActiveLink, sectionPath } from "./nav.ts";

test("every nav item belongs to exactly one non-empty group", () => {
  const hrefs = NAV_ITEMS.map((item) => item.href);
  assert.equal(new Set(hrefs).size, hrefs.length);
  assert.ok(NAV_GROUPS.every((group) => group.items.length > 0));
});

test("at most one item is active for any page", () => {
  for (const path of ["/", "/runs/42", "/datasets", "/case-study"]) {
    const active = NAV_ITEMS.filter((item) => isActiveLink(path, item.href));
    assert.equal(active.length, 1, path);
  }
});

test("overview is active only on the root path", () => {
  assert.equal(isActiveLink("/", "/"), true);
  assert.equal(isActiveLink("/runs", "/"), false);
});

test("sections are active on their sub-pages but not on look-alike paths", () => {
  assert.equal(isActiveLink("/runs", "/runs"), true);
  assert.equal(isActiveLink("/runs/42", "/runs"), true);
  assert.equal(isActiveLink("/runsheet", "/runs"), false);
});

test("sectionPath drops everything after the first segment", () => {
  assert.equal(sectionPath("/"), "/");
  assert.equal(sectionPath("/runs"), "/runs");
  assert.equal(sectionPath("/runs/42"), "/runs");
});
