import assert from "node:assert/strict";
import { test } from "node:test";

import { apiErrorMessage, csvRowErrors } from "./errors.ts";

test("uses a string detail as is", () => {
  assert.equal(apiErrorMessage(409, { detail: "Dataset name already exists" }), "Dataset name already exists");
});

test("uses the message of a structured detail", () => {
  assert.equal(apiErrorMessage(422, { detail: { message: "CSV validation failed", errors: [] } }), "CSV validation failed");
});

test("joins Pydantic validation errors without the 'body' prefix", () => {
  const body = {
    detail: [
      { loc: ["body", "name"], msg: "String should have at least 1 character" },
      { loc: ["query", "mode"], msg: "Input should be 'replace' or 'merge'" },
    ],
  };
  assert.equal(
    apiErrorMessage(422, body),
    "name: String should have at least 1 character; query.mode: Input should be 'replace' or 'merge'",
  );
});

test("falls back to the HTTP status", () => {
  assert.equal(apiErrorMessage(500, "Internal Server Error"), "Request failed (HTTP 500).");
});

test("extracts CSV row errors, keeping file-level ones (row null)", () => {
  const body = {
    detail: {
      message: "CSV validation failed; nothing was imported",
      errors: [
        { row: 3, field: "question", message: "must not be blank" },
        { row: null, field: null, message: "missing column: category" },
      ],
    },
  };
  assert.deepEqual(csvRowErrors(body), [
    { row: 3, field: "question", message: "must not be blank" },
    { row: null, field: null, message: "missing column: category" },
  ]);
  assert.deepEqual(csvRowErrors({ detail: "Dataset not found" }), []);
});
